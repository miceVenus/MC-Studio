"""Calibration only. Always opens a fresh disposable flat world and stops it on exit."""

import math
import uuid

from . import combat, runner, spec
from .ballistics import add, barrier, clip, point
from .barrage_view import boundary


def summary(plan, data):
    """Import a calibration under its exact recipe revision, separately from host damage."""
    if data is None:
        return None
    from .barrage_view import window

    spec.require(
        data["format"] == "battlestudio.geometry/1" and data["source"] == "vanilla_frozen_geometry",
        "Expected a vanilla ray calibration",
    )
    spec.require(data["revision"] == plan.revision, "Geometry calibration belongs to another revision")
    spec.require(data["rows"] and data["checks"] == len(data["rows"]), "Missing geometry checks")
    result = dict(
        checks=data["checks"],
        ok=bool(data["ok"]) and all(r["ok"] for r in data["rows"]),
        source=data["source"],
        movement=None,
    )
    if "movement" in data:
        m = data["movement"]
        spec.require(m["source"] == "vanilla_player_ray", "Expected native movement evidence")
        rows = []
        for s in m["samples"]:
            trace = s["samples"]
            valid = [r["skillTick"] for r in trace] == list(range(plan.times["focus"], plan.times["end"]))
            hit = any(r["contact"] and r["clear"] and r["skillTick"] >= plan.times["fire"] for r in trace)
            outcome = not hit if valid and s["success"] is not None else None
            spec.require(outcome == s["success"], "Movement outcome disagrees with the recorded contacts")
            rows.append(
                {k: s[k] for k in ("start", "firstMotion", "speed", "origin", "success", "firstContact")}
            )
        spec.require([r["start"] for r in rows] == plan.recipe["dodge"]["starts"], "Missing strafe samples")
        result["movement"] = dict(source=m["source"], samples=rows, **window(rows))
        result["ok"] &= all(r["success"] is not None for r in rows)
    return result


def calibrate(plan, *, no_build=False, strafe=False):
    spec.require(
        plan.suite["id"] == "refraction"
        and plan.recipe["boss"]["yaw"] == 0
        and plan.feet == (0.5, 100, 20.5)
        and plan.player["width"] == 0.6
        and plan.player["height"] == 1.8,
        "Use the bundled refraction fixture for the flat-world probe",
    )
    runner.toolkit()
    from gamebridge import launcher

    if no_build:
        jar = launcher.jar(combat.RUNTIME)
    else:
        launcher.build(offline=True)
        jar = combat.build()
    name = "probe-" + uuid.uuid4().hex[:10]
    launcher.create(name, mods=[jar], seed=771, size=(960, 540), visible=False, audio="muted", wait=False)
    try:
        client = launcher.Bridge(name, timeout=90)
        client.wait_ready(320)
        client.call("reset", style="flat")
        data = compare(client, plan)
        if strafe:
            client.call("reset", style="flat")
            data["movement"] = measure_movement(client, plan.trial("T1"))
            data["ok"] &= data["movement"]["ok"]
        data["environment"] = dict(
            minecraft="1.21.1",
            neoForge="21.1.268",
            java=21,
            dimension="minecraft:overworld",
            seed=771,
            mode="isolated_lab",
            arenaOffset=[0, -100, 0],
            probeLength=18.9,
        )
        return data
    finally:
        guest = launcher.Bridge(name)
        if launcher.alive(guest.meta["pid"]):
            guest.stop()


def measure_movement(client, trial):
    """Observe actual lateral movement with the native ray probe. No attacks or hp edits."""
    from .barrage_view import window

    trace_start, fire, end = (trial.t[k] for k in ("focus", "fire", "end"))
    starts = trial.r["dodge"]["starts"]
    spec.require(
        1 <= end - trace_start <= 256 and len(starts) <= 32 and min(starts) >= trace_start,
        "Use up to 32 starts during a probe window of at most 256 ticks",
    )
    client.call("control", action="mode", mode="survival")
    runs = []
    for index, start in enumerate(starts):
        client.call("input", action="clear")
        client.call("move", id="observer", pos=[0, 0, 20], yaw=180, pitch=0)
        client.step(8, continuous=True)
        client.call("trace", name=f"shift_{index}", every=0)
        try:
            ray = client.call(
                "plugin",
                plugin="battlestudio",
                action="watchRay",
                pos=[0, 0, 0],
                start=add(trial.origin, (0, -100, 0)),
                end=add(point(trial.origin, trial.direction, 18.9), (0, -100, 0)),
                inflation=trial.r["laserInflation"],
                ticks=end - trace_start,
            )
            client.step(
                end - trace_start,
                continuous=True,
                inputs=[dict(at=start - trace_start, action="hold", key="right", ticks=20)],
            )
            rows = client.call("events", limit=2048)["rows"]
        finally:
            client.call("input", action="clear")
            client.call("trace", stop=True)
        samples = [
            dict(
                gameTime=f["gameTime"],
                skillTick=trace_start + f["data"]["offset"],
                feet=add(f["data"]["feet"], (0, 100, 0)),
                onGround=f["data"]["onGround"],
                contact=f["data"]["contact"],
                clear=f["data"]["clear"],
            )
            for f in rows
            if f["event"] == "battlestudio.ray"
        ]
        movement = next((s for s in samples if math.dist(s["feet"], trial.plan.feet) > 0.001), None)
        complete = (
            [s["skillTick"] for s in samples] == list(range(trace_start, end))
            and all(
                s["gameTime"] == ray["startGameTime"] + i + 1 and s["onGround"] for i, s in enumerate(samples)
            )
            and movement is not None
            and math.dist(samples[0]["feet"], trial.plan.feet) < 0.01
            and any(
                row["event"] == "input.scheduled" and row["data"]["offset"] == start - trace_start
                for row in rows
            )
            and not any(row["event"] == "input.failed" for row in rows)
        )
        hits = [s["skillTick"] for s in samples if s["skillTick"] >= fire and s["contact"] and s["clear"]]
        at_fire = next((s for s in samples if s["skillTick"] == fire), None)
        speed = None
        if movement and at_fire and movement["skillTick"] <= fire:
            speed = math.dist(at_fire["feet"], trial.plan.feet) / (fire - movement["skillTick"] + 1)
        runs.append(
            dict(
                start=start,
                firstMotion=movement["skillTick"] if movement else None,
                speed=speed,
                origin=trial.plan.feet,
                success=not hits if complete else None,
                firstContact=hits[0] if hits else None,
                samples=samples,
                inputEvents=[
                    row for row in rows if row["event"] in ("input.scheduled", "client.input", "input.failed")
                ],
            )
        )
    return dict(
        source="vanilla_player_ray",
        ok=all(s["success"] is not None for s in runs),
        samples=runs,
        **window(runs),
    )


