"""Offline trace coverage. Optional JVM fixture comes from Gradle checkRigPose."""

from __future__ import annotations

import math
import os
import tempfile
import unittest
from pathlib import Path

from entitystudio import combat_trace as trace
from entitystudio import geometry
from entitystudio.cli import command
from entitystudio.pose import rotation
from entitystudio.schema import read, revision
from entitystudio.trace_collision import first_contact, intersects
from entitystudio.trace_evidence import INPUT
from entitystudio.trace_report import export
from entitystudio.trace_tracks import PlayerTrack, RootTrack

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
CRAB = ROOT / "entities/crystal_crab.json"
JVM = ROOT / "runtime/build/combat-trace-fixture.json"


class Contacts(unittest.TestCase):
    def test_between_samples_relative_motion_and_corners(self):
        box = [-0.3, 0, -0.3, 0.3, 1.8, 0.3]
        a, b = [-2, 1, 0], [2, 1, 0]
        self.assertAlmostEqual(first_contact(a, b, 0.2, box), 0.375)
        self.assertAlmostEqual(first_contact(a, b, 0, box), 0.425)
        self.assertIsNone(first_contact(a, b, 0.2, box, [3.7, 0, -0.3, 4.3, 1.8, 0.3]))
        # A point within the radius of a face plane can miss the rounded corner.
        x = [0.49, 0.4, 0.49]
        self.assertIsNone(first_contact(x, x, 0.2, box))
        self.assertEqual(first_contact([0.5, 0.4, 0], [0.5, 0.4, 0], 0.2, box), 0)
        self.assertAlmostEqual(
            first_contact([0, 2, 0], [0, 2, 0], 0, box, [-0.3, 0, -0.3, 0.3, 2.2, 0.3]), 0.5
        )
        self.assertIsNone(first_contact([0, 2, 0], [0, 2, 0], 0.1, box))

    def test_shapes_and_sector_boundaries(self):
        axes = rotation((0, 0, 0))
        origin = [0, 0, 0]
        zone = {"pos": origin, "axes": axes, "radius": 1, "height": 1}
        for kind in ("cylinder", "sector"):
            s = {**zone, "kind": kind, "angle": 60 if kind == "sector" else 360}
            self.assertTrue(intersects(s, [-2, 0.49, 0.9, 2, 1, 1.1]))
            self.assertFalse(intersects(s, [-0.1, 0.51, 0.8, 0.1, 1, 0.9]))
            self.assertFalse(intersects(s, [0.8, 0.1, 0.8, 0.9, 0.2, 0.9]))
        s = {**zone, "kind": "sector", "angle": 270}
        self.assertFalse(intersects(s, [-0.1, 0.1, -0.9, 0.1, 0.2, -0.8]))
        self.assertTrue(intersects(s, [0.6, 0.1, -0.45, 0.7, 0.2, -0.35]))
        s = {**zone, "kind": "sector", "angle": 10}
        self.assertTrue(intersects(s, [0.035, 0, 0.25, 0.12, 0.1, 0.6]))
        self.assertFalse(intersects(s, [0.1, 0, 0.25, 0.12, 0.1, 0.6]))
        self.assertTrue(
            intersects(
                {**zone, "kind": "cylinder", "axes": rotation((90, 0, 0))}, [-0.1, 0.7, 0, 0.1, 0.8, 0.1]
            )
        )
        self.assertTrue(intersects({**zone, "kind": "sphere"}, [0.99, 0, 0, 1.2, 0.1, 0.1]))
        thin = {"kind": "ray", "pos": origin, "axes": axes, "tip": [0, 0, 1]}
        self.assertFalse(intersects(thin, [0.01, 0, 0.5, 0.4, 0.1, 0.8]))
        self.assertTrue(intersects({**thin, "kind": "capsule", "radius": 0.1}, [0.01, 0, 0.5, 0.4, 0.1, 0.8]))

    def test_rotating_box_sat_not_just_broad_phase(self):
        s = {"kind": "box", "pos": [0, 0, 0], "axes": rotation([0, 45, 0]), "size": [2, 1, 0.1]}
        self.assertTrue(intersects(s, [0.6, 0, -0.7, 0.7, 0.1, -0.6]))
        self.assertFalse(intersects(s, [0.6, 0, 0.6, 0.7, 0.1, 0.7]))
        self.assertTrue(intersects({**s, "axes": rotation([0, 0, 0])}, [1, 0, 0, 2, 0.1, 0.2]))

    def test_shortest_turn_and_pose_steps(self):
        root = RootTrack(
            [{"tick": 0, "position": [0, 1, 0], "yaw": 179}, {"tick": 2, "position": [2, 1, 0], "yaw": -179}],
            3,
        )
        self.assertEqual(root.at(1)[:2], ([1, 1, 0], 180))
        p = PlayerTrack(
            {
                "movement": [
                    {"tick": 0, "position": [0, 0, 0]},
                    {"tick": 1, "position": [0, 0.5, 0], "pose": "swimming"},
                ]
            },
            2,
        )
        self.assertAlmostEqual(p.at(1, before=True)[4], 2.3)
        self.assertAlmostEqual(p.at(1)[4], 1.1)
        self.assertAlmostEqual(p.at(2)[4], 1.1)


