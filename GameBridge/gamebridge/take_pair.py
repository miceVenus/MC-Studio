"""Frame pairs are only valid within one fixed camera, render setup and action sample."""

from __future__ import annotations

import statistics
from pathlib import Path

from .client import read, write
from .take_evidence import inspect_run
from .take_frames import camera_matches, checked, frozen, local
from .take_plan import DISTANCES, require


def mismatch(a, b):
    if not a or not b or "player" not in a or "player" not in b:
        return "missing_frame"
    if a["tick"] != b["tick"] or a["action"] != b["action"]:
        return "action_mismatch"
    if not camera_matches(frozen(a["camera"]), frozen(b["camera"])):
        return "camera_drift"
    box = a["projectedBox"]
    other = b["projectedBox"]
    if bool(box) != bool(other) or (box and any(abs(x - y) > 0.02 for x, y in zip(box, other, strict=True))):
        return "pose_drift"
    return None


def _compare(a, b, left, right, expected):
    from PIL import Image, ImageChops

    frames = []
    missing = []
    for t in range(expected):
        x = a[t] if t < len(a) else None
        y = b[t] if t < len(b) else None
        reason = mismatch(x, y)
        if reason:
            missing.append(
                dict(
                    tick=t,
                    code=reason,
                    hint="Retake the affected sequence. Never substitute a neighbouring frame.",
                )
            )
            continue
        with (
            Image.open(checked(left, x["player"], x["sha256"])) as im,
            Image.open(checked(right, y["player"], y["sha256"])) as jm,
        ):
            delta = ImageChops.difference(im.convert("RGB"), jm.convert("RGB"))
            hist = delta.histogram()
            pixels = im.width * im.height
            mae = sum((i % 256) * n for i, n in enumerate(hist)) / (3 * pixels)
            r, g, b_channel = delta.split()
            changed = pixels - ImageChops.lighter(ImageChops.lighter(r, g), b_channel).histogram()[0]
        frames.append(
            dict(
                tick=t,
                a=left.name + "/" + x["player"],
                b=right.name + "/" + y["player"],
                action=x["action"],
                projectedBox=x["projectedBox"],
                mae=mae,
                changedPixels=changed,
                changedRatio=changed / pixels,
            )
        )
    return dict(
        paired=len(frames),
        expected=expected,
        missing=missing,
        frames=frames,
        meanMAE=statistics.fmean(f["mae"] for f in frames) if frames else None,
        maxMAE=max((f["mae"] for f in frames), default=None),
    )


def _sheet(a, b, out, distances, t):
    from PIL import Image, ImageDraw

    sheet = Image.new("RGB", (1104, 302 * len(distances) + 72), "#10191e")
    draw = ImageDraw.Draw(sheet)
    draw.text(
        (24, 18), f"A   /   B      |      same camera      |      tick {t}", fill="#e8f3f4", font_size=22
    )
    for row, n in enumerate(distances):
        for col, folder in enumerate((a, b)):
            name = f"d{n}/raw/{t:04}.png"
            with Image.open(local(folder, name)) as raw:
                image = raw.convert("RGB")
                image.thumbnail((520, 264), Image.Resampling.LANCZOS)
            x, y = 24 + col * 536, 62 + row * 302
            sheet.paste(image, (x + (520 - image.width) // 2, y))
            draw.text((x + 24, y + 267), f"{'AB'[col]}   /   {n} blocks", fill="#b4ddd1", font_size=16)
    sheet.save(out / "contact.png")


def compare(a, b, out):
    a, b, out = map(lambda x: Path(x).resolve(), (a, b, out))
    left, A = inspect_run(a)
    right, B = inspect_run(b)
    require(
        left["mode"] == right["mode"] == "material" and (left["variant"], right["variant"]) == ("A", "B"),
        "inputs",
        [left["variant"], right["variant"]],
        "material A then B",
        "wrong_variant",
    )
    require(
        left["planHash"] == right["planHash"],
        "planHash",
        right["planHash"],
        left["planHash"],
        "stale_revision",
    )
    for k in ("minecraft", "loader", "profile", "dimension", "origin", "seedText", "worldSettings", "mods"):
        require(
            left["environment"][k] == right["environment"][k],
            "environment/" + k,
            right["environment"][k],
            left["environment"][k],
            "configuration_drift",
            "Use one build and switch only the base texture via the pinned host adapter.",
        )
    plan = read(local(a, "plan.json"))
    count = plan["timeline"]["last"] + 1
    control = _compare(
        A.get("control1", []),
        A.get("control2", []),
        a / "control1",
        a / "control2",
        plan["camera"].get("controlTicks", min(6, count)),
    )
    pairs = {
        f"d{n}": _compare(A.get(f"d{n}", []), B.get(f"d{n}", []), a / f"d{n}", b / f"d{n}", count)
        for n in DISTANCES
    }
    invalid = [dict(scene=k, **m) for k, v in dict(control=control, **pairs).items() for m in v["missing"]]
    ok = left["ok"] and right["ok"] and not invalid
    report = dict(
        format="gamebridge.pairs/1",
        ok=ok,
        synthetic=left["synthetic"],
        run=out.name,
        a=a.name,
        b=b.name,
        revision=left["revision"],
        planHash=left["planHash"],
        environment=left["environment"],
        control=control,
        pairs=pairs,
        paired=sum(v["paired"] for v in pairs.values()),
        missing=len(invalid),
        firstFailure=left["firstFailure"] or right["firstFailure"] or next(iter(invalid), None),
    )
    out.mkdir(parents=True, exist_ok=False)
    if ok:
        _sheet(a, b, out, (15, 30, 5, 60), plan["timeline"]["fire"])
        report["contact"] = "contact.png"
    write(out / "comparison.json", report)
    return {
        **report,
        "control": {k: v for k, v in control.items() if k != "frames"},
        "pairs": {
            s: {k: v for k, v in row.items() if k not in ("frames", "missing")} for s, row in pairs.items()
        },
        "output": str(out),
    }
