"""Cross-check the active Java rig against an authored source without advancing the game."""

from __future__ import annotations

import math

from .geometry import sample
from .schema import number, require, revision
from .timeline import sample_tick, schedule


def verify(data, bridge, actor, clip, ticks=None, tolerance=1e-5, *, stage=1):
    clock = schedule(data, clip, stage=stage)
    require(bridge.call("status")["frozen"], "Freeze the lab before comparing samples")
    signature = revision(data)
    times = list(range(clock["length"] + 1)) if ticks is None else ticks
    require(len(times) > 0, "No probe ticks")
    worst = {"error": 0}
    pairs = 0
    paths = 0
    for t in times:
        number(t, 0, clock["length"], "tick")
        pose_tick = (
            t
            if clock["hit"] is None
            else sample_tick(t, clock["poseHit"], clock["poseLength"], clock["hit"], clock["length"])
        )
        actual = bridge.call(
            "plugin", plugin="entitystudio", id=actor, action="probe", clip=clip, tick=pose_tick
        )
        require(
            actual["revision"] == signature, "Java source revision differs. Build and reload the mod."
        )
        sockets = actual["sockets"]
        root = sockets["$root"]
        yaw = math.degrees(math.atan2(-root["forward"][0], root["forward"][2]))
        expected = sample(
            data,
            clip,
            t,
            origin=root["position"],
            yaw=yaw,
            aim=sockets["$aim"]["position"],
            stage=stage,
            _clock=clock,
        )

        def check(name, coords, values, tick=t, authored=pose_tick):
            nonlocal pairs
            pairs += 1
            err = math.dist(coords, values)
            require(math.isfinite(err), f"Nonfinite coordinates on {name}")
            if err > worst["error"]:
                worst.update(error=err, tick=tick, poseTick=authored, field=name)

        require(set(sockets) == set(expected["sockets"]), "Socket list differs")
        for name, row in expected["sockets"].items():
            a = sockets[name]
            check(name + ".position", row["pos"], a["position"])
            for axis, vector in zip(("right", "up", "forward"), row["axes"], strict=True):
                check(name + "." + axis, vector, a[axis])
        require(
            {k for k, v in actual["volumes"].items() if v["active"]} == set(expected["volumes"]),
            f"Volume windows differ at {t}",
        )
        for name, row in expected["volumes"].items():
            region = actual["volumes"][name]
            check(name + ".anchor", row["pos"], region["anchor"]["position"])
            for i, (p, q) in enumerate(zip(row.get("path", []), region["path"], strict=True)):
                paths += 1
                check(f"{name}.path[{i}]", p, q)
    return {
        "ok": worst["error"] <= tolerance,
        "revision": signature,
        "clip": clip,
        "stage": stage,
        "length": clock["length"],
        "hit": clock["hit"],
        "poseHit": clock["poseHit"],
        "frames": len(times),
        "vectors": pairs,
        "sweepPoints": paths,
        "worst": worst,
        "tolerance": tolerance,
    }


def verify_all(data, bridge, actor):
    """Probe every pose including retimed casts. Live cast timing stays with BattleStudio."""
    start = bridge.call("status")
    require(start["frozen"], "Freeze the lab before comparing samples")
    pairs = [(clip, 1) for clip in data["clips"]]
    if data.get("boss"):
        pairs.append((data["attack"]["clip"], 2))
    tests = [verify(data, bridge, actor, clip, stage=stage) for clip, stage in pairs]
    end = bridge.call("status")
    require(
        end["frozen"] and start["gameTime"] == end["gameTime"], "Lab clock changed during verification"
    )
    return {
        "ok": all(item["ok"] for item in tests),
        "entity": data["id"],
        "revision": revision(data),
        "session": bridge.meta["session"],
        "actor": actor,
        "mods": bridge.meta["mods"],
        "gameTime": end["gameTime"],
        "sampling": "Java probe at scheduled poseTick",
        "tests": tests,
        "frames": sum(item["frames"] for item in tests),
        "vectors": sum(item["vectors"] for item in tests),
        "sweepPoints": sum(item["sweepPoints"] for item in tests),
        "maxError": max(item["worst"]["error"] for item in tests),
    }