class Trace(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = read(CRAB)
        cls.plan = trace.load_plan(EXAMPLES / "turning_charge.yaml")
        cls.capture = read(EXAMPLES / "trace_evidence.json")
        cls.single = {k: v for k, v in cls.plan.items() if k not in ("players", "grid")}
        cls.single["player"] = cls.plan["players"][0]

    def test_moving_vs_frozen_path(self):
        r = trace.inspect(self.data, self.single)
        self.assertAlmostEqual(r["worstPath"]["distance"], 1.9689686, places=5)
        self.assertEqual(len(r["frames"]), 33)
        tip = r["socket"]
        last = r["frames"][-1]
        self.assertEqual(last["shape"]["path"][0], r["frames"][0]["sockets"][tip]["pos"])
        self.assertEqual(
            last["legacyPath"],
            geometry.sample(self.data, "tidal_crush", 24, origin=[0, 0, 3], yaw=60)["volumes"]["dive"][
                "path"
            ],
        )
        self.assertEqual(
            sum(
                not geometry.contains({**last["shape"], "path": last["legacyPath"]}, p)
                for p in last["shape"]["path"]
            ),
            5,
        )
        self.assertTrue(last["damageCue"])
        self.assertIsNone(r["players"][0]["firstServerHit"])
        self.assertTrue(last["contacts"]["front"]["part"])
        self.assertLess(r["players"][0]["delay"], 0)
        self.assertGreater(math.hypot(*last["sockets"][tip]["velocity"]), 0)

    def test_static_compatibility_and_retime(self):
        cfg = {
            "animation": "tidal_crush",
            "attack": {"policy": "legacy"},
            "player": {"position": [0, 0, 2]},
            "hit": 12,
            "duration": 25,
        }
        r = trace.inspect(self.data, cfg)
        self.assertEqual(r["window"], [10, 12])
        self.assertEqual(r["worstPath"]["distance"], 0)
        for f in r["frames"]:
            self.assertEqual(f["legacyPath"], f["shape"]["path"])
            self.assertEqual(f["contacts"]["player"]["legacy"], f["contacts"]["player"]["selected"])
        self.assertEqual(r["frames"][-1]["shape"]["times"][0], 10)
        stage = trace.inspect(
            self.data,
            {
                "animation": "slam",
                "stage": 2,
                "attack": {"bones": ["claw_right"]},
                "player": {"position": [0, 0, 3]},
            },
        )
        self.assertEqual(stage["frames"][0]["tick"], 12)
        self.assertEqual(stage["frames"][0]["shape"]["radius"], self.data["boss"]["rage"]["radius"])

    def test_multiple_feeds_and_unknown_custom(self):
        attack = {**self.single["attack"], "policy": "custom"}
        base = {
            "format": INPUT,
            "dimension": "minecraft:overworld",
            "actor": "A",
            "cast": 1,
            "startGameTime": 100,
            "entity": self.data["id"],
            "revision": revision(self.data),
            "animation": "tidal_crush",
        }
        feeds = [
            {**base, "hits": [{"gameTime": 123, "player": "front", "result": "immune"}]},
            {
                **base,
                "server": [
                    {
                        "tick": 24,
                        "volume": "dive",
                        "region": {"kind": "sphere", "pos": [-3.5, 1, 4.45], "radius": 1},
                    }
                ],
                "vfx": [
                    {"tick": 23.02, "socket": "right_claw_tip", "position": [0, 0, 100], "follow": False}
                ],
                "bones": [{"tick": 22, "bone": "claw_right", "position": [0, 0, 50]}],
                "sockets": [{"tick": 22, "socket": "right_claw_tip", "position": [0, 0, 50]}],
            },
        ]
        r = trace.inspect(self.data, {**self.single, "attack": attack}, captures=feeds)
        self.assertIn("missingServerSamples", r["evidence"]["warnings"])
        self.assertIsNone(r["frames"][0]["contacts"]["front"]["selected"])
        self.assertTrue(r["frames"][-1]["contacts"]["front"]["selected"])
        self.assertIsNone(r["players"][0]["firstServerHit"])
        self.assertEqual(r["players"][0]["counts"]["result.immune"], 1)
        self.assertNotIn("vfxDrift", r["issues"])
        self.assertEqual(r["issues"]["boneDrift"], 1)
        self.assertEqual(r["issues"]["socketDrift"], 1)
        self.assertIn(23.02, [f["tick"] for f in r["frames"]])
        for invalid in (
            {"dimension": "minecraft:the_end"},
            {"actor": "b"},
            {"cast": 2},
            {"revision": "bad"},
            {"startGameTime": 101},
        ):
            with self.assertRaises(ValueError):
                trace.inspect(self.data, self.single, captures=[base, {**base, **invalid}])

    def test_damage_observation_is_distinct_from_coverage(self):
        def inspect(outcome):
            doc = {**self.capture, "hits": [{"tick": 24, "player": "front", "result": outcome}]}
            return trace.inspect(self.data, self.single, captures=[doc])

        mismatch = inspect("outside")
        self.assertEqual(mismatch["issues"]["outcomeDiff"], 1)
        self.assertTrue(mismatch["frames"][-1]["contacts"]["front"]["outcomeDiff"])
        self.assertNotIn("outcomeDiff", inspect("blocked")["issues"])

    def test_default_uses_feet_not_center(self):
        r = trace.inspect(
            self.data,
            {
                "animation": "slam",
                "attack": {"bones": ["claw_right"], "policy": "legacy"},
                "movement": [{"tick": 0, "position": [0, 0, 0], "yaw": 0, "aim": [0, 0, 2]}],
                "player": {"position": [0, 2.2, 2]},
            },
        )
        c = r["frames"][0]["contacts"]["player"]
        self.assertTrue(c["selected"])
        self.assertFalse(c["center"])

    def test_invalid_input(self):
        for extra in (
            {"sampling": {"substeps": 0}},
            {"stage": 2},
            {"movement": list(reversed(self.plan["movement"]))},
            {"grid": {"nx": 30, "nz": 40, "origin": [0, 0, 0]}},
            {"attack": {"bones": ["missing"]}},
            {"attack": {"volume": "crushing_claw"}},
            {"player": {"box": [1, 0, 0, 0, 0, 0]}},
            {"player": {"position": [0, 0, float("nan")]}},
            {"attack": {"policy": "unknown"}},
        ):
            with self.assertRaises(ValueError):
                trace.inspect(self.data, {**self.single, **extra})
        with tempfile.TemporaryDirectory() as dest:
            path = Path(dest) / "dup.yaml"
            path.write_text("animation: idle\nanimation: walk\n", encoding="utf8")
            with self.assertRaises(ValueError):
                trace.load_plan(path)

    def test_cli_grid_and_exports(self):
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp) / "report"
            args = [
                "combat-trace",
                "--source",
                str(CRAB),
                "--plan",
                str(EXAMPLES / "turning_charge.yaml"),
                "--out",
                str(out),
                "--capture",
                str(EXAMPLES / "trace_evidence.json"),
                "--strict",
            ]
            result = command(args)
            self.assertFalse(result["ok"])
            self.assertEqual(result["players"], 67)
            r = read(result["results"])
            self.assertIn("synthetic", r["evidence"]["warnings"])
            self.assertEqual(len(r["grid"]), 63)
            self.assertEqual(r["players"][0]["firstServerHit"], 24)
            self.assertEqual(len(Path(result["csv"]).read_text("utf-8-sig").splitlines()), 33 * 67 + 1)
            self.assertIn("vfxDrift", r["issues"])
            self.assertIn("serverShapeDiff", r["issues"])
            self.assertNotIn("/*DATA*/null", Path(result["report"]).read_text("utf8"))
            with self.assertRaises(ValueError):
                export(self.data, r, out)

    def test_untrusted_labels_remain_text(self):
        user = "=T</script><script>alert(0)</script>"
        r = trace.inspect(self.data, {**self.single, "player": {**self.single["player"], "id": user}})
        with tempfile.TemporaryDirectory() as base:
            out = export(self.data, r, Path(base) / "report")
            self.assertNotIn(user, (out / "index.html").read_text("utf8"))
            self.assertIn("'=T", (out / "contacts.csv").read_text("utf-8-sig"))

    @unittest.skipUnless(JVM.exists(), "Run runtime/gradlew checkRigPose for Java parity")
    def test_java_recorder_roundtrip(self):
        r = trace.inspect(self.data, self.single, captures=[read(JVM)])
        self.assertEqual(r["evidence"]["overrides"], ["movement", "players"])
        for f in r["frames"]:
            for o in f["observations"]:
                for key in ("anchorError", "error", "pathError", "sizeError"):
                    self.assertLess(o.get(key, 0), 1e-5)
        self.assertEqual(r["players"][0]["counts"]["result.rejected"], 1)
        self.assertIsNone(r["players"][0]["firstServerHit"])

    @unittest.skipUnless(os.getenv("STUDIO_TEST_BROWSER"), "Enable the installed headless browser")
    def test_offline_replay(self):
        from playwright.sync_api import sync_playwright

        from entitystudio.feedback import _browser

        with tempfile.TemporaryDirectory() as tmp, sync_playwright() as engine:
            plan = {**self.single, "grid": {"origin": [0, 0, 0], "nx": 2, "nz": 2}}
            out = export(self.data, trace.inspect(self.data, plan), Path(tmp) / "trace")
            b = _browser(engine)
            page = b.new_page()
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto((out / "index.html").as_uri())
            page.wait_for_function("!!window.EntityStudioTrace")
            page.click("#issue")
            self.assertLess(page.evaluate("EntityStudioTrace.state().tick"), 24)
            page.click("#worst")
            self.assertEqual(page.evaluate("EntityStudioTrace.state().tick"), 24)
            page.locator("#heat button").first.click()
            self.assertEqual(page.evaluate("EntityStudioTrace.state().player"), "grid-0-0")
            page.click("#top")
            page.click("#prev")
            page.click("#next")
            self.assertEqual(errors, [])
            b.close()
