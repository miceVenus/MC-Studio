"""Component composition, rig geometry and runtime elision, without starting Minecraft."""

import json
import unittest
from itertools import product
from pathlib import PurePosixPath

from propstudio.examples import drawers, furniture, parlour, workshop
from propstudio.export import plan
from propstudio.motion import point


def export_java(project, mode="embedded", **options):
    files, _ = plan(project.compile(), mode=mode, **options)
    return {PurePosixPath(k).stem: data.decode() for k, data in files.items() if k.endswith(".java")}


class Components(unittest.TestCase):
    def test_costs(self):
        pack = workshop().compile(strict=True)
        report = pack.report()
        self.assertEqual((report["blocks"], report["states"]), (23, 707))
        self.assertEqual(report["runtime"], {"blockEntity": 5, "ticker": 0, "blockEntityRenderer": 0})
        parts = pack.blocks
        self.assertEqual(
            {k for k, b in parts.items() if b.rig},
            {"walnut_drawer", "twin_drawers", "keepsake_cabinet", "rocking_chair"},
        )
        self.assertFalse(parts["velvet_chair"].has_entity)
        self.assertTrue(parts["tea_cabinet"].has_entity)
        self.assertEqual(parts["rocking_chair"].rig["parts"]["main"]["mode"], "pulse")
        self.assertEqual(parts["raspberry_slices"].states, 5)
        self.assertEqual(parts["raspberry_slices"].physical({"bites": "4"})["light"], 0)
        self.assertEqual(parts["tea_cabinet"].components["inventory"], {"mode": "menu", "rows": 3})

    def test_runtime_stripping(self):
        static = export_java(furniture())
        self.assertNotIn("FixtureData", static)
        self.assertNotIn("StudioFixture", static)
        plain = export_java(parlour())
        self.assertTrue({"FixtureData", "StudioSeat", "PropActions", "SeatClient"} <= plain.keys())
        self.assertNotIn("Motion", plain)
        menu = parlour()
        menu.document["blocks"] = {"tea_cabinet": menu.document["blocks"]["tea_cabinet"]}
        self.assertNotIn("StudioSeat", export_java(menu))
        l2 = export_java(drawers())
        self.assertTrue(
            {"Motion", "MotionClient", "MotionPages", "MotionTimers", "MotionClick", "MotionRay"} <= l2.keys()
        )
        self.assertNotIn("SeatClient", l2)
        self.assertNotIn("StudioMod", l2)
        for source in [*plain.values(), *l2.values()]:
            self.assertNotIn("getTicker(", source)
            self.assertNotIn("BlockEntityRenderer", source)
            self.assertNotRegex(source, r"@[A-Z_]+@")

    def test_lab_is_separate(self):
        pack = workshop()
        java = export_java(pack, "standalone")
        self.assertIn("StudioMod", java)
        self.assertNotIn("PropLab", java)
        self.assertNotIn("gamebridge", "".join(java.values()).lower())
        lab = export_java(pack, "standalone", lab=True)
        self.assertTrue({"PropLab", "LabView"} <= lab.keys())
        with self.assertRaisesRegex(ValueError, "standalone"):
            export_java(pack, lab=True)

    def test_component_validation(self):
        cases = [
            ("carriage_lamp", {"switch": {"signal": True, "driven": True}}, "both drive"),
            ("carriage_lamp", {"cycle": {"property": "facing"}}, "ownership"),
            ("carriage_lamp", {"switch": {"initial": False}}, "initial"),
            ("tea_cabinet", {"inventory": {"rows": 7}}, "rows"),
            ("tea_cabinet", {"inventory": {"requires": "door"}}, "missing motion"),
            ("tea_cabinet", {"inventory": {"mode": "slots"}}, "slots"),
            ("tea_cabinet", {"inventory": {}, "switch": {}}, "regions"),
            ("tea_cabinet", {"projectile": {"action": "motion"}}, "projectile"),
            ("velvet_chair", {"seat": {"socket": "missing"}}, "socket"),
            ("velvet_chair", {"seat": {"exit_motion": "bounce"}}, "missing motion"),
            ("raspberry_slices", {"consume": {"servings": True}}, "servings"),
        ]
        for key, components, issue in cases:
            with self.subTest(key=key, components=components), self.assertRaisesRegex(ValueError, issue):
                p = parlour()
                p.document["blocks"][key]["components"] = components
                p.compile()


