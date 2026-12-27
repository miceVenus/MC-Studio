"""Build the small marker-bearing lab altar through the sibling BlockStudio SDK."""

import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "BlockStudio"))

from blockstudio import Scene

home = Path(__file__).resolve().parents[1]


def compile_altar():
    out = home / "out/fixture"
    destination = home / "scenarios"
    destination.mkdir(exist_ok=True)
    scene = Scene("lab:altar", (7, 3, 7), title="潮晶祭坛")
    scene.box((0, 0, 0), (6, 0, 6), "minecraft:cut_sandstone")
    for i in range(1, 6):
        for x, z in ((i, 0), (i, 6), (0, i), (6, i)):
            scene.block((x, 0, z), "minecraft:oxidized_cut_copper" if i != 3 else "minecraft:sea_lantern")
    for x in (0, 6):
        for z in (0, 6):
            scene.block((x, 0, z), "minecraft:sea_lantern")
            scene.block((x, 1, z), "minecraft:oxidized_cut_copper_slab")
    for x in (1, 5):
        for z in (1, 5):
            scene.block((x, 0, z), "minecraft:dark_prismarine")
    for x, z in ((2, 3), (4, 3), (3, 2), (3, 4)):
        scene.block((x, 0, z), "minecraft:prismarine_bricks")
    scene.block((3, 0, 3), "minecraft:chiseled_sandstone")
    scene.marker("offering", "altar", (3, 0, 3), offer="minecraft:amethyst_shard")
    scene.marker("guardian", "spawn", (3, 1, 3), entity="entitystudio:crystal_crab")
    scene.build(out, preview=False)
    root = out / "resources/data/lab"
    shutil.copyfile(root / "structure/altar.nbt", destination / "altar.nbt")
    shutil.copyfile(root / "blockstudio/markers/altar.json", destination / "altar.markers.json")


if __name__ == "__main__":
    compile_altar()
