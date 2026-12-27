"""Offline artifacts are portable. No server or JavaScript libraries are required."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from . import overlay


def encode_clip(folder, frames):
    from imageio_ffmpeg import get_ffmpeg_exe

    name = "combat.mp4"
    # Use the real, one-frame-per-simulation-tick captures. Retain no audio from the client.
    cmd = [
        get_ffmpeg_exe(),
        "-hide_banner",
        "-v",
        "error",
        "-y",
        "-framerate",
        "20",
        "-i",
        "t%04d.png",
        "-frames:v",
        str(len(frames)),
        "-an",
        "-vf",
        "pad=ceil(iw/2)*2:ceil(ih/2)*2",
        "-c:v",
        "libx264",
        "-crf",
        "16",
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        name,
    ]
    subprocess.run(cmd, cwd=folder, check=True)
    return name


def font(size):
    for family in ("consolab.ttf", "DejaVuSansMono.ttf", "arial.ttf"):
        try:
            return ImageFont.truetype(family, size)
        except OSError:
            continue
    return ImageFont.load_default(size)


def sheet(path, case):
    frames = [f for f in case["frames"] if f["key"]]
    if not frames and case["frames"]:
        frames = case["frames"]
    if not frames:
        return
    if len(frames) > 12:
        frames = [frames[round(i * (len(frames) - 1) / 11)] for i in range(12)]
    count = len(frames)
    cols = 1 if count == 1 else 2 if count in [2, 4] else 3
    w, h = (1024, 576) if cols == 1 else (720, 405) if cols == 2 else (512, 288)
    rows = (count + cols - 1) // cols
    gap = 12
    bg = "#0c181d"
    im = Image.new("RGB", (cols * (w + gap) + gap, rows * (h + gap) + gap + 48), bg)
    draw = ImageDraw.Draw(im)
    draw.text(
        (gap, 14), "BATTLE / STUDIO    " + case["folder"], font=font(23), fill="#d7f6f5"
    )
    state = case.get("verdict", "passed" if case["ok"] else "failed")
    label = {
        "partial": "COMBAT ONLY",
        "observed": "CAPTURED",
        "failed": "FAIL",
        "passed": "PASS",
    }[state]
    draw.text(
        (im.width - gap, 14),
        label,
        font=font(23),
        anchor="ra",
        fill="#f8c987"
        if state == "partial"
        else "#65e7c0"
        if case["ok"]
        else "#ff8b65",
    )
    for i, f in enumerate(frames):
        with Image.open(path / f["file"]) as frame:
            frame.thumbnail((w, h), Image.Resampling.LANCZOS)
            x = gap + (i % cols) * (w + gap)
            y = 48 + gap + (i // cols) * (h + gap)
            im.paste(frame, (x + (w - frame.width) // 2, y + (h - frame.height) // 2))
            draw.rectangle((x, y, x + 104, y + 31), fill=bg)
            draw.text(
                (x + 8, y + 4), f"T+{f['tick']:04d}", font=font(20), fill="#f8de93"
            )
    im.save(path / "sheet.jpg", quality=94, subsampling=0)
    case["sheet"] = "sheet.jpg"


def series(folder):
    log = folder / "events.jsonl"
    if not log.is_file():
        return {}, [], {}
    samples = {}
    events = []
    contacts = []
    with log.open("r", encoding="utf-8") as stream:
        for line in stream:
            r = json.loads(line)
            if r["event"] == "sample":
                for name, actor in r["data"]["actors"].items():
                    if "hp" in actor:
                        samples.setdefault(name, []).append(
                            [
                                r["tick"],
                                round(actor["hp"], 2),
                                round(actor["pos"][0], 3),
                                round(actor["pos"][2], 3),
                            ]
                        )
            elif r["event"] != "begin":
                data = dict(r["data"])
                data.pop("event", None)
                event = [r["tick"], r["event"], r["actor"], data]
                if len(events) < 160:
                    events.append(event)
                if r["event"] in (
                    "timeline",
                    "skill.cancel",
                    "animation.cancel",
                    "skill.unload",
                    "animation.unload",
                    "hit.check",
                ):
                    contacts.append(event)
    for name, rows in samples.items():
        if len(rows) > 900:
            samples[name] = rows[:: len(rows) // 900 + 1] + rows[-1:]
    return samples, events, overlay.collect(folder, contacts)


def report(folder, data):
    folder = Path(folder)
    model = {**data, "cases": []}
    for c in data["cases"]:
        case = {**c}
        path = folder / case["folder"]
        sheet(path, case)
        case["samples"], case["events"], case["overlays"] = series(path)
        if (path / "evidence.json").is_file():
            doc = json.loads((path / "evidence.json").read_bytes())
            case["evidence"] = {k: v for k, v in doc.items() if k != "clientLog"}
        case["files"] = [
            f
            for f in (
                "input.json",
                "events.jsonl",
                "client.jsonl",
                "evidence.json",
                "state.json",
                "result.json",
                "server-tail.log",
                "failure.png",
            )
            if (path / f).is_file()
        ]
        model["cases"].append(case)
    payload = json.dumps(
        model, ensure_ascii=False, allow_nan=False, separators=(",", ":")
    ).replace("<", r"\u003c")
    html = (
        Path(__file__)
        .with_name("report.html")
        .read_text("utf-8")
        .replace("/*RESULT*/null", payload)
    )
    if not (folder / "replay/suite.json").exists():
        html = html.replace('<a href="replay/suite.json">复现脚本</a>', "")
    if not (folder / "replay/manifest.json").exists():
        html = html.replace('<a href="replay/manifest.json">回放依赖</a>', "")
    (folder / "index.html").write_text(html, "utf-8")
    return folder / "index.html"
