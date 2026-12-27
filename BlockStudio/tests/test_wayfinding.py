import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from blockstudio import Scene, StudioError, audit_guidance, audit_journey, pick
from blockstudio.common import load
from blockstudio.render import browser_binary


def trip(mode, start, end):
    return {
        "id": "test",
        "from": start,
        "to": end,
        "start_mode": mode,
        "goal_mode": mode,
        "space": "local",
        "modes": {mode: {}},
    }


class Wayfinding(unittest.TestCase):
    def test_blocked_offscreen_competing_and_visible_parts(self):
        s = Scene("test:look", (12, 7, 7), origin=(-10, 63, -11))
        s.box((0, 0, 3), (9, 0, 3), "minecraft:stone")
        s.box((5, 2, 3), (5, 3, 3), "minecraft:stone", uid="wall")
        s.block((10, 2, 3), "minecraft:sea_lantern")
        s.block((4, 2, 3), "minecraft:glowstone")
        c = s.compile()
        spec = trip("walk", [1, 1, 3], [2, 1, 3])
        spec.update(guidance={"shots": 0})
        # Deliberately face east for a short walk before the window.
        s.block((3, 2, 3), "minecraft:glass")
        spec["guidance"].update(
            landmarks=[
                {"id": "signal", "at": [10, 2, 3], "required": True},
                {"id": "partial", "points": [[10, 2, 3], [4, 2, 3]]},
                {"id": "rear", "at": [0, 2, 3]},
                {"id": "distraction", "at": [4, 2, 3], "role": "competitor", "size": 3},
            ]
        )
        report = audit_journey(s.compile(), spec)
        g = report["guidance"]
        self.assertTrue(report["reachable"])
        self.assertFalse(report["passed"])
        f = g["frames"][0]["targets"]
        self.assertEqual(f["signal"]["reason"], "occluded")
        self.assertEqual(f["signal"]["blocker"]["world"], [-6, 65, -8])
        self.assertEqual(f["partial"]["fraction"], 0.5)
        self.assertEqual(f["rear"]["reason"], "offscreen")
        self.assertIn("competing_landmark", {w["reason"] for w in g["warnings"]})
        self.assertEqual(g["failures"][0], {"reason": "never_visible", "id": "signal"})
        with self.assertRaises(StudioError):
            audit_guidance(c, report, {})

    def test_turn_next_cue_and_blind_limit(self):
        s = Scene("test:corners", (7, 6, 7))
        s.box((1, 0, 1), (4, 0, 1), "minecraft:stone")
        s.box((4, 0, 1), (4, 0, 5), "minecraft:stone")
        s.block((4, 2, 6), "minecraft:sea_lantern")
        c = s.compile()
        r = audit_journey(c, trip("walk", [1, 1, 1], [4, 1, 5]))
        g = audit_guidance(
            c,
            r,
            {"every": 40, "max_blind": 1, "landmarks": [{"id": "post", "at": [4, 2, 6], "required": True}]},
        )
        self.assertEqual([f["index"] for f in g["frames"]], [0, 3, 4, 7])
        self.assertTrue(g["frames"][1]["turn"])
        self.assertEqual(g["landmarks"]["post"]["first_visible"], 4)
        self.assertEqual(g["blind_spans"], [[0, 4]])
        self.assertEqual(g["failures"][0]["reason"], "blind_gap")
        self.assertFalse(g["passed"])

    def test_underwater_distance_and_occluding_node(self):
        s = Scene("test:bay", (11, 6, 3))
        s.box((0, 0, 0), (10, 4, 2), "minecraft:water")
        s.block((6, 2, 1), "minecraft:stone", uid="reef")
        c = s.compile()
        r = audit_journey(c, trip("swim", [0, 1, 1], [2, 1, 1]))
        guide = {"landmarks": [{"id": "gate", "at": [9, 2, 1]}], "shots": 0}
        t = audit_guidance(c, r, dict(guide, water_range=4))["frames"][0]["targets"]["gate"]
        self.assertEqual(t["reason"], "range")
        t = audit_guidance(c, r, guide)["frames"][0]["targets"]["gate"]
        self.assertEqual(t["reason"], "occluded")
        self.assertEqual(t["blocker"]["node"], "@reef")
        self.assertEqual(t["blocker"]["world"], [6, 2, 1])

    def test_underwater_and_inverted_camera_pixel_pick(self):
        try:
            browser_binary()
        except StudioError:
            self.skipTest("No WebGL2 renderer installed")
        with TemporaryDirectory() as d:
            for mode in ("swim", "inverted"):
                with self.subTest(mode=mode):
                    s = Scene("test:eye", (24, 8, 3), origin=(-23, 65, -4))
                    if mode == "swim":
                        s.box((0, 0, 0), (23, 6, 2), "minecraft:water")
                        start, end = [10, 4, 1], [10, 2, 1]
                        target = (10, 0, 1)
                    else:
                        s.box((0, 6, 0), (23, 6, 2), "minecraft:stone")
                        start, end = [10, 6, 1], [11, 6, 1]
                        target = (13, 4, 1)
                    s.block(target, "minecraft:sea_lantern", uid="light")
                    cfg = trip(mode, start, end)
                    cfg.update(guidance={"shots": 1, "width": 192, "height": 128, "radius": 6})
                    out = Path(d) / mode
                    r = audit_journey(s.compile(), cfg, output=out)
                    self.assertTrue(r["passed"])
                    frame = r["guidance"]["frames"][0]
                    path = out / "views" / frame["image"]
                    lens = load(path.with_suffix(".camera.json"))
                    self.assertEqual(lens.get("inverted", False), mode == "inverted")
                    hit = pick(path, 96, 64)
                    self.assertEqual(hit["world"], (target[0] - 23, target[1] + 65, -3))
                    self.assertEqual(hit["node"]["uid"], "@light")
                    self.assertIn(path.name, (out / "index.html").read_text(encoding="utf8"))
