"""Opt-in isolated GameBridge check. No pre-existing save, commands or user-provided Mods are reused."""

import argparse
import uuid
from pathlib import Path

from blockstudio import Scene, export_template
from blockstudio.common import dumps, require, save
from blockstudio.journey import audit_journey
from blockstudio.journey_bridge import bridge_plan, follow_route, verify_run


def exercise(bridge, output):
    status = bridge.call("status")
    base = status["blockOrigin"]
    print("test origin", base, "player", status.get("observerWorld"), flush=True)
    out = Path(output)
    out.mkdir(parents=True, exist_ok=False)
    # The dedicated flat arena spawns seven east, eight south of the block origin.
    scene = Scene("lab:jetty", (17, 8, 7), origin=(-6, -3, 5))
    scene.box((0, 0, 0), (16, 2, 6), "minecraft:smooth_stone")
    scene.box((1, 1, 1), (7, 2, 5), "minecraft:water[level=0]")
    c = scene.compile()
    template = save(out / "jetty.nbt", export_template(c))
    bridge.paste(template, [-6, -3, 5])
    bridge.step(8)
    spec = {
        "id": "jetty",
        "dimension": status["dimension"],
        "from": [7, 0, 8],
        "to": [2, 0, 8],
        "start_mode": "walk",
        "goal_mode": "walk",
        "modes": {"walk": {"engine": "tiles"}},
    }
    first = audit_journey(c, spec)
    plan = bridge_plan(first, out / "walk.json")
    opts = {"offset": base, "execute": True}
    result = follow_route(bridge, plan, **opts, output=out / "walk-run.json")
    print("walk", result["passed"], result["failure"], len(result["checkpoints"]), flush=True)
    if not result["passed"]:
        return False
    verify_run(plan, result)
    spec.update(
        id="jetty_dive",
        goal_mode="swim",
        modes={"walk": {"engine": "tiles"}, "swim": {}},
        transfers=[
            {
                "id": "enter",
                "from": "walk",
                "to": "swim",
                "at": [2, 0, 8],
                "exit": [1, -2, 8],
                "action": "dive",
            }
        ],
        **{"from": [2, 0, 8], "to": [-2, -2, 8]},
    )
    second = audit_journey(c, spec)
    plan = bridge_plan(second, out / "dive.json")
    result = follow_route(bridge, plan, **opts, output=out / "dive-run.json")
    print("dive", result["passed"], result["failure"], len(result["checkpoints"]), flush=True)
    if not result["passed"]:
        return False
    return verify_run(plan, result)["passed"]


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--execute", action="store_true", required=True)
    ap.add_argument("-o", "--out", type=Path, required=True)
    args = ap.parse_args()
    require(not args.out.exists(), "Use a fresh output directory")
    from gamebridge.client import Bridge
    from gamebridge.launcher import create

    key = "bs05-" + uuid.uuid4().hex[:10]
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
        passed = exercise(bridge, args.out)
        print(dumps({"passed": passed, "output": str(args.out)}))
    finally:
        bridge.stop()
    if not passed:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