class Rig(unittest.TestCase):
    def test_rendering_ownership(self):
        p = drawers().compile()
        files, _ = plan(p, mode="resources")

        def load(key):
            return json.loads(files["assets/workshop/models/" + key + ".json"])

        def elements(key):
            return load(key)["elements"]

        body = elements("block/walnut_drawer")
        movable = elements("block/walnut_drawer/part_tray_main")
        self.assertEqual(len(body), 5)
        self.assertEqual(len(movable), 7)
        self.assertEqual(body + movable, elements("block/static_drawer"))
        self.assertEqual(body + movable, elements("item/walnut_drawer"))
        self.assertNotIn(
            "block/walnut_drawer/part_tray_main",
            files["assets/workshop/blockstates/walnut_drawer.json"].decode(),
        )
        block = p.blocks["walnut_drawer"]
        grip = block.cfg["sockets"]["grip_main"]
        for tick, z in [(0, 16), (3, 18.53125), (4, 20), (8, 24)]:
            self.assertEqual(list(point(block.rig, grip["bone"], grip["pos"], "slide_main", tick)), [8, 8, z])
        self.assertEqual(block.rig["parts"]["main"]["sweep"], [1.55, 1.6, 1.25, 14.45, 14.4, 24.0])

    def test_parent_pivots_and_swept_arcs(self):
        sample = drawers()
        case = sample.document["blocks"]["keepsake_cabinet"]
        case["bones"]["handle"] = {"parent": "door", "pivot": [12, 8, 15]}
        case["model"][-1]["bone"] = "handle"
        case["sockets"]["pull"]["bone"] = "handle"
        # Deliberately put the child first in source order.
        case["bones"] = dict(reversed(list(case["bones"].items())))
        block = sample.compile().blocks["keepsake_cabinet"]
        pos = point(block.rig, "handle", [12, 8, 16], "swing", 10)
        self.assertAlmostEqual(pos[0], 0.35)
        self.assertAlmostEqual(pos[2], 25.15)
        case["clips"]["swing"]["tracks"]["handle"] = [
            [0] * 7,
            [4, 0, 0.25, 0.5, 10, 45, 4],
            [10, 0, 0, 0, 0, 80, 0],
        ]
        block = sample.compile().blocks["keepsake_cabinet"]
        ext = block.rig["parts"]["main"]["sweep"]
        for cube in case["model"]:
            if "bone" not in cube:
                continue
            box = cube["box"]
            for coord in product(*zip(box, box[3:])):
                for tick in range(81):
                    pt = point(block.rig, cube["bone"], coord, "swing", tick / 8)
                    for i, c in enumerate(pt):
                        self.assertLessEqual(ext[i] - 1e-6, c)
                        self.assertLessEqual(c, ext[i + 3] + 1e-6)

    def test_validation(self):
        cases = [
            ("layer", "translucent", "cutout"),
            ("bones.tray_main.parent", "tray_main", "cyclic"),
            ("sockets.prize_main.bone", "missing", "unknown bone"),
            ("components.motion.parts.main.slot", 9, "slot"),
            ("components.motion.parts.main.trigger", "exit", "toggle"),
            ("regions.handle_main.part", "lower", "part"),
            ("clips.slide_main.tracks.tray_main", [[0] * 7, [0] * 7], "increase"),
            ("clips.slide_main.tracks.tray_main", [[0] * 7, [8, 0, 0, 32, 0, 0, 0]], "adjacent"),
            ("clips.slide_main.tracks.tray_main", [[0] * 7, [8, 0, 0, 0, 0, 0, 0]], "unused"),
            ("clips.slide_main.tracks.tray_main", [[0] * 7, [7, 0, 0, 8, 0, 0, 0]], "bind"),
        ]
        for path, replacement, msg in cases:
            with self.subTest(path=path, value=replacement), self.assertRaisesRegex(ValueError, msg):
                p = drawers()
                node = p.document["blocks"]["walnut_drawer"]
                *parents, field = path.split(".")
                for name in parents:
                    node = node[name]
                node[field] = replacement
                p.compile()
        p = drawers()
        parts = p.document["blocks"]["twin_drawers"]["components"]["motion"]["parts"]
        parts["lower"]["slot"] = 0
        with self.assertRaisesRegex(ValueError, "two owners"):
            p.compile()
