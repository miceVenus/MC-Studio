"""Opt-in survival lab for a continuous-W climb. Each invocation owns one new disposable session."""

from __future__ import annotations

import argparse
import uuid
from pathlib import Path

from blockstudio import Scene, audit_journey, bridge_plan, check_playtest, export_template, playtest
from blockstudio.common import dumps, require, save


def ramp(blocked=False):
    scene = Scene("lab:slope", (21, 18, 7), origin=(-10, -2, 5))
    scene.box((0, 0, 0), (20, 1, 6), "minecraft:smooth_stone")
    for x in range(1, 13):
        h = 13 - x
        if h > 1:
            scene.box((x, 2, 0), (x, h, 6), "minecraft:stone_bricks")
        scene.box(
            (x, h + 1, 0),
            (x, h + 1, 6),
            "minecraft:stone_brick_stairs[facing=west,half=bottom,shape=straight,waterlogged=false]",
        )
    scene.box((0, 2, 0), (0, 13, 6), "minecraft:stone_bricks")
    if blocked:
        scene.group("obstruction").box((15, 2, 2), (15, 4, 4), "minecraft:red_concrete", uid="wall")
    return scene


def exercise(bridge, output, *, blocked=False, baseline=None):
    status = bridge.call("status")
    scene = ramp(blocked)
    scene.save(output / "scene.json")
    c = scene.compile()
    bridge.paste(save(output / "steps.nbt", export_template(c)), list(c.origin))
    bridge.step(8)
    # Deliberately wrong rule for a controlled negative test. The server still collides with the wall.
    spec = {
        "id": "rise",
        "dimension": status["dimension"],
        "from": [7, 0, 8],
        "to": [-10, 12, 8],
        "start_mode": "walk",
        "goal_mode": "walk",
        "modes": {"walk": {"engine": "tiles", "tiles": {"passable": ["minecraft:red_concrete"]}}},
    }
    plan = bridge_plan(audit_journey(c, spec), output / "plan.json")
    cfg = {"id": "slope", "mode": "forward_only", "max_ticks": 180}
    save(output / "case.json", cfg)
    result = playtest(
        bridge,
        plan,
        cfg,
        offset=status["blockOrigin"],
        scene=c,
        execute=True,
        output=output / "ascent",
        baseline=baseline,
    )
    check = check_playtest(plan, result, scene=c)
    print(dumps(check), flush=True)
    if blocked:
        require(
            not result["reached"]
            and result["failure"]["code"] == "stalled"
            and (output / "ascent/failure.png").is_file(),
            "Expected wall and first-person evidence",
        )
    else:
        require(result["reached"] and result["metrics"]["jump_inputs"] == 0, "Expected a W-only arrival")
    return result


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--execute", action="store_true", required=True)
    ap.add_argument("-o", "--out", type=Path, required=True)
    ap.add_argument("--blocked", action="store_true")
    ap.add_argument("--baseline", type=Path)
    args = ap.parse_args()
    from gamebridge.client import Bridge
    from gamebridge.launcher import create

    args.out.mkdir(parents=True, exist_ok=False)
    key = "bs06-" + uuid.uuid4().hex[:10]
    create(
        name=key,
        wait=False,
        visible=False,
        audio="muted",
        world_settings={"arena": "flat", "gameMode": "survival"},
    )
    bridge = Bridge(key)
    try:
        bridge.wait_ready(timeout=300)
        exercise(bridge, args.out, blocked=args.blocked, baseline=args.baseline)
    finally:
        bridge.stop()


if __name__ == "__main__":
    main()
