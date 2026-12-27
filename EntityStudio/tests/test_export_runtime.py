import json
import tempfile
import unittest
from pathlib import Path

from entitystudio.motion import bake, compile_graph, layers_at
from entitystudio.runtime_export import export_runtime
from entitystudio.workspace import source


class Exports(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rig = source("crystal_crab")
        cls.motion = json.loads(
            (Path(__file__).parents[1] / "examples/crab_motion.json").read_text("utf8")
        )

    def test_additive_mask_clock(self):
        graph = compile_graph(self.rig, self.motion)

        def at(state):
            return layers_at(self.rig, graph["states"][state], 8, 30, 24, 0)

        self.assertEqual(at("moving")["leg_right_1"], at("strike")["leg_right_1"])
        self.assertNotEqual(at("moving")["claw_right"], at("strike")["claw_right"])
        self.assertAlmostEqual(at("rage")["mask"][4], 16.8)

    def test_mid_fade_continuity(self):
        clip, _, labels = bake(self.rig, self.motion)
        prev = self.motion["preview"]
        short = {**self.motion, "preview": {**prev, "events": prev["events"][:4]}}
        other, _, _ = bake(self.rig, short)
        self.assertEqual(labels[46]["state"], "rage")
        for bone, frames in clip["tracks"].items():
            self.assertEqual(frames[46], other["tracks"][bone][46])
        self.assertAlmostEqual(clip["tracks"]["spire_0"][54][8], 1.65)

    def test_bad_graph(self):
        doc = {
            **self.motion,
            "states": {
                **self.motion["states"],
                "rest": [{"clip": "idle", "mask": ["missing"]}],
            },
        }
        with self.assertRaises(ValueError):
            compile_graph(self.rig, doc)

    def test_three_modes(self):
        with tempfile.TemporaryDirectory() as folder:
            for mode in ("standalone", "embedded", "replace"):
                root = Path(folder) / mode
                target = "minecraft:cow" if mode == "replace" else None
                export_runtime(
                    self.rig,
                    "reef",
                    "dev.test",
                    mode,
                    root,
                    target=target,
                    motion=self.motion,
                )
                main = root / "src/main"
                resources = main / "resources"
                self.assertIn(
                    "MIT License",
                    (resources / "META-INF/LICENSE-EntityStudio.txt").read_text("utf8"),
                )
                self.assertEqual(
                    (resources / "META-INF/neoforge.mods.toml").is_file(),
                    mode == "standalone",
                )
                if mode == "standalone":
                    self.assertIn(
                        'license="MIT (EntityStudio runtime only)"',
                        (resources / "META-INF/neoforge.mods.toml").read_text("utf8"),
                    )
                self.assertEqual(
                    bool(list(main.rglob("StudioMob.java"))), mode == "standalone"
                )
                self.assertEqual(bool(list(main.rglob("*_glow.png"))), True)
                self.assertTrue((resources / "reef/motion/crystal_crab.json").exists())
                self.assertEqual(
                    json.loads(
                        (resources / "reef/catalog/crystal_crab.json").read_text("utf8")
                    )["id"],
                    "reef:crystal_crab",
                )
                java = "".join(p.read_text("utf8") for p in main.rglob("*.java"))
                self.assertNotIn("dev.entitystudio", java)
                self.assertNotIn("gamebridge", java)
                self.assertEqual("minecraft:cow" in java, mode == "replace")
                with self.assertRaises(ValueError):
                    export_runtime(
                        self.rig, "reef", "dev.test", mode, root, target=target
                    )

    def test_bad_destinations(self):
        for ns, p in [("../foo", "foo"), ("foo", "class.a"), ("minecraft", "dev.lab")]:
            with self.assertRaises(ValueError):
                export_runtime(self.rig, ns, p)
