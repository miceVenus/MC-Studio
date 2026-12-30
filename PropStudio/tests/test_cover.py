"""Discrete state and clip-space geometry. Does not require Minecraft or a running bridge."""

import json
import runpy
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from propstudio import FORMAT, Project, PropError
from propstudio.examples import cover, drawers, workshop
from propstudio.export import plan
from propstudio.templates import FACES, turn

KEY = "brass_shutter"
RAY = [[8, 8, -8], [8, 8, 24]]


class Cover(unittest.TestCase):
    def test_standalone_without_game_plugins(self):
        p = cover()
        expected = p.catalog().as_dict()
        with patch.dict(
            sys.modules, {k: None for k in ("blockstudio", "entitystudio", "gamebridge", "mcstudio")}
        ):
            files, _ = plan(p.compile(strict=True), mode="embedded")
            self.assertEqual(json.loads(files["catalog.json"]), expected)
            self.assertIn("src/main/java/dev/propstudio/mod_workshop/Motion.java", files)
            self.assertEqual(p.probe(KEY)["predictedEvents"][1]["tick"], 7)
            with self.assertRaisesRegex(PropError, "BlockStudio"):
                p.catalog()

    def test_retime_and_negative_control(self):
        scenarios = runpy.run_path(str(Path(__file__).with_name("cover_case.py")))["scenarios"]
        source = cover()
        revision = source.revision
        for fire in (96, 100):
            report = scenarios(source, fire)
            self.assertTrue(report["ok"])
            self.assertEqual(report["negativeControl"]["mismatches"], [fire])
            self.assertEqual(report["closeBeforeFire"]["events"][-1]["skillTick"], fire - 1)
            self.assertEqual(report["openDuringBeam"]["events"][1]["skillTick"], fire + 9)
            self.assertEqual(source.revision, revision)

    def test_directions(self):
        p = cover()
        for facing in FACES:
            ray = [turn(p * 2, FACES.index(facing) - 2)[:3] for p in RAY]
            for direction, switch in (("open", 7), ("close", 4)):
                ticks = [switch, switch - 1, 0, switch - 0.1, 10, switch]
                result = p.probe(KEY, state={"facing": facing}, direction=direction, ticks=ticks, ray=ray)
                self.assertEqual(result["serverReadback"], "not_measured")
                self.assertEqual(result["predictedEvents"][1]["tick"], switch)
                self.assertEqual(result["frames"][0], result["frames"][-1])
                for sample in result["frames"]:
                    t = sample["tick"]
                    opened = (t >= switch) == (direction == "open")
                    self.assertEqual(sample["state"]["open"], str(opened).lower())
                    self.assertEqual(sample["phase"], t if direction == "open" else 10 - t)
                    self.assertEqual(sample["collisionRay"]["hit"], not opened)
                    self.assertEqual(sample["physical"], p.inspect(KEY, state=sample["state"])["physical"])
                    if t == int(t):
                        self.assertFalse(sample["blockingMismatch"])
                self.assertEqual(p.probe(KEY, direction=direction)["frames"][0]["tick"], 0)

    def test_first_missing_tick_on_late_commit(self):
        p = cover()
        p.document["blocks"][KEY]["components"]["motion"]["collision"]["open_from"] = 6
        result = p.probe(KEY, direction="close", ticks=[5, 3, 4, 6, 0], ray=RAY)
        self.assertEqual(result["firstSampledMismatch"], 4)
        miss = result["frames"][2]
        self.assertEqual(miss["modelRay"]["element"], "leaf")
        self.assertFalse(miss["collisionRay"]["hit"])
        self.assertEqual(result["predictedEvents"][1]["tick"], 5)

    def test_interaction_model_and_collision_are_separate(self):
        p = cover()
        probe = p.probe(KEY, ticks=[0, 6, 10], origin=[-2, 12, 8], ray=RAY)
        closed, moving, opened = probe["frames"]
        self.assertEqual(closed["collisionRay"]["world"], [-1.5, 12.5, 8.09375])
        self.assertEqual(closed["ray"]["candidates"][0]["action"], "motion")
        self.assertFalse(moving["blockingMismatch"])
        self.assertNotEqual(moving["modelRay"]["point"], moving["collisionRay"]["point"])
        self.assertAlmostEqual(opened["sockets"]["beacon"]["local"][0], 0.45)
        self.assertFalse(opened["collisionRay"]["hit"])
        self.assertFalse(opened["ray"]["hit"])
        # The side panel is still present. The frame clips the lower ray even with the shutter open.
        side = p.probe(KEY, ticks=[10], ray=[[10, 8, 10], [-2, 8, 10]])["frames"][0]
        self.assertTrue(side["ray"]["hit"] and side["collisionRay"]["hit"])
        frame = p.probe(KEY, ticks=[10], ray=[[8, 1, -8], [8, 1, 24]])["frames"][0]
        self.assertTrue(frame["collisionRay"]["hit"])
        self.assertFalse(frame["ray"]["hit"])

    def test_schema_and_ownership(self):
        for bad in (
            None,
            {},
            {"open_from": 0},
            {"open_from": 11},
            {"open_from": True},
            {"open_from": 6.5},
            {"property": "facing", "open_from": 1},
        ):
            p = cover()
            p.document["blocks"][KEY]["components"]["motion"]["collision"] = bad
            with self.subTest(bad=bad), self.assertRaisesRegex(PropError, "motion.collision"):
                p.compile()
        for mode in ("switch", "cycle", "pulse", "default", "ineffective"):
            p = cover()
            b = p.document["blocks"][KEY]
            b["properties"] = {"open": [False, True]}
            if mode in ("switch", "cycle"):
                b["components"][mode] = {"property": "open"}
            elif mode == "pulse":
                b["components"]["motion"]["mode"] = mode
            elif mode == "default":
                b["properties"]["open"].reverse()
            else:
                b["variants"][0]["collision"] = b["collision"]
            with (
                self.subTest(mode=mode),
                self.assertRaisesRegex(PropError, "ownership|toggle|default|does not change"),
            ):
                p.compile()
        p = drawers()
        for part in p.document["blocks"]["twin_drawers"]["components"]["motion"]["parts"].values():
            part["collision"] = {"open_from": 2}
        with self.assertRaisesRegex(PropError, "ownership"):
            p.compile()

    def test_export_and_extract(self):
        p = cover()
        pack = p.compile(strict=True)
        self.assertEqual(pack.report()["runtime"], {"blockEntity": 1, "ticker": 0, "blockEntityRenderer": 0})
        files, info = plan(pack)
        self.assertEqual(info["savedData"][KEY]["parts"]["main"]["collision"]["open_from"], 7)
        root = "src/main/java/dev/propstudio/mod_workshop/"
        self.assertIn(b"new Rig.Collision(P_OPEN, 7)", files[root + "Custom_brass_shutter.java"])
        self.assertNotIn(root + "PropTimeline.java", files)
        dev, _ = plan(pack, mode="embedded", timeline=True)
        self.assertIn(b"collision_commit", dev[root + "Motion.java"])
        self.assertIn(b"collisionOpen", dev[root + "PropTimeline.java"])
        variants = json.loads(files["src/main/resources/assets/workshop/blockstates/brass_shutter.json"])[
            "variants"
        ]
        self.assertEqual(len(variants), 8)
        self.assertEqual(variants["facing=north,open=false"], variants["facing=north,open=true"])
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "one.json"
            self.assertEqual(p.extract(out, block=KEY, strict=True)["verified"]["states"], 8)
            self.assertEqual(Project.read(out).document["format"], FORMAT)
            self.assertEqual(Project.read(out).probe(KEY, ray=RAY)["frames"], p.probe(KEY, ray=RAY)["frames"])
            dest = Path(tmp) / "out"
            p.export(dest)
            p.document["blocks"][KEY]["components"]["motion"]["collision"]["open_from"] = 8
            self.assertIn(KEY, p.export(dest, update=True, dry_run=True)["delta"]["changedSavedData"])

    def test_legacy_unchanged(self):
        p = workshop()
        self.assertEqual(p.validate(strict=True)["states"], 707)
        legacy = p.probe("keepsake_cabinet", ray=RAY)
        self.assertNotIn("predictedEvents", legacy)
        self.assertEqual(legacy["physical"]["collision"], [[0, 0, 0, 16, 16, 16]])
        self.assertFalse(
            p.probe("keepsake_cabinet", direction="close")["frames"][0]["regions"]["inside"][
                "availableByPose"
            ]
        )
        with self.assertRaisesRegex(PropError, "toggle"):
            p.probe("rocking_chair", direction="close")
