"""Numerical and editing invariants. No JVM or browser required."""

from __future__ import annotations

import copy
import hashlib
import json
import math
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from entitystudio import edits, parts
from entitystudio.author import document
from entitystudio.compiler import compile_one, contract
from entitystudio.geometry import contains, sample, trail
from entitystudio.handoff import export
from entitystudio.schema import read, revision, validate
from entitystudio.timeline import COMBAT, schedule
from entitystudio.workspace import starter

BASE = Path(__file__).resolve().parents[1]


class Motion(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = read(BASE / "entities/crystal_crab.json")

    def test_crab_schedule(self):
        data = self.data
        sequence = schedule(data, "tidal_crush")
        combat = [e for e in sequence["events"] if e["track"] == "combat"]
        self.assertEqual(
            [(e["action"], e["tick"]) for e in combat], list(zip(COMBAT, [0, 8, 16, 24, 28, 40], strict=True))
        )
        self.assertEqual(3, len(sample(data, "tidal_crush", 24)["events"]))
        self.assertEqual(schedule(data, "slam", stage=2)["hit"], 12)
        rage = sample(data, "slam", 12, stage=2)
        self.assertEqual(rage["poseTick"], 16)
        self.assertEqual(rage["volumes"]["landing"]["radius"], 2.2)
        self.assertEqual(
            rage["sockets"]["right_claw_tip"]["pos"],
            sample(data, "slam", 16)["sockets"]["right_claw_tip"]["pos"],
        )
        self.assertEqual(schedule(data, "tidal_crush", hit=12, duration=20)["events"][-1]["tick"], 20)
        self.assertEqual(schedule(starter("test"), "strike")["hit"], 12)

    def test_invalid_events(self):
        cases = [("tick", 7), ("socket", "none"), ("volume", "weak_point"), ("id", "end"), ("action", "oops")]
        for key, value in cases:
            with self.subTest(key=key):
                data = copy.deepcopy(self.data)
                cue = next(e for e in data["timelines"]["tidal_crush"] if e["action"] == "damage")
                cue[key] = value
                with self.assertRaises(ValueError):
                    validate(data)
        for key, field, value in [
            ("sockets", "bone", "missing"),
            ("volumes", "socket", "missing"),
            ("volumes", "end", 21),
        ]:
            data = copy.deepcopy(self.data)
            data[key]["dive" if key == "volumes" else "mouth"][field] = value
            with self.assertRaises(ValueError):
                validate(data)

    def test_sweep(self):
        shape = sample(self.data, "tidal_crush", 24)["volumes"]["dive"]
        self.assertEqual(len(shape["path"]), 21)
        self.assertGreater(math.dist(shape["pos"], [-1.5, 0.9, 3.65]), shape["radius"])
        self.assertTrue(contains(shape, [-1.5, 0.9, 3.65]))
        self.assertFalse(contains(shape, [0.9, 0.9, 3.65]))
        self.assertNotIn("dive", sample(self.data, "tidal_crush", 24.1)["volumes"])
        path = trail(self.data, "tidal_crush", "right_claw_tip", 20, 24, 0.2)
        self.assertEqual([row["pos"] for row in path], shape["path"])
        self.assertEqual(len(trail(self.data, "idle", "mouth", 1, 1)), 1)

    def test_coordinate_frames(self):
        custom = copy.deepcopy(self.data)
        custom["volumes"]["dive"]["socket"] = "$aim"
        aimed = sample(custom, "tidal_crush", 24, origin=[-6, 3, 4], yaw=35, aim=[-4, 3, 5])
        self.assertEqual(aimed["volumes"]["dive"]["path"], [[-4, 3, 5]] * 21)
        a = sample(self.data, "tidal_crush", 21.25)
        b = sample(self.data, "tidal_crush", 21.25, origin=[12, 208, 3], yaw=90, aim=[13, 209, 8])
        self.assertEqual(b["sockets"]["$aim"]["pos"], [13, 209, 8])
        for name, s in a["sockets"].items():
            if name == "$aim":
                continue
            x, y, z = s["pos"]
            self.assertLess(math.dist([12 - z, 208 + y, 3 + x], b["sockets"][name]["pos"]), 1e-6)
            self.assertTrue(all(abs(math.hypot(*axis) - 1) < 1e-6 for axis in s["axes"]))
        self.assertGreater(math.hypot(*b["sockets"]["right_claw_tip"]["velocity"]), 0.1)

    def test_shapes_and_scaling(self):
        data = starter("scaled")
        data["sockets"] = {"end": {"bone": "core", "offset": [4, 0, 0], "rotate": [0, 90, 0]}}
        data["clips"]["strike"]["tracks"]["core"] = [
            [0, 0, 0, 0, 0, 0, 0, 2, 1, 0.5],
            [26, 0, 0, 0, 0, 0, 0, 1, 1, 1],
        ]
        data["volumes"] = {}
        for kind, args in [
            ("sphere", {"radius": 4}),
            ("box", {"size": [4, 4, 20]}),
            ("sector", {"radius": 20, "angle": 90, "height": 6}),
            ("ray", {"length": 16}),
            ("capsule", {"radius": 1, "length": 10}),
            ("cylinder", {"radius": 12, "height": 5}),
        ]:
            data["volumes"][kind] = {"kind": kind, "role": "attack", "socket": "end", **args}
        validate(data)
        pose = sample(data, "strike", 0)
        self.assertEqual(pose["sockets"]["end"]["pos"], [0.5, 0.875, 0])
        self.assertEqual(pose["sockets"]["end"]["forward"], [1, 0, 0])
        for form in pose["volumes"].values():
            self.assertTrue(contains(form, [0.7, 0.875, 0]))
            self.assertFalse(contains(form, [1.8, 0.875, 0]))
        self.assertFalse(contains(pose["volumes"]["sector"], [0.3, 0.875, 0]))

    def test_edits_and_parts(self):
        base = revision(self.data)
        steps = read(BASE / "examples/add_claw_action.json")
        new = edits.compose(self.data, steps)
        self.assertEqual(revision(self.data), base)
        self.assertEqual(sample(new, "reef_salute", 16)["events"][0]["id"], "crest")
        new = edits.compose(
            new,
            [
                {"op": "clip", "name": "strike_two", "copy": "tidal_crush"},
                {"op": "combat", "clip": "strike_two", "ticks": [0, 6, 12, 23, 34, 40]},
                {"op": "key", "bone": "shell", "clip": "idle", "tick": 0, "scale": [1, 1.2, 1]},
            ],
        )
        self.assertEqual(schedule(new, "strike_two")["hit"], 23)
        self.assertEqual(new["clips"]["idle"]["tracks"]["shell"][-1][-3:], [1, 1.2, 1])
        part = parts.extract(self.data, "claw_right")
        obj, info = parts.attach(self.data, part, "shell", signals=True)
        self.assertEqual(info["mapping"]["bones"]["claw_right"], "claw_right_2")
        self.assertEqual(obj["sockets"]["right_palm_2"]["bone"], "claw_right_2")
        self.assertEqual(len([e for e in obj["timelines"]["tidal_crush"] if e["track"] == "combat"]), 6)
        self.assertEqual(len(parts.extract(obj, "claw_right", boxes=[0])["bones"]), 1)
        self.assertEqual(revision(self.data), base)
        self.assertEqual(json.loads(document(obj)), obj)

    def test_handoff(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = export(self.data, tmp)
            with zipfile.ZipFile(report["zip"]) as arc:
                for name, digest in json.loads(arc.read("hashes.json")).items():
                    self.assertEqual(hashlib.sha256(arc.read(name)).hexdigest(), digest)
                pose = json.loads(arc.read("poses/tidal_crush.1.jsonl").splitlines()[24])
                self.assertEqual(
                    pose["sockets"]["right_claw_tip"]["pos"],
                    sample(self.data, "tidal_crush", 24)["sockets"]["right_claw_tip"]["pos"],
                )
                expected = contract(self.data)
                self.assertEqual(json.loads(arc.read("timeline.json")), expected)
                self.assertEqual(
                    json.loads(compile_one(self.data)[2]["data/entitystudio/timelines/crystal_crab.json"]),
                    expected,
                )
            self.assertEqual(report["signals"], 14)
