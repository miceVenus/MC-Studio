import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from blockstudio import Catalog, Scene, StudioError, analyze
from blockstudio.physics import Physics, entity
from blockstudio.texture import Texture

S = "minecraft:stone"


def room():
    s = Scene("test:room", [11, 7, 11], origin=(-8, 20, 55))
    s.group("base").box((0, 0, 0), (10, 0, 10), S)
    wall = s.group("partition")
    wall.box((5, 1, 0), (5, 5, 10), S)
    wall.clear((5, 1, 5), (5, 2, 5))
    wall.block((5, 2, 3), "minecraft:glass")
    s.block((2, 5, 5), S)
    s.block((1, 3, 5), "minecraft:sea_lantern")
    s.marker("in", "entrance", (2, 1, 5), facing="east")
    s.marker("out", "boss", (8, 1, 5), to=(9, 2, 7))
    return s


class Space(unittest.TestCase):
    def test_walk_boss_and_maps(self):
        s = room()
        checks = [
            {"kind": "path", "from": "in", "to": "out", "route": True},
            {"kind": "path", "from": "in", "to": "out", "entity": {"width": 2.5, "height": 2}},
            {"kind": "width", "at": [5, 1, 5], "axis": "z", "minimum": 2},
            {"kind": "cover", "at": "in"},
            {"kind": "clearance", "at": [5, 1, 5], "entity": {"height": 2.2}},
            {"kind": "light", "at": [2, 3, 5], "threshold": 14},
            {"kind": "dark", "from": [6, 1, 1], "to": [9, 1, 9], "threshold": 12},
        ]
        with TemporaryDirectory() as tmp:
            result = analyze(
                s.compile(), {"checks": checks, "maps": [{"layer": 1, "scale": 3}], "limit": 3}, tmp
            )
            self.assertFalse(result["passed"])
            self.assertEqual(
                [c["pass"] for c in result["checks"]], [True, False, False, True, False, True, False]
            )
            walk, boss, width, _, clear, lit, dark = result["checks"]
            self.assertEqual(walk["steps"], 6)
            self.assertEqual(boss["reason"], "disconnected")
            self.assertEqual(width["width"], 1)
            self.assertEqual(clear["hit"]["world"], (-3, 23, 60))
            self.assertEqual(lit["light"], 14)
            self.assertEqual(len(dark["samples"]), 3)
            for f in result["maps"][0]["images"].values():
                tex = Texture(Path(f).read_bytes())
                self.assertEqual((tex.w, tex.h), (33, 33))
            self.assertTrue((Path(tmp) / "analysis.json").exists())
        result = analyze(
            s.compile(),
            {
                "space": "world",
                "checks": [{"kind": "path", "from": [-6, 21, 60], "to": "out", "route": True}],
            },
        )
        self.assertEqual(result["checks"][0]["route"][-1], (0, 21.0, 60))

    def test_independent_maps_for_each_entity(self):
        with TemporaryDirectory() as tmp:
            request = {
                "checks": [{"kind": "path", "from": "in", "to": "out"}],
                "maps": [{"layer": 1}, {"layer": 1, "entity": {"width": 2.5}}],
            }
            player, boss = analyze(room().compile(), request, tmp)["maps"]
            self.assertEqual((player["routes"], boss["routes"]), (1, 0))
            self.assertEqual(boss["entity"]["depth"], 2.5)
            self.assertNotEqual(player["images"]["clearance"], boss["images"]["clearance"])
            self.assertNotEqual(
                Path(player["images"]["clearance"]).read_bytes(),
                Path(boss["images"]["clearance"]).read_bytes(),
            )
            self.assertGreater(player["clearance"]["clear"], boss["clearance"]["clear"])

    def test_sight_and_overlaps(self):
        s = room()
        s.group("clash").block((1, 0, 3), "minecraft:gold_block")
        checks = [
            {"kind": "sight", "from": [2, 2.4, 3.5], "to": [9, 2.4, 3.5], "exact": True, "glass": v}
            for v in (True, False)
        ]
        checks += [
            {"kind": "sight", "from": [2, 2, 4], "to": [5, 2, 4], "target_group": "partition"},
            {"kind": "overlap", "group": "base"},
            {"kind": "overlap", "group": "base", "allow": [["base", "clash"]]},
        ]
        records = analyze(s.compile(), {"checks": checks})["checks"]
        self.assertEqual([c["pass"] for c in records], [True, False, True, False, True])
        self.assertEqual(records[1]["hit"]["state"], "minecraft:glass")
        self.assertEqual(records[3]["overlaps"], 1)

    def test_anchors_and_known_openings(self):
        s = Scene("test:support", [9, 10, 9], origin=(-20, -32, 40))
        s.group("floating").box((1, 3, 1), (6, 3, 6), S)
        s.group("liquid").block((4, 4, 4), "minecraft:water")
        s.clear((4, 4, 5), (4, 4, 5))
        specs = [
            {"kind": "floating", "group": "floating"},
            {"kind": "floating", "group": "floating", "anchors": [[1, 3, 1]]},
            {"kind": "fluid_leaks", "group": "liquid"},
        ]
        a, b, c = analyze(s.compile(), {"checks": specs})["checks"]
        self.assertFalse(a["pass"])
        self.assertEqual(a["unanchored"], 1)
        self.assertTrue(b["pass"])
        self.assertEqual((c["openings"], c["unresolved"]), (1, 3))
        s.omit((4, 4, 5), (4, 4, 5))
        self.assertTrue(analyze(s.compile(), {"checks": [specs[-1]]})["passed"])
        self.assertFalse(analyze(s.compile(), {"checks": [{**specs[-1], "unknown": "open"}]})["passed"])

    def test_slab_step_and_fence_overhang(self):
        s = Scene("test:steps", [5, 5, 3])
        s.block((1, 0, 1), S).block((2, 1, 1), "minecraft:stone_slab[type=bottom]").block((3, 1, 1), S)
        query = {"kind": "path", "from": [1, 1, 1], "to": [3, 2, 1], "route": True}
        result = analyze(s.compile(), {"entity": {"step": 0.5}, "checks": [query]})
        self.assertTrue(result["passed"])
        self.assertEqual(result["checks"][0]["route"][1], (2, 1.5, 1))
        self.assertFalse(analyze(s.compile(), {"entity": {"step": 0.4}, "checks": [query]})["passed"])
        c = Catalog({"test:fence": {"properties": {}, "collision": [[6, 0, 6, 10, 24, 10]]}})
        s = Scene("test:protrusion", [4, 4, 4])
        s.block((1, 0, 1), "test:fence")
        p = Physics(s.compile(catalog=c))
        self.assertIsNotNone(p.obstruction((1.25, 1, 1.25, 1.75, 3, 1.75)))
        self.assertIsNone(p.obstruction((1.25, 1.5, 1.25, 1.75, 3, 1.75)))
        with self.assertRaises(StudioError):
            entity({"width": -2})
