"""Portable sources carry geometry and transitive local assets, never host logic."""

import tempfile
import unittest
from pathlib import Path

from PIL import Image

from propstudio import MaterialFamily, Project
from propstudio.examples import chocolate, workshop
from propstudio.extract import _verify


class Extract(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.dest = self.root / "elsewhere" / "slice.json"

    def test_family_and_member(self):
        p = chocolate()
        whole = p.extract(self.dest, family="workshop:milk_chocolate", strict=True)
        self.assertEqual(whole["verified"]["states"], 575)
        self.assertEqual(Project.read(self.dest).revision, p.revision)
        out = self.root / "stairs.json"
        part = p.extract(out, block="milk_chocolate_stairs", strict=True)
        self.assertEqual(set(part["blocks"]), {"milk_chocolate_" + k for k in ["stairs", "block", "bricks"]})
        self.assertEqual({edge["kind"] for edge in part["dependencies"]}, {"base", "recipe"})
        self.assertEqual(part["verified"]["states"], 82)
        self.assertEqual(set(Project.read(out).document["textures"]), {"milk", "bricks"})

    def test_custom_ids_and_inherited_texture_slots(self):
        family = MaterialFamily("wood", "#985552", textures={"side": "column", "upper": "unused"})
        family.generate("block", "stairs", "door").override("block", id="planks").override(
            "stairs", id="steps"
        )
        p = Project("fixture").add(family).texture("column", "#888888").texture("unused", "#121212")
        p.extract(self.dest, block="steps", strict=True)
        doc = Project.read(self.dest).document
        self.assertEqual(set(doc["textures"]), {"column"})
        self.assertEqual(set(doc["families"]["wood"]["forms"]), {"block", "stairs"})
        p = Project("fixture", families={"a": {"forms": ["block", "door", "stairs"], "texture": "#bbbbbb"}})
        p.extract(self.root / "simple.json", block="a_stairs", strict=True)
        self.assertEqual(
            Project.read(self.root / "simple.json").document["families"]["a"]["forms"], ["block", "stairs"]
        )

    def test_relative_files_and_variant_slots(self):
        with tempfile.TemporaryDirectory() as src:
            for i in range(3):
                Image.new("RGBA", (16, 16), (128, 85, 10 + i, 255)).save(Path(src) / f"{i}.png")
            p = Project(
                "fixture", base=src, textures={"base": "0.png", "unused": "#999999", "shine": "1.png"}
            )
            p.block(
                "cube",
                template="custom",
                texture="fixture:block/base",
                properties={"lit": [False, True]},
                variants=[{"when": {"lit": True}, "textures": {"all": "shine"}, "light": 13}],
                alternates=[{"texture": "2.png"}, {"texture": "minecraft:block/stone", "weight": 2}],
            )
            p.block("other", texture="unused")
            out = p.extract(self.dest, block="fixture:cube", strict=True)
            self.assertEqual(out["externalTextures"], ["minecraft:block/stone"])
        self.assertEqual(len(out["verified"]["textureSHA256"]), 3)
        clone = Project.read(self.dest)
        self.assertNotIn("unused", clone.document["textures"])
        self.assertEqual(clone.compile(strict=True).report()["states"], 2)
        self.assertNotIn(".png", self.dest.read_text("utf-8"))

    def test_recipe_and_drop_graph(self):
        p = Project("fixture")
        p.block(
            "thing",
            texture="#881122",
            recipe={
                "pattern": ["ABC"],
                "key": {"A": "fixture:part", "B": "#fixture:trim", "C": "vendor:cloth"},
            },
        )
        p.block("part", texture="#123456", drop="fixture:thing")
        p.block("trim", texture="#223344", item_tags=["fixture:trim"])
        p.block("extra", texture="#888888")
        info = p.extract(self.dest, block="thing")
        self.assertEqual(info["blocks"], ["part", "thing", "trim"])
        self.assertEqual(
            {d["ref"] for d in info["dependencies"] if not d["included"]}, {"vendor:cloth", "#fixture:trim"}
        )
        self.assertTrue(any(d["kind"] == "drop" for d in info["dependencies"]))

    def test_pose_and_atomic_guards(self):
        p = workshop()
        for invalid in ({}, {"block": "absent"}, {"block": "walnut_drawer", "family": "milk_chocolate"}):
            with self.assertRaises(ValueError):
                p.extract(self.dest, **invalid)
        item = p.extract(self.dest, block="twin_drawers", dry_run=True)
        self.assertEqual(item["verified"]["poseSamples"], 6)
        self.assertFalse(self.dest.exists())
        p.extract(self.dest, block="twin_drawers")
        clone = Project.read(self.dest)
        self.assertEqual(clone.revision, item["revision"])
        self.assertEqual(
            clone.probe("twin_drawers", clip="slide_lower")["frames"],
            p.probe("twin_drawers", clip="slide_lower")["frames"],
        )
        with self.assertRaisesRegex(ValueError, "exists"):
            p.extract(self.dest, block="walnut_drawer")
        a = p.compile()
        b = clone.compile()
        b.blocks["twin_drawers"].rig["clips"]["slide_lower"]["length"] += 1
        with self.assertRaisesRegex(ValueError, "changed rig"):
            _verify(a, b, ["twin_drawers"])
