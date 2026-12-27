"""GB-A / GB-B and exact-frame negative controls. Run only in an isolated minimal GB lab."""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from gamebridge.client import Bridge, BridgeError, write

HERE = Path(__file__).resolve().parents[1]


def verify(b, out):
    out.mkdir(exist_ok=True, parents=True)
    tag = "x" + uuid.uuid4().hex[:12]
    records = []

    def record(label, passed, value):
        records.append({"label": label, "ok": bool(passed), "observed": value})
        write(
            out / "checks.json",
            {
                "profile": b.meta["profile"],
                "mods": b.meta["mods"],
                "checks": records,
                "ok": all(r["ok"] for r in records),
            },
        )
        if not passed:
            raise AssertionError(f"{label} failed {value}")

    def reject(label, fn, text):
        try:
            fn()
        except (BridgeError, ValueError) as err:
            record(label, text.lower() in str(err).lower(), str(err))
            return
        record(label, False, "unexpected success")

    status = b.call("status")
    if status["profile"] != "minimal":
        raise ValueError("Only the minimal test profile is supported")
    record(
        "GB-A protocol",
        status["protocol"] == 1 and status["origin"] == [0.5, 208, 0.5],
        status,
    )
    record(
        "GB-A optional",
        not status["capabilities"]["vfxstudio"]["installed"],
        status["plugins"],
    )
    reject(
        "GB-A missing plugin",
        lambda: b.call("plugin", plugin="vfxstudio", action="status"),
        "missing",
    )
    b.call("reset", style="flat")
    r = b.step(2)
    record("GB-A two steps", r["ticks"] == r["tick"] == 2, r)
    r = b.step(3, continuous=True)
    record(
        "GB-A bounded live interval",
        r["mode"] == "continuous"
        and r["ticks"] == 3
        and r["tick"] == 5
        and r["frozen"]
        and b.call("status")["frozen"],
        r,
    )
    root = HERE.parent / "BattleStudio/scenarios"

    def altar(p, **kw):
        return b.paste(root / "altar.nbt", p, root / "altar.markers.json", **kw)

    b.call("trace", name=tag, every=0)
    try:
        seen = set()
        for p in [[-3, -1, -3], [5, -1, -10]]:
            reply = altar(p)
            pos = [p[0] + 3, p[1] + 1, p[2] + 3]
            feet = [pos[0] + 0.5, pos[1] + 208, pos[2] + 0.5]
            record(
                "GB-B placed " + str(p),
                reply["markers"]["guardian"]["at"] == pos
                and reply["markers"]["guardian"]["world"] == [3, 1, 3]
                and reply["resolved"]["guardian"]["feet"] == feet
                and reply["origin"] == p
                and reply["size"] == [7, 3, 7]
                and reply["instanceId"] not in seen
                and reply["context"]["session"] == status["session"]
                and reply["context"]["caseTick"] == 0,
                reply,
            )
            seen.add(reply["instanceId"])

        def edge():
            return [b.call("block", pos=[x, -1, 7])["type"] for x in (19, 20, 21, 22)]

        before = edge()
        reject("GB-B bounds", lambda: altar([19, -1, 4]), "outside arena")
        reject(
            "GB-B invalid sha",
            lambda: altar([10, -1, 4], templateSha256="0" * 64),
            "expected",
        )
        reject(
            "GB-B negative edge", lambda: b.call("block", pos=[-23, 0, 0]), "outside"
        )
        record(
            "GB-B no partial writes",
            edge() == before and all(v == "minecraft:smooth_stone" for v in before),
            before,
        )
        b.call("camera", pos=[-6, 6, 9], look=[0, 0, 0], fov=39)
        target = b.call("status")["renderFrame"] + 20
        photo = b.call("photo", name=tag, frame=target)
        shutil.copyfile(photo.pop("file"), out / "altar.png")
        record(
            "GB-C exact frame",
            photo["renderFrame"] == target and photo["observer"] == status["observer"],
            photo,
        )
        reject(
            "GB-C missed frame",
            lambda: b.call("photo", name=tag + "past", frame=target),
            "passed",
        )
        reject(
            "GB-C observation timeout",
            lambda: b.call(
                "photo",
                name=tag + "late",
                frames=1,
                timeoutFrames=5,
                waitFor={"event": "vfx.rendered", "cueId": "fx_missing"},
            ),
            "timed out",
        )
        reject(
            "GB-C unknown observer",
            lambda: b.call("photo", name=tag + "other", observer="nobody"),
            "observer",
        )
        record(
            "GB-C no phantom PNG",
            not any(
                (b.io / "shots" / (tag + s + ".png")).exists()
                for s in ["past", "late", "other"]
            ),
            "no output on failure",
        )
    finally:
        b.call("trace", stop=True)
        shutil.copyfile(b.io / (tag + ".jsonl"), out / "events.jsonl")
        b.call("reset")
    return {"ok": True, "checks": len(records), "folder": str(out)}


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--name", default="lab")
    p.add_argument("--out", type=Path, default=HERE / "out" / "bridge")
    args = p.parse_args()
    print(json.dumps(verify(Bridge(args.name), args.out)))
