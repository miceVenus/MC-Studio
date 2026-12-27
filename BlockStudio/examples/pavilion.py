"""An original, editable demonstration of an agent-authored mod structure.

python -m examples.pavilion                 # Tidebound + Macaw's Lights
python -m examples.pavilion --vanilla       # independent vanilla palette
"""
from __future__ import annotations

import argparse
import json
from random import Random

from blockstudio import Scene

OAK = "minecraft:dark_oak_planks"
BEAM = "minecraft:stripped_dark_oak_log"
RED = "minecraft:stripped_mangrove_log"
RIM = "minecraft:polished_deepslate"
JADE = "minecraft:waxed_oxidized_cut_copper"
SLAB = "minecraft:waxed_oxidized_cut_copper_slab"
BRASS = "minecraft:waxed_cut_copper"
GOLD = "minecraft:gold_block"
IVORY = "minecraft:smooth_sandstone"
RAIL = "minecraft:dark_oak_fence"
LAMP = "minecraft:ochre_froglight"
ROCK = "minecraft:andesite"
BASE = "minecraft:stone_bricks"
STONE = "minecraft:smooth_stone"
TILE = "minecraft:dark_prismarine"
WATER = "minecraft:water[level=0]"
GLASS = "minecraft:orange_stained_glass"


def roof(g, rx, rz, top, low=False):
    """Stepped hip roof, swept corner rafters, lighter standing seams and ridge ends."""
    bands = [[] for _ in range(top + 3)]
    for x in range(-rx, rx + 1):
        for z in range(-rz, rz + 1):
            i, j = rx - abs(x), rz - abs(z)
            edge = min(i, j)
            if low and edge > 5:
                continue
            curl = (2 if max(i, j) == 0 else 1 if i + j <= 3 else 0)
            y = min(edge // 2 + max(0, edge - 3) // 2, top) + curl
            seam = (i == j or abs(i - j) == 1 and edge == 0)
            if edge == 0:
                bands[y].append([x, y - 1, z, 2])
            if edge and (edge % 2 == 0 or edge >= 5):
                bands[y].append([x, y - 1, z, 0])
            bands[y].append([x, y, z, 1 if seam or edge == 0 else 0])
            if seam:
                bands[y].append([x, y + 1, z, 3])
            elif edge % 2 == 1 and edge < 5:
                bands[y].append([x, y + 1, z, 4])
    g.stamp([TILE, JADE, OAK, SLAB, "minecraft:dark_prismarine_slab"], sum(bands, []))
    for a in (-1, 1):
        for b in (-1, 1):
            g.block((a * rx, 3, b * rz), BRASS)
            g.block((a * rx, 4, b * rz), "minecraft:lightning_rod")
            g.block((a * (rx-1), 0, b * (rz-1)), BEAM)
            g.block((a * (rx-1), -1, b * (rz-1)), "minecraft:chain")
            g.block((a * (rx-1), -2, b * (rz-1)), "$paper")
    if not low:
        for side in (-1,1):
            g.box((-6,0,side*4),(6,1,side*4),BEAM + "[axis=x]")
            g.box((side*6,0,-4),(side*6,1,4),BEAM + "[axis=z]")
        g.box((-4, top + 1, 0), (4, top + 1, 0), BRASS)
        g.box((-3, top + 2, 0), (3, top + 2, 0), SLAB)
        for side in (-1, 1):
            g.block((side * 4, top + 2, 0), GOLD)
            g.block((side * 5, top + 2, 0), BRASS)
            g.block((side * 5, top + 3, 0), "minecraft:lightning_rod")
        g.block((0, top + 2, 0), LAMP)
        g.block((0, top + 3, 0), "minecraft:lightning_rod")


def hall(g, rx, rz, height, upper=False):
    for x in (-rx, -rx//2 + (rx % 2), 0, rx//2, rx):
        for z in (-rz, rz):
            if x == 0 and not upper and z == rz:
                continue
            g.box((x, 0, z), (x, height, z), RED)
            g.block((x, 0, z), RIM)
            g.block((x, height-1, z), BRASS)
            g.box((x-1, height, z), (x+1, height, z), RED + "[axis=x]")
            g.box((x, height+1, z-1), (x, height+1, z+1), BEAM + "[axis=z]")
    for side in (-1, 1):
        for z in range(-rz+4, rz, 4):
            g.box((side*rx, 0, z), (side*rx, height, z), RED)
            g.block((side*rx, 0, z), RIM)
            g.block((side*rx, height-1, z), BRASS)
        g.box((-rx-1, height+1, side*rz), (rx+1, height+1, side*rz), BEAM + "[axis=x]")
        g.box((side*rx, height+1, -rz-1), (side*rx, height+1, rz+1), BEAM + "[axis=z]")
        g.box((-rx, height-2, side*rz), (rx, height-2, side*rz), RED + "[axis=x]")
        g.box((side*rx, height-2, -rz), (side*rx, height-2, rz), RED + "[axis=z]")
        for x in (-rx+2, rx-2):
            g.block((x, height-3, side*rz), "$paper")
        for z in (-rz+2, rz-2):
            g.block((side*rx, height-3, z), "$paper")
    # Reuse the same framed screens on four sides. The south side remains open.
    for label, side, radius, length, turn in (
            ("west", -1, rx-2, rz-2, 90), ("east", 1, rx-2, rz-2, 90),
            ("north", -1, rz-2, rx-2, 0), ("south", 1, rz-2, rx-2, 0)):
        at = (side*radius, 0, 0) if turn else (0, 0, side*radius)
        screen = g.group(label, at=at, rotate=turn)
        for u in range(-length, length+1):
            if label == "south" and abs(u) <= 2:
                continue
            screen.block((u, 0, 0), OAK)
            screen.box((u, 1, 0), (u, height-2, 0), GLASS if u % 3 else BEAM)
            if u % 3 and u % 2:
                screen.block((u, height-2, 0), LAMP)
            screen.block((u, height-1, 0), OAK)
    g.box((-rx, height, -rz), (rx, height, rz), OAK, mode="if_air")


def tree(g, seed, leaves):
    rng = Random(seed)
    trunk = "minecraft:cherry_log" if "cherry" in leaves else "minecraft:spruce_log"
    g.box((0, 0, 0), (0, 4, 0), trunk)
    g.box((1, 3, 0), (1, 7, 0), trunk)
    for x, y, z, width in [(-2, 5, 0, 2), (2, 6, 1, 2), (0, 6, -2, 2),
                           (1, 8, 0, 2), (-1, 7, 2, 2), (1, 9, 0, 1)]:
        g.line((0, y-1, 0), (x, y-1, z), trunk + "[axis=x]")
        for dx in range(-width, width+1):
            for dz in range(-width, width+1):
                if dx*dx + dz*dz > width*width+1:
                    continue
                dy = rng.choice([-1, 0, 0, 0, 0, 1])
                g.block((x+dx, y, z+dz), leaves, mode="if_air")
                g.block((x+dx, y+dy, z+dz), leaves, mode="if_air")
                if rng.random() < .18:
                    g.block((x+dx, y+dy-1, z+dz), leaves, mode="if_air")


def design(vanilla=False):
    s = Scene("blockstudio:lantern_pavilion" if not vanilla else "blockstudio:river_pavilion",
              (43, 32, 41), title="听潮阁" if not vanilla else "临水阁", seed=771)
    s.material("stone", [[BASE, 8], ["minecraft:mossy_stone_bricks", 1], [ROCK, 2]])
    s.material("paper", "minecraft:lantern[hanging=true]" if vanilla else "mcwlights:red_paper_lamp[lit=true]")
    s.material("beacon", "minecraft:sea_lantern" if vanilla else "tidebound:tide_lamp[powered=false]")
    s.material("mail", "minecraft:barrel[facing=south]" if vanilla else "tidebound:postbox[facing=south]")
    s.material("clock", "minecraft:chiseled_copper" if vanilla else "tidebound:tide_clock[lit=false,power=0]")
    # Preserve terrain outside the stepped perimeter; excavate only the courtyard.
    yard = s.group("courtyard")
    for z in range(1, 40):
        inset = 1 + max(0, 5 - min(z-1, 39-z))
        end = 42 - inset
        yard.box((inset, 0, z), (end, 0, z), RIM)
        yard.box((inset, 1, z), (end, 2, z), "$stone")
        yard.clear((inset, 3, z), (end, 16, z))
        if 1 < z < 39:
            trim = 2 if z < 7 or z > 33 else 1
            yard.box((inset+trim, 2, z), (end-trim, 2, z), WATER)
    yard.box((9, 2, 6), (33, 3, 26), "$stone")
    yard.box((10, 4, 7), (32, 4, 25), IVORY)
    yard.box((11, 5, 8), (31, 5, 24), OAK)
    yard.box((12, 5, 9), (30, 5, 23), "minecraft:spruce_planks")
    yard.box((17, 2, 27), (25, 2, 39), STONE)
    for j in range(3):
        z = 27 - j
        yard.box((18, 2, z), (24, 2+j, z), "$stone")
        yard.box((18, 3+j, z), (24, 3+j, z), "minecraft:stone_brick_stairs[facing=north]")
    for x in (17, 25):
        yard.box((x, 3, 28), (x, 3, 37), "minecraft:stone_brick_slab")
        posts = yard.group(f"post{x}", (x, 3, 28), count=4, step=(0, 0, 3))
        posts.block((0, 0, 0), BASE).block((0, 1, 0), "minecraft:lantern")
        for j in range(3):
            yard.box((x, 3, 27-j), (x, 4+j, 27-j), IVORY)
    for x in (10, 32):
        for z in (7, 25):
            yard.box((x, 5, z), (x, 6, z), RIM)
            yard.block((x, 7, z), "minecraft:lantern")
    s.group("entrance").marker("gate", "entrance", (21, 3, 38), facing="north")
    for x, z, flower in [(7, 27, True), (36, 10, False), (10, 6, False)]:
        yard.cylinder((x-3, 2, z-3), (x+3, 2, z+3), "minecraft:moss_block")
        tree(s.group(f"tree_{x}", (x, 3, z)), x+z,
             ("minecraft:cherry_leaves" if flower else "minecraft:spruce_leaves") + "[persistent=true]")
    for x, z in [(8, 33), (12, 31), (15, 34), (33, 34), (35, 27), (35, 31),
                 (28, 29), (37, 22), (6, 18), (5, 14), (30, 5), (26, 4)]:
        yard.block((x, 3, z), "minecraft:lily_pad")

    lower = s.group("hall", (21, 6, 16))
    hall(lower, 9, 7, 5)
    lower.box((-3, 0, -4), (3, 0, -3), "minecraft:smooth_sandstone_slab")
    lower.block((0, 1, -4), "$clock")
    lower.marker("altar", "objective", (0, 0, -1), facing="north")
    lower.block((5, 0, 6), "$mail")
    lower.block((5, 1, 6), "minecraft:lantern")
    lower.marker("post", "interaction", (5, 0, 6), facing="south")
    lower.block((-4, 0, -3), "minecraft:chest[facing=south]",
                nbt={"id": "minecraft:chest", "LootTable": "minecraft:chests/shipwreck_treasure"})
    lower.marker("treasure", "loot", (-4, 0, -3))
    roof(s.group("eaves", (21, 13, 16)), 14, 12, 3, low=True)

    upper = s.group("loft", (21, 17, 16))
    upper.box((-8, -1, -6), (8, -1, 6), OAK)
    hall(upper, 6, 4, 4, upper=True)
    for side in (-1, 1):
        upper.box((-8, 0, side*6), (8, 0, side*6), RAIL+"[east=true,west=true]")
        upper.box((side*8, 0, -5), (side*8, 0, 5), RAIL+"[north=true,south=true]")
    # A ladder makes the lookout playable and also exercises explicit air.
    upper.box((-5, -11, -3), (-5, 2, -3), BEAM)
    upper.box((-5, -11, -2), (-5, 0, -2), "minecraft:ladder[facing=south]")
    upper.marker("lookout", "viewpoint", (-5, 0, -1), facing="south")
    roof(s.group("crown", (21, 23, 16)), 10, 8, 5)

    beacon = s.group("beacon", (31, 3, 31))
    beacon.cylinder((-2, -1, -2), (2, -1, 2), IVORY)
    beacon.box((-1, 0, -1), (1, 0, 1), RIM)
    beacon.block((0, 1, 0), BRASS)
    beacon.block((0, 2, 0), "$beacon")
    beacon.marker("light", "interaction", (0, 2, 0))
    yard.box((25, 2, 30), (29, 2, 32), STONE)
    yard.clear((25, 3, 30), (25, 4, 32))
    s.check("sky", at="beacon/light")
    s.check("support", at="beacon/light")
    s.check("path", from_="entrance/gate", to="hall/altar")
    s.check("expect", at="hall/post", block=s.data["materials"]["mail"])
    s.check("expect", at="hall/treasure", block="minecraft:chest[facing=south]")
    s.check("clear", from_=(21, 6, 16), to=(21, 7, 23))
    s.check("connected")
    s.camera("hall_view",(21.5,7.62,21.8),(21.5,7.5,12),fov=76)
    s.camera("beacon_view",(26,7,34),(30,5.5,30),fov=68)
    s.worldgen(["minecraft:meadow", "minecraft:cherry_grove"], spacing=36, separation=12, height=-3)
    if not vanilla:
        s.data["appearance"] = {
            "tidebound:postbox": {"shape": "postbox", "color": "#167782"},
            "tidebound:tide_lamp": {"shape": "lamp", "color": "#6bf3ed", "glow": 15},
            "tidebound:tide_clock": {"boxes": [[1, 0, 1, 15, 7, 15]], "color": "#d19246"},
            "mcwlights:red_paper_lamp": {"shape": "lamp", "color": "#ff4929", "glow": 12},
        }
    return s


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--vanilla", action="store_true")
    parser.add_argument("--out")
    args = parser.parse_args()
    scene = design(args.vanilla)
    target = args.out or f"out/scenes/{scene.data['id'].split(':')[1]}.json"
    scene.save(target)
    print(json.dumps({"scene": target, "id": scene.data["id"]}))
