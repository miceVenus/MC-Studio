"""GB-C. Exercise preview separately from combat on a local, disposable lab."""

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
    call = b.call
    status = call("status")
    if (
        status["profile"] != "minimal"
        or not status["capabilities"]["vfxstudio"]["installed"]
    ):
        raise RuntimeError("Requires a minimal lab with the presentation plugin")
    out.mkdir(parents=True, exist_ok=True)
    tag = "v" + uuid.uuid4().hex[:12]
    results = []
    requests = []

    def test(name, ok, value):
        results.append({"name": name, "ok": bool(ok), "actual": value})
        write(
            out / "checks.json",
            {
                "ok": all(r["ok"] for r in results),
                "checks": results,
                "requests": requests,
                "session": status["session"],
                "mods": b.meta["mods"],
                "capabilities": status["capabilities"],
            },
        )
        if not ok:
            raise AssertionError(f"{name} {value}")

    def fx(action, **args):
        req = {"plugin": "vfxstudio", "action": action, **args}
        requests.append(req)
        return call("plugin", **req)

    def reject(action, reason, **args):
        try:
            fx(action, **args)
        except BridgeError as err:
            test("reject " + reason, reason.lower() in str(err).lower(), str(err))
            return
        test("reject " + reason, False, "unexpected success")

    call("reset", style="flat")
    call("spawn", id="crab", type="entitystudio:crystal_crab", ai=False, pos=[0, 0, 0])
    b.step(4)
    call("camera", pos=[-8, 4.6, 8.1], look=[0, 1.65, 1.9], fov=37)
    call("trace", name=tag, every=0, captureEvents=["vfx.rendered"], captureLimit=4)
    try:
        info = fx("status", client=True)
        observer = info["observer"]
        test(
            "client discovery",
            observer == status["observer"]
            and info["active"] == 0
            and {"status", "events", "preview", "stop"} <= set(info["actions"]),
            info,
        )
        reject("preview", "missing effect", effect="web:missing", observer=observer)
        reject("preview", "not available", effect="web:reef/charge", observer="absent")
        reject("stop", "only a preview", instanceId="missing")
        socket = call(
            "plugin",
            plugin="entitystudio",
            id="crab",
            action="probe",
            socket="right_palm",
        )["sockets"]["right_palm"]
        for i, opts in enumerate(
            ({"worldPos": [0.5, 210, 3.5]}, {"id": "crab", "socket": "right_palm"})
        ):
            start = fx("preview", observer=observer, effect="web:reef/charge", **opts)
            key = start["instanceId"]
            test(
                f"preview {i}",
                start["source"] == "preview"
                and start["revision"] == info["revision"]
                and start["end"] > start["start"],
                start,
            )
            photo = call(
                "photo",
                name=tag + str(i),
                observer=observer,
                frames=1,
                timeoutFrames=80,
                waitFor={"event": "vfx.rendered", "instanceId": key},
            )
            shutil.copyfile(photo.pop("file"), out / f"preview-{i}.png")
            match = photo["matchedObservation"]
            test(
                f"wait for {i}",
                match["bridgeFrame"] <= photo["frame"]
                and match["observer"] == observer
                and match["source"] == "preview"
                and match["space"] == "world"
                and match["position"]
                == (socket["position"] if i else opts["worldPos"]),
                photo,
            )
            stop = fx("stop", observer=observer, instanceId=key)
            test(f"stop {i}", stop["requested"] and stop["instanceId"] == key, stop)
            events = fx("events", after=info["lastSeq"], client=True)
            records = [r for r in events["rows"] if r.get("instanceId") == key]
            test(
                f"lifecycle {i}",
                events["active"] == 0
                and [r["event"] for r in records]
                == [
                    "vfx.sent",
                    "vfx.received",
                    "vfx.created",
                    "vfx.rendered",
                    "vfx.stopped",
                ]
                and records[-1]["reason"] == "preview_stop"
                and all(r["source"] == "preview" for r in records),
                records,
            )
        far = fx(
            "preview",
            observer=observer,
            effect="web:reef/charge",
            worldPos=[200.5, 210, 3.5],
        )
        name = tag + "far"
        try:
            call(
                "photo",
                name=name,
                frames=1,
                timeoutFrames=10,
                waitFor={"event": "vfx.rendered", "instanceId": far["instanceId"]},
            )
        except BridgeError as err:
            test(
                "no image when culled",
                "timed out" in str(err).lower()
                and not (b.io / "shots" / (name + ".png")).exists(),
                str(err),
            )
        else:
            raise AssertionError("No draw expected outside the visibility range")
        fx("stop", observer=observer, instanceId=far["instanceId"])
        events = fx("events", after=info["lastSeq"], client=True)
        rows = [r for r in events["rows"] if r["instanceId"] == far["instanceId"]]
        test(
            "culled after actual receipt",
            events["active"] == 0
            and any(r["event"] == "vfx.received" for r in rows)
            and any(
                r["event"] == "vfx.culled" and r.get("reason") == "distance"
                for r in rows
            )
            and not any(r["event"] == "vfx.rendered" for r in rows),
            rows,
        )
    finally:
        call("trace", stop=True)
        shutil.copyfile(b.io / (tag + ".jsonl"), out / "events.jsonl")
        call("reset")
    rows = [
        json.loads(line) for line in (out / "events.jsonl").read_bytes().splitlines()
    ]
    frames = [r["data"] for r in rows if r["event"] == "client.frame"]
    for i, f in enumerate(frames):
        shutil.copyfile(b.io / "shots" / f["file"], out / f"first-draw-{i}.png")
    drawn = {
        (r["data"]["instanceId"], r["data"]["bridgeFrame"])
        for r in rows
        if r["event"] == "vfx.rendered"
    }
    captures = {
        (m["instanceId"], f["bridgeFrame"]) for f in frames for m in f["matches"]
    }
    test(
        "first submission framebuffer",
        len(drawn) == 2 and captures == drawn,
        [sorted(drawn), sorted(captures)],
    )
    test(
        "no combat",
        not any(
            r["event"] in ("damage", "hit.check", "timeline", "settled") for r in rows
        ),
        [r["event"] for r in rows],
    )
    return {"ok": True, "checks": len(results), "folder": str(out)}


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--name", default="lab")
    p.add_argument("--out", type=Path, default=HERE / "out" / "vfx")
    args = p.parse_args()
    print(json.dumps(verify(Bridge(args.name), args.out)))