def compare(client, plan):
    """Test the bundled fixture over the portion of the ray inside the flat arena."""
    t1 = plan.trial("T1")
    t4 = plan.trial("T4")
    spec.require(
        t4.geometry and list(t4.geometry[0]["box"]) == [-1, 100, 10, 2, 104, 11],
        "Vanilla calibration uses the bundled 3x4 stone wall",
    )
    queries = []
    result = []
    delta = (0, -100, 0)

    def push(key, trial, t, feet, start, end, pad, wall=False):
        arena = trial.walls(t) if wall else []
        box, center = trial.target(feet)
        block = barrier(start, end, arena)
        endpoint = block["at"] if block else end
        target = dict(
            contact=clip(start, endpoint, box, pad) is not None,
            clear=barrier(start, center, arena) is None,
            endpoint=add(endpoint, delta),
            block=add(block["block"], delta) if block else None,
        )
        query = dict(start=add(start, delta), end=add(end, delta), feet=add(feet, delta), inflation=pad)
        queries.append((dict(id=key, skillTick=t, expected=target, query=query), query))

    def flush():
        for i in range(0, len(queries), 128):
            batch = queries[i : i + 128]
            data = client.call(
                "plugin", plugin="battlestudio", action="probe", pos=[0, 0, 0], queries=[q for _, q in batch]
            )
            for (record, _), row in zip(batch, data["rows"], strict=True):
                target = record["expected"]
                block = row.get("block")
                same = (tuple(block) if block else None) == target["block"]
                same &= math.dist(row["endpoint"], target["endpoint"]) < 1e-6
                same &= all(row[k] == target[k] for k in ("contact", "clear"))
                result.append(dict(**record, measured=row, gameTime=data["gameTime"], ok=same))
        queries.clear()

    def beam(key, trial, t, feet, wall=False):
        push(
            key,
            trial,
            t,
            feet,
            trial.origin,
            point(trial.origin, trial.direction, 18.9),
            trial.r["laserInflation"],
            wall,
        )

    for row in boundary(t1)["probes"]:
        beam(f"edge/{row['side']}/{row['kind']}", t1, t1.t["fire"], row["feet"])
    for f in t1.finish():
        for s in f["shards"]:
            a, b = s["previous"], s["current"]
            if all(p[1] > 100.1 and max(abs(p[0]), abs(p[2])) < 22 for p in (a, b)):
                push(s["id"], t1, f["tick"], f["player"]["feet"], a, b, t1.r["shardInflation"])
    for key in plan.runs:
        trial = plan.trial(*key)
        if trial.geometry:
            continue
        for t in range(trial.t["fire"], trial.t["end"]):
            beam("/".join(key), trial, t, trial.position(t))
    build = t4.geometry[0]["start"]
    beam("T4/before", t4, build - 1, t4.position(build - 1))
    flush()
    for x in range(-1, 2):
        for y in range(4):
            client.call("block", pos=[x, y, 10], type="minecraft:stone")
    beam("T4/placed", t4, build, t4.position(build), True)
    for case in ("T3", "T4"):
        trial = plan.trial(case)
        for row in boundary(trial)["cover"]:
            beam(case + "/" + row["side"], trial, trial.t["fire"], row["feet"], True)
        beam(case, trial, trial.t["fire"], trial.position(trial.t["fire"]), True)
    flush()
    return dict(
        format="battlestudio.geometry/1",
        source="vanilla_frozen_geometry",
        revision=plan.revision,
        actualDamage=None,
        checks=len(result),
        ok=bool(result) and all(f["ok"] for f in result),
        rows=result,
    )
