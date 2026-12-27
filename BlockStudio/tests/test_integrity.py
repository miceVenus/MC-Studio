import random
import tempfile
import unittest
from pathlib import Path

from blockstudio import Level, PackedMap, Scene, StudioError
from blockstudio.integrity import audit_integrity, audit_supports, render_issues
from blockstudio.state import add
from blockstudio.texture import Texture

AIR = "minecraft:air"
STONE = "minecraft:stone"


class Integrity(unittest.TestCase):
    def test_roots_isolated_from_tree_even_while_touching_ground(self):
        scene = Scene("qa:root", (6, 4, 1), origin=(10, -7, 8))
        scene.box((0, 0, 0), (5, 0, 0), STONE)
        scene.block((0, 1, 0), "qa:trunk").box((1, 1, 0), (5, 1, 0), "qa:root")
        scene.block((3, 1, 0), AIR)
        r = audit_integrity(
            scene.compile(),
            {
                "groups": [
                    {"id": "all"},
                    {
                        "id": "roots",
                        "include": ["qa:root", "qa:trunk"],
                        "ground_y": None,
                        "anchor_blocks": ["qa:trunk"],
                    },
                ]
            },
        )
        self.assertEqual([group["unanchored"] for group in r["groups"]], [0, 1])
        self.assertEqual(r["issues"][0]["bounds"], [14, -6, 8, 15, -6, 8])

    def test_span_with_both_supports_outside_report(self):
        bridge = Scene("qa:arch", (36, 6, 1))
        bridge.box((0, 4, 0), (35, 4, 0), STONE, uid="beam")
        for x in (0, 35):
            bridge.box((x, 0, 0), (x, 3, 0), STONE)
        level = Level("qa:map", (36, 6, 1), origin=(-18, 64, -2)).layer("arch", "structure", bridge)
        spec = {"region": [-1, 68, -2, 1, 68, -2]}
        self.assertTrue(audit_integrity(level.compile(), spec)["passed"])
        cut = Scene("qa:cut", (36, 4, 1)).box((0, 0, 0), (35, 3, 0), AIR)
        below = level.layer("cut", "structure", cut).compile()
        (row,) = audit_integrity(below, spec)["issues"]
        self.assertEqual(row["bounds"], [-18, 68, -2, 17, 68, -2])
        self.assertEqual((row["blocks"], row["layer"], row["node"]), (36, "arch", "arch/@beam"))
        self.assertIn(row["world"][0], [-1, 0, 1])
        hidden = audit_integrity(below, {"region": [-18, 64, -2, 17, 66, -2]})
        self.assertTrue(hidden["passed"])
        self.assertEqual(hidden["groups"][0]["unanchored"], 1)

    def test_explicit_island_anchor_and_unrelated_rock(self):
        data = bytearray(7 * 4)
        data[2::4] = bytes([1, 1, 1, 2, 0, 0, 1])
        vol = PackedMap([7, 4, 1], [AIR, STONE, "minecraft:water"], data, origin=(-6, -4, 9))
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp) / "result"
            report = audit_integrity(vol, {"anchors": [[-5, -2, 9]]}, output=d)
            self.assertEqual(Path(d, "integrity.json").is_file(), True)
            self.assertEqual(Texture(Path(d, "issues.png").read_bytes()).w, 84)
        (row,) = report["issues"]
        self.assertEqual(row["world"], [0, -2, 9])
        self.assertEqual(row["blocks"], 1)
        self.assertEqual(render_issues(report)[:4], b"\x89PNG")
        with self.assertRaises(StudioError):
            audit_integrity(vol, {"anchors": [[-3, -2, 9]]})
        self.assertEqual(vol.voxels, bytes(data))

    def test_groups_and_independent_attachments(self):
        s = Scene("qa:plants", (5, 6, 1))
        s.box((0, 0, 0), (0, 5, 0), STONE)
        s.box((1, 3, 0), (1, 4, 0), "qa:stem")
        s.block((1, 2, 0), "qa:tip").block((1, 5, 0), "qa:root")
        s.block((2, 2, 0), "qa:sand")
        s.block((0, 1, 0), "qa:cache")
        s.block((3, 2, 0), "qa:torch[facing=east]")
        rules = [
            {
                "id": "vine",
                "direction": "up",
                "match": ["qa:tip"],
                "through": ["qa:stem"],
                "accept": ["qa:root"],
            },
            {"id": "gravity", "match": ["qa:sand"]},
            {"id": "cache", "match": ["qa:cache"], "clearance": 1},
            {"id": "torch", "match": ["qa:torch[facing=east]"], "direction": "west", "accept": ["qa:sand"]},
        ]
        scene = s.compile()
        report = audit_supports(scene, rules)
        self.assertEqual(report["counts"], {"unsupported": 1, "clearance": 1})
        self.assertEqual([q["failed"] for q in report["rules"]], [0, 1, 1, 0])
        self.assertEqual(report["issues"][1]["neighbor"]["world"], [2, 1, 0])
        spec = {
            "groups": [
                {"id": "root", "include": ["qa:root", "qa:stem", "qa:tip"], "anchor_blocks": ["qa:root"]},
                {"id": "sand", "include": ["qa:sand"]},
            ]
        }
        self.assertEqual(audit_integrity(scene, spec)["issues"][0]["rule"], "sand")
        self.assertTrue(audit_integrity(scene)["passed"])
        s.block((1, 5, 0), AIR)
        self.assertEqual(audit_supports(s.compile(), rules)["counts"]["unsupported"], 2)

    def test_palette_full_overlay_and_bounded_details(self):
        base = PackedMap([8, 3, 1], [AIR] + [f"qa:b{i}" for i in range(255)], bytes([0, 0, 255, 0, 0, 0] * 4))
        arch = Scene("qa:extra", (8, 3, 1)).block((1, 2, 0), "qa:additional")
        view = Level("qa:test", base=base).layer("extra", "terrain", arch).compile()
        report = audit_integrity(view, {"limit": 1})
        self.assertEqual((report["failures"], report["truncated"]), (3, 2))
        self.assertEqual(report["issues"][0]["blocks"], 3)
        self.assertEqual(len(base.palette), 256)

    def test_random_runs_match_six_neighbor_oracle(self):
        rng = random.Random(151)
        sx, h, sz = 9, 8, 7
        for n in range(45):
            slots = bytes(int(rng.random() < (n + 1) / 48) for _ in range(sx * sz * h))
            scene = PackedMap((sx, h, sz), [AIR, STONE], slots)
            remaining = {(i // h % sx, i % h, i // h // sx) for i, v in enumerate(slots) if v}
            parts = []
            count = 0
            while remaining:
                queue = [remaining.pop()]
                for p in queue:
                    for d in ((1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1)):
                        q = add(p, d)
                        if q in remaining:
                            queue.append(q)
                            remaining.remove(q)
                count += 1
                if min(y for _, y, _ in queue) > 0:
                    parts.append((len(queue), [*map(min, zip(*queue)), *map(max, zip(*queue))]))
            result = audit_integrity(scene)
            self.assertEqual(result["groups"][0]["components"], count)
            self.assertEqual(sorted((r["blocks"], r["bounds"]) for r in result["issues"]), sorted(parts))
