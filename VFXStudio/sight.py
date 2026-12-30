"""Offline, bounded evaluation of vfx-sight/1 evidence. No game launch or network."""

import os
import shutil
import subprocess
from pathlib import Path

from studio_common.exchange import digest, local
from studio_common.notice import licensed_html
from studio_common.project import MB, StudioError, encode, fresh, read, save


def require(value, msg):
    if not value:
        raise StudioError(msg, "sight")


def measure_pixels(jobs, rows):
    """Measure registered on/off/repeat path triples, writing scalar results on the matching records."""
    home = os.getenv("JDK21_HOME") or os.getenv("JAVA_HOME")
    java = Path(home) / "bin" / ("java.exe" if os.name == "nt" else "java") if home else None
    proc = subprocess.run(
        [
            str(java) if java and java.is_file() else "java",
            "-Djava.awt.headless=true",
            str(Path(__file__).with_name("qa") / "ReadPixels.java"),
        ],
        text=True,
        encoding="utf8",
        input="\n".join(jobs) + "\n",
        capture_output=True,
        timeout=240,
        check=False,
    )
    require(
        proc.returncode == 0 and len(proc.stdout.splitlines()) == len(rows),
        "JDK 21 PNG analysis failed. " + proc.stderr[-500:],
    )
    masks = []
    for row, line in zip(rows, proc.stdout.splitlines(), strict=True):
        measure, mask = line.split("\t")
        masks.append(mask)
        w, h, n, strong, unstable, delta, *box = map(int, measure.split())
        row["metrics"] = {
            "width": w,
            "height": h,
            "pixels": n,
            "strong": strong,
            "unstable": unstable,
            "percent": round(n * 100 / (w * h), 4),
            "meanLumaDelta": round(delta / n, 2) if n else None,
            "bounds": box if n else None,
        }
    return masks


def evaluate(source, output):
    source = Path(source)
    d = read(source)
    require(d["format"] == "vfx-sight/1" and 1 <= len(d["scenes"]) <= 40, "Expected 1 to 40 test scenes")
    all_files = {}
    rows = []
    jobs = []
    used = set()
    for case in d["scenes"]:
        name = case["scene"]
        require(name not in used and name.isascii() and name.isalpha(), "Expected unique scene labels")
        used.add(name)
        warn, hit = case["warning"], case["hit"]
        require(0 < warn < hit - 2 and hit <= 72000, "Invalid warning interval")
        items = case["frames"]
        require(
            set(items) == {str(t) for t in (warn - 1, warn, (warn + hit) // 2, hit - 1, hit)},
            "Missing cue or hit evidence",
        )
        for tkey, item in items.items():
            t = int(tkey)
            controlled = warn <= t < hit
            paths = []
            original = item["on"]["camera"]
            require(
                original["first"]
                and original["hud"]
                and original["pose"] == t
                and original["clip"] == case["clip"],
                "Wrong player view or clock",
            )
            for key in ("on", "off", "repeat") if controlled else ("on",):
                img = item[key]
                c = img["camera"]
                require(
                    c["muted"] == (key == "off")
                    and all(
                        original[k] == c[k]
                        for k in (
                            "first",
                            "hud",
                            "eye",
                            "pitch",
                            "yaw",
                            "roll",
                            "dayTime",
                            "particles",
                            "liquid",
                            "fog",
                            "pose",
                            "clip",
                            "hit",
                            "warning",
                        )
                    ),
                    "Unmatched scene or camera",
                )
                require(
                    c["context"]["caseTick"] == t
                    and all(img["poses"][n]["renderedFrame"] == t for n in case["targets"]),
                    "Unsynced pose",
                )
                c.pop("observer", None)
                c["context"] = {k: c["context"][k] for k in ("dimension", "caseTick", "gameTime")}
                name_in = img["file"]
                require(name_in == f"{t}-{key}.png", "Wrong evidence file")
                rel = name + "/" + name_in
                path = local(source.parent, rel)
                require(
                    not any(ch in str(path) for ch in "\n\r\t")
                    and path.stat().st_size <= 16 * MB
                    and digest(path) == img["sha256"],
                    "Invalid frame or hash",
                )
                all_files[rel] = path
                paths.append(str(path))
            if controlled:
                require(
                    item["off"]["camera"]["skipped"] > original["skipped"]
                    and original["hit"] == hit
                    and original["warning"] == warn,
                    "No verified decal control",
                )
                jobs.append("\t".join(paths))
                rows.append(item)
    masks = measure_pixels(jobs, rows)
    summary = []
    for case in d["scenes"]:
        metrics = [
            case["frames"][t]["metrics"]
            for t in sorted(case["frames"], key=int)
            if "metrics" in case["frames"][t]
        ]
        summary.append(
            {
                "scene": case["scene"],
                "pixels": [r["pixels"] for r in metrics],
                "percent": [r["percent"] for r in metrics],
                "damage": case["beforeHp"] - case["frames"][str(case["hit"])]["hp"],
            }
        )
    report = {
        "format": "vfx-visibility/1",
        "source": digest(source),
        "settings": {"minDelta": 16, "maxDrift": 8, "minRatio": 3, "strongDelta": 48},
        "summary": summary,
        "capture": d,
    }
    template = Path(__file__).with_name("visibility.html").read_text("utf8")
    output.mkdir(parents=True, exist_ok=False)
    for name, path in all_files.items():
        dest = output / name
        dest.parent.mkdir(exist_ok=True)
        shutil.copyfile(path, dest)
    save(output / "report.json", report)
    for row, mask in zip(rows, masks, strict=True):
        row["mask"] = mask
    fresh(
        output / "index.html",
        licensed_html(template)
        .replace("/*REPORT*/{}", encode(report).replace("<", r"\u003c"))
        .encode("utf8"),
    )
    return {"directory": str(output), "samples": len(rows), "frames": len(all_files), "scenes": summary}
