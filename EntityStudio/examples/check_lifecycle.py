"""Exercise cancellation, changed action, death and removal with a real integrated server."""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "GameBridge"))

from gamebridge.client import Bridge, BridgeError, write

HERE = Path(__file__).resolve().parents[1]


def verify(b, out):
    if b.call("status")["profile"] != "minimal":
        raise ValueError("Use an isolated minimal lab")
    out.mkdir(exist_ok=True, parents=True)
    tag = "x" + uuid.uuid4().hex[:12]
    call = b.call

    def act(action, id="crab", **kw):
        return call("plugin", plugin="entitystudio", id=id, action=action, **kw)

    def cast():
        return act("cast", target="Diver", force=True, clip="tidal_crush")

    def spawn():
        return call(
            "spawn",
            id="crab",
            pos=[0, 0, 0],
            ai=False,
            type="entitystudio:crystal_crab",
        )

    call("reset", style="flat")
    call("player", id="Diver", pos=[0, 0, 3.65])
    b.step(62)
    first = spawn()
    b.step(2)
    trace = call("trace", name=tag, every=0)
    try:
        cast()
        b.step(8)
        act("cancel")
        cast()
        b.step(16)
        try:
            act("switch", target="Diver", clip="idle")
        except BridgeError:
            assert act("observe")["frame"] == 16
        else:
            raise RuntimeError("Invalid replacement accepted")
        act("switch", target="Diver", clip="slam")
        b.step(3)
        call("remove", id="crab")
        second = spawn()
        b.step(2)
        cast()
        b.step(17)
        call("hurt", id="crab", amount=2048)
        b.step(24)
    finally:
        call("trace", stop=True)
        shutil.copyfile(trace["file"], out / "events.jsonl")
        call("reset")
    events = list(map(json.loads, (out / "events.jsonl").read_bytes().splitlines()))
    stops = [e["data"] for e in events if e["event"] == "skill.cancel"]
    observed = [
        [e["entityUUID"], e["cast"], e["clip"], e["frame"], e["reason"]] for e in stops
    ]
    expected = [
        [first["uuid"], 1, "tidal_crush", 8, "cancel"],
        [first["uuid"], 2, "tidal_crush", 16, "switch"],
        [first["uuid"], 3, "slam", 3, "removed"],
        [second["uuid"], 1, "tidal_crush", 17, "death"],
    ]
    damage = [e for e in events if e["event"] == "damage" and e["actor"] == "Diver"]
    summary = {
        "ok": observed == expected and not damage,
        "observed": observed,
        "expected": expected,
        "victimDamage": damage,
        "mods": b.meta["mods"],
        "revision": first["state"]["revision"],
    }
    write(out / "result.json", summary)
    return summary


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--name", default="lab")
    p.add_argument("--out", type=Path, default=HERE / "out" / "lifecycle")
    args = p.parse_args()
    r = verify(Bridge(args.name), args.out)
    print(json.dumps(r))
    sys.exit(0 if r["ok"] else 1)
