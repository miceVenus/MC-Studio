"""Read-only shared-clock integration, perspective and matched PNG regression."""

from __future__ import annotations

import math
import os
import runpy
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

from PIL import Image

from entitystudio import distance_review, feedback, joint, trace_evidence
from entitystudio.schema import read, revision
from entitystudio.surface import decode

BASE = Path(__file__).resolve().parents[1]
pair = runpy.run_path(str(BASE / "examples/material_trial.py"))["pair"]


class JointReview(unittest.TestCase):
    def setUp(self):
        models, _ = pair()
        self.source = models["A"]
        self.plan = read(BASE / "examples/refraction_joint.json")

    def test_order_and_lock(self):
        before = revision(self.source)
        sampler = joint.JointSampler(self.source, self.plan)
        ticks = [119, 13, 109, 96, 96.75, 12, 138, 149, 150, 151]
        report = sampler.batch(ticks)
        self.assertEqual(report["revision"], before)
        self.assertEqual(report["evidence"]["status"], "untested")
        self.assertEqual(report["frames"], [sampler.sample(t) for t in ticks])
        sorted_rows = sampler.batch(sorted(ticks))["frames"]
        self.assertEqual(sorted(report["frames"], key=lambda f: f["tick"]), sorted_rows)
        frame = report["frames"][4]
        self.assertEqual(frame["partial"], 0.75)
        self.assertEqual(frame["gameTime"], 6096)
        self.assertEqual(frame["active"], ["laser"])
        wire = sampler.at(96.75)
        self.assertEqual(wire["rig"][0][0], frame["bones"]["shell"]["pos"])
        self.assertAlmostEqual(math.hypot(*wire["rig"][0][1]), 1 / 16)
        self.assertIn("mask", frame["bones"])
        self.assertTrue({"throat", "heart", *(f"clasp_{i}" for i in range(8))} <= frame["sockets"].keys())
        self.assertEqual(frame["ray"]["origin"], [0, 67.52, 3.14])
        self.assertEqual(frame["ray"]["aim"], [0, 65.62, 15])
        self.assertNotEqual(frame["ray"]["origin"], frame["sockets"]["throat"]["pos"])
        self.assertEqual(frame["observations"], [])
        self.assertIsNone(sampler.sample(12.99)["ray"])
        self.assertEqual(sampler.sample(119)["active"], ["fade"])
        self.assertEqual(sampler.sample(138)["clip"], "stunned")
        self.assertIn("pearl_open", [e["id"] for e in sampler.sample(150)["events"]])
        self.assertEqual(before, revision(self.source))

    def test_retime_and_marker_conflict(self):
        shifted = deepcopy(self.plan)
        shifted["events"].update(fire=100, eligibleAgain=113, end=123, fadeEnd=131)
        a = joint.JointSampler(self.source, self.plan)
        b = joint.JointSampler(self.source, shifted)
        self.assertNotEqual(a.clock, b.clock)
        self.assertEqual(b.sample(99.75)["active"], ["warning"])
        self.assertEqual(a.sample(96)["sockets"], b.sample(100)["sockets"])
        self.assertEqual(b.sample(100)["poseTick"], 96)
        self.assertEqual([r["id"] for r in b.sample(100)["events"]], ["fire", "lance"])
        self.assertEqual(b.sample(119)["active"], ["laser"])
        self.assertEqual(b.sample(123)["active"], ["fade"])
        self.source["timelines"]["stunned"][0]["tick"] = 14
        b = joint.JointSampler(self.source, shifted)
        self.assertEqual(b.sample(150)["events"], [])
        self.assertEqual(b.sample(152)["events"][0]["id"], "pearl_open")
        shifted["events"]["pearl_open"] = 150
        with self.assertRaisesRegex(ValueError, "events/pearl_open.*timelines/stunned/pearl_open"):
            joint.JointSampler(self.source, shifted)

    def test_capture_scope(self):
        identity = {k: self.plan["identity"][k] for k in trace_evidence.IDENTITY}
        doc = {
            "format": trace_evidence.INPUT,
            "entity": self.source["id"],
            "revision": revision(self.source),
            "animation": "prism",
            "hits": [{"gameTime": 6096, "player": "p", "result": "hit", "damage": 4}],
            "synthetic": True,
            **identity,
        }
        env = {"clockRevision": revision(self.plan["events"]), "trace": doc}
        sampler = joint.JointSampler(self.source, self.plan, capture=env)
        self.assertEqual(sampler.evidence["status"], "insufficient")
        self.assertEqual(sampler.sample(96)["observations"][0]["damage"], 4)
        self.assertEqual(sampler.sample(96.5)["observations"], [])
        for key in (*trace_evidence.IDENTITY, "revision", "animation", "clockRevision"):
            case = deepcopy(env)
            (case if key == "clockRevision" else case["trace"])[key] = "other"
            with self.assertRaises(ValueError, msg=key):
                joint.JointSampler(self.source, self.plan, capture=case)

    def test_world_projection_is_fixed_over_root_motion(self):
        self.plan["movement"][2].update(position=[2, 65, 3], yaw=90)
        frame = joint.JointSampler(self.source, self.plan).sample(74)
        view = frame["view"]
        self.assertEqual(view["camera"], self.plan["camera"])
        self.assertAlmostEqual(view["horizontal"], math.hypot(2, 5))
        self.assertEqual(joint.project(view, view["camera"]["target"]), [480, 270])
        self.assertIsNone(joint.project(view, view["camera"]["eye"]))
        mouth = frame["sockets"]["throat"]
        x, y, z = mouth["modelPx"]
        for a, b in zip(mouth["pos"], (2 - z / 16, 65 + y / 16, 3 + x / 16)):
            self.assertAlmostEqual(a, b)
        cfg = distance_review.plan_for(self.source, {"clips": {"idle": [0]}})
        cams = distance_review.cameras(cfg, [1, 64, 2], 73)
        self.assertEqual(tuple(cams), (5, 15, 30, 60))
        for d, c in cams.items():
            self.assertAlmostEqual(math.hypot(c["eye"][0] - 1, c["eye"][2] - 2), d)

    @unittest.skipUnless(os.getenv("STUDIO_TEST_BROWSER"), "Requires a local Chromium")
    def test_replay_lod_pick_and_overlay(self):
        models, recipes = pair()
        plan = {
            "clips": {"idle": [0, 0.5]},
            "size": "256x144",
            "azimuth": 16,
            "targetHeight": 2.04,
            "lod": "auto",
            "watch": {"eye": ["mask"]},
            "movement": {
                "idle": [
                    {"tick": 0, "position": [0, 0, 0], "yaw": 15},
                    {"tick": 1, "position": [0, 0, 0.5], "yaw": 30},
                ]
            },
        }
        with tempfile.TemporaryDirectory() as folder:
            dest = Path(folder)
            distance_review.run(models["A"], dest / "a", plan=plan)
            root = dest / "b"
            r = distance_review.run(
                models["A"], root, baseline=dest / "a", variant=models["B"], recipes=recipes
            )
            self.assertEqual(r["summary"]["aaMaxChannel"], 0)
            self.assertEqual(len(r["frames"]), 8)
            self.assertEqual(r["frames"][0]["view"]["camera"], r["frames"][4]["view"]["camera"])
            self.assertNotEqual(r["frames"][0]["view"]["horizontal"], r["frames"][4]["view"]["horizontal"])
            row = r["frames"][0]
            self.assertTrue((root / "index.html").is_file())
            self.assertTrue((root / row["sheet"]).is_file())
            self.assertTrue((root / row["diff"]["image"]).is_file())
            close = row["versions"]["A"]
            far = r["frames"][3]["versions"]["A"]
            self.assertTrue(close["coverage"]["cropped"])
            self.assertNotIn("overview", far)
            self.assertTrue((root / close["overview"]).is_file())
            self.assertGreater(close["coverage"]["pixels"], far["coverage"]["pixels"])
            self.assertEqual(far["lod"]["level"], 2)
            meta = read(root / close["metadata"])
            table = read(root / ("faces-" + meta["faceTable"]["sha256"] + ".json"))["faces"]
            with Image.open(root / close["ids"]) as img:
                x, y = next(
                    (x, y)
                    for y in range(img.height)
                    for x in range(img.width)
                    if (code := decode(img.getpixel((x, y)))) and table[code]["draw"]["mode"] == "mapped"
                )
            picked = feedback.pick(root / close["image"], x, y)
            self.assertTrue(picked["hit"])
            self.assertEqual(picked["draw"]["skin"], "study")
            self.assertEqual(picked["draw"]["authorRecipe"]["seed"], 27)
            self.assertIsNotNone(picked["sourcePixel"])
            self.assertTrue((root / close["overlay"]).is_file())
            (root / close["uv"]).write_bytes(b"stale")
            with self.assertRaisesRegex(ValueError, "Stale"):
                feedback.pick(root / close["image"], x, y)
