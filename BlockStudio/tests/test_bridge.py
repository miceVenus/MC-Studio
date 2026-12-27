"""Opt-in integration test. Use only an isolated, empty BlockStudio test session."""

import os
import unittest

from blockstudio import Catalog, Scene, compile_scene, typed
from blockstudio.live import Session

SESSION = os.environ.get("BLOCKSTUDIO_TEST_SESSION")


def fixture(count=1):
    scene = Scene("test:shapes", [12, 7, 10], origin=(-105, 75, 95))
    scene.box((0, 0, 0), (11, 0, 9), "minecraft:stone")
    pieces = scene.group("geometry")
    pieces.block((1, 1, 1), "minecraft:chain[axis=y]")
    pieces.block((1, 2, 1), "minecraft:chain[axis=x]")
    pieces.block((2, 1, 1), "minecraft:stone_slab[type=bottom]")
    pieces.block((3, 1, 1), "minecraft:stone_stairs[facing=south,half=top]")
    pieces.block((4, 1, 1), "minecraft:oak_fence")
    pieces.block((5, 1, 1), "minecraft:sea_lantern")
    pieces.block((6, 1, 1), "minecraft:iron_trapdoor[open=true,facing=north]")
    pieces.block(
        (7, 1, 1),
        "minecraft:chest[facing=south]",
        nbt={
            "id": "minecraft:chest",
            "Items": [{"Slot": typed("byte", 0), "id": "minecraft:stone", "count": count}],
        },
    )
    if count == 1:
        pieces.block((8, 1, 1), "minecraft:stone")
    else:
        pieces.block((8, 1, 2), "minecraft:gold_block")
    pieces.clear((9, 1, 1), (9, 2, 1))
    return scene.data


@unittest.skipUnless(SESSION, "set BLOCKSTUDIO_TEST_SESSION to a disposable BlockStudio sandbox")
class GameTest(unittest.TestCase):
    def test_placement_and_query(self):
        session = Session(SESSION)
        catalog = Catalog.read(session.root / "live.json")
        self.assertEqual(catalog.meta["shape_format"], "sixteenths-f64")
        base, updated = [compile_scene(fixture(k), catalog=catalog, strict=True) for k in (1, 2)]
        place = session.push(base)
        self.assertEqual(place["changed"], len(base.grid))
        session.request("advance", ticks=10)
        read = session.audit(base)
        self.assertTrue(read["placement_matches"], read)
        self.assertEqual(read["differences"], {}, read)
        self.assertEqual(read["block_entities"], 1)
        p = base.world((1, 1, 1))
        raw = session.read([p, base.world((5, 1, 1))])["cells"]
        self.assertEqual(raw[0]["collision"], [[6.5 / 16, 0, 6.5 / 16, 9.5 / 16, 1, 9.5 / 16]])
        self.assertEqual(raw[1]["emission"], 15)
        self.assertEqual(session.push(base, base=base)["changed"], 0)
        delta = session.push(updated, base=base, region=[6, 1, 0, 9, 3, 3])
        self.assertEqual(delta["changed"], 2)
        self.assertEqual(delta["restore_requested"], 1)
        report = session.audit(updated)
        self.assertEqual(report["differences"], {}, report)
        captured = session.pull([*base.world((7, 1, 1)), *base.world((8, 1, 2))], "test:pull", air=True)
        part = compile_scene(captured, catalog=catalog, strict=True)
        self.assertEqual(len(part.grid), 4)
        self.assertEqual(part.grid[0, 0, 0].nbt["Items"][0]["count"], 2)
        self.assertTrue(part.grid[1, 0, 0].state.air)
        self.assertEqual(part.grid[1, 0, 1].state.id, "minecraft:gold_block")
