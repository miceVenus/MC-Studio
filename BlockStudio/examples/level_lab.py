"""Standalone functional fixture. Run python -m examples.level_lab -o out/level-lab."""

from __future__ import annotations

import argparse
from pathlib import Path

from blockstudio import Level, Scene, open_map
from blockstudio.common import dumps, require, save
from blockstudio.web_io import publish

STONE = "minecraft:stone"
PLANK = "minecraft:spruce_planks"


def fixture():
    """A cross-section test site with a lowered channel, two abutments and two independent routes."""
    size = (35, 24, 35)
    level = Level("demo:crossing", size, origin=(-17, 60, -17), title="跨渠测试场")
    terrain = Scene("demo:terrain", size, seed=323)
    top = terrain.material("surface", [["minecraft:grass_block", 5], ["minecraft:moss_block", 2]], scale=3)
    terrain.box((0, 0, 0), (34, 3, 34), STONE, uid="rock").box((0, 4, 0), (34, 4, 34), top, uid="top")
    terrain.clear((15, 1, 0), (19, 4, 34)).box((15, 1, 0), (19, 2, 34), "minecraft:water", uid="canal")
    terrain.box((15, 4, 4), (19, 4, 6), "minecraft:stone_bricks", uid="north")
    paving = terrain.material(
        "paving", [["minecraft:smooth_sandstone", 8], ["minecraft:sandstone", 2]], scale=2
    )
    for x in (9, 25):
        terrain.box((x - 1, 4, 4), (x + 1, 4, 26), paving)
        for z in (5, 25):
            terrain.box((min(x, 15) if x == 9 else 20, 4, z - 1), (14 if x == 9 else x, 4, z + 1), paving)
        for z in (7, 16, 23):
            terrain.block((x - 2, 5, z), "minecraft:polished_blackstone")
            terrain.block((x - 2, 6, z), "minecraft:sea_lantern")
    # The short crossing sits flush with the lawns. Only the two bank seats bear weight.
    for x in (13, 21):
        terrain.clear((x, 4, 24), (x, 4, 26))
    terrain.box((3, 5, 7), (5, 6, 14), "minecraft:dirt", uid="slope")
    terrain.clear((9, 3, 7), (12, 4, 14))
    level.layer("land", "terrain", terrain)

    deck = Scene("demo:span", (9, 5, 3))
    deck.box((0, 0, 0), (8, 0, 2), PLANK, uid="boards")
    for i, (x, X, role) in enumerate(((0, 0, "bearing"), (1, 7, "bridge"), (8, 8, "bearing"))):
        deck.marker(
            "mask" + str(i),
            "region",
            (x, 0, 0),
            to=(X, 0, 2),
            uid="seat" + str(i),
            purpose="foundation",
            role=role,
        )
    for z in (0, 2):
        deck.bezier(
            [(0, 1, z), (2, 3, z), (6, 3, z), (8, 1, z)],
            "minecraft:stripped_spruce_log",
            radius=0.36,
            uid="rail" + str(z),
        )
        for x in (0, 4, 8):
            deck.block((x, 1, z), "minecraft:spruce_fence")
    level.layer(
        "crossing", "structure", deck, (13, 7, 24), fit={"ground": [STONE], "max_shift": 4, "blend": 0}
    )

    module = Scene("demo:frame", (7, 16, 5), seed=71, params={"height": 6})
    module.box((0, 0, 0), (6, 0, 4), "minecraft:stone_bricks", uid="floor")
    posts = module.prefab("column")
    posts.box((0, 1, 0), (0, {"$expr": "height"}, 0), "minecraft:stone_bricks", uid="shaft")
    posts.block((0, {"$expr": "height+1"}, 0), "minecraft:chiseled_stone_bricks", uid="cap")
    for z in (0, 4):
        module.instance("column", "row" + str(z), (0, 0, z), count=2, step=(6, 0, 0))
    module.box((0, {"$expr": "height+2"}, 0), (6, {"$expr": "height+2"}, 4), "minecraft:cut_copper")
    module.dress(
        (0, 0, 0),
        (6, 9, 4),
        [
            {
                "match": "minecraft:stone_bricks",
                "gradient": {"axis": "y", "from": 6, "to": 0},
                "noise": {"scale": 3},
                "block": "minecraft:mossy_stone_bricks",
                "chance": 0.85,
            }
        ],
        uid="moss",
    )
    module.weather(
        (0, 0, 0),
        (6, 9, 4),
        {"minecraft:stone_bricks": "minecraft:cracked_stone_bricks"},
        intensity=0.54,
        wetness=0.45,
        erosion=0,
        uid="age",
    )
    level.layer(
        "portico",
        "structure",
        module,
        (4, 3, 8),
        params={"height": 7},
        fit={"method": "median", "blend": 2, "fill": STONE, "max_cut": 2, "max_fill": 2},
    )

    details = Scene("demo:details", (14, 18, 15))
    # A variable-section conduit and a three-rail canopy stress both geometric operators.
    for x, z in ((2, 12), (10, 2)):
        details.box((x - 1, 0, z - 1), (x + 1, 0, z + 1), "minecraft:polished_blackstone")
    details.sweep(
        [(2, 1, 12), (2, 10, 12), (10, 8, 6), (10, 1, 2)],
        [(-1, -1), (1, -1), (1, 1), (-1, 1)],
        "minecraft:oxidized_copper",
        kind="bezier",
        scale=[1, 1.3, 1],
        twist=50,
        hollow=True,
        uid="pipe",
    )
    details.petal(
        [(1, 6, 12), (3, 9, 14), (10, 6, 8), (10, 7, 2)],
        [(1, 6, 12), (4, 11, 10), (7, 11, 5), (10, 7, 2)],
        [(1, 6, 12), (1, 8, 7), (6, 7, 0), (10, 7, 2)],
        "minecraft:calcite",
        ridge=[1, 3, 1],
        edge=1,
        twist=16,
        uid="awning",
    )
    level.layer("detail", "decoration", details, (21, 5, 7))

    logic = Scene("demo:rules", size)
    logic.marker("west", "spawn", (9, 5, 25), uid="arrival", role="arrival", facing="east")
    logic.marker("east", "point", (25, 5, 25), uid="door")
    logic.marker("monitor", "trigger", (24, 5, 23), to=(27, 8, 28), uid="checkpoint")
    level.layer("logic", "mechanism", logic)
    level.route(
        "access",
        "logic/@arrival",
        "logic/@door",
        title="西岸 → 东岸",
        engine="tiles",
        policy={"max_steps": 24, "max_increase": 2},
    )
    # If the north passage is destroyed the global shortest path can stay the same.
    level.route(
        "north",
        (12, 5, 5),
        (22, 5, 5),
        title="北侧备用通道",
        engine="tiles",
        bounds=[10, 4, 3, 24, 7, 7],
        policy={"max_steps": 12},
    )
    return level


def run(output):
    folder = Path(output)
    with publish(folder) as stage:
        level = fixture()
        before = level.edit("crossing", enabled=False).save(stage / "before.json")
        after = level.edit("crossing", enabled=True).save(stage / "level.json")
        a, b = open_map(before), open_map(after)
        old = a.audit(output=stage / "reference")
        result = b.build(stage / "current", baseline=old, preview=True)
        r = result["routes"]
        require(
            r["passed"] and r["changes"] == {"shorter": 1, "same": 1}, "Unexpected route result", "fixture"
        )
        scene = b.crop()
        scene.build(stage / "structure", preview=False)
        off = {"layers": [{"uid": "crossing", "enabled": False}]}
        save(stage / "remove.json", off)
        rows = [
            {
                "id": row["id"],
                "before": row["change"]["before_steps"],
                "after": row["steps"],
                "delta": row["change"]["delta"],
            }
            for row in r["routes"]
        ]
    return {
        "routes": rows,
        "level": str(folder / "level.json"),
        "viewer": str(folder / "current" / "index.html"),
        "preview": str(folder / "current" / "preview.html"),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-o", "--out", default="out/level-lab")
    print(dumps(run(parser.parse_args().out), pretty=True))
