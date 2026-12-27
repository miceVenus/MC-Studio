import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

from entitystudio.bundle import export_bundle, resolve_entries
from entitystudio.compiler import compile_one
from entitystudio.motion_check import check_motion
from entitystudio.workspace import starter


def model(name):
    return {"id": name, "source": starter(name), "groups": {"hat": ["visor"]}}


class Shared(unittest.TestCase):
    def test_bundle_and_repeated_exports(self):
        with tempfile.TemporaryDirectory() as temp:
            dest = Path(temp) / "out"

            def write(items, strategy="full"):
                return export_bundle(
                    items, "fauna", "dev.lab", dest, strategy=strategy, update=True
                )

            items = [model(f"demo_{i}") for i in range(7)]
            result = write(items)
            self.assertEqual(len(result["entities"]), 7)
            (renderer,) = dest.rglob("StudioRenderer.java")
            before = renderer.stat().st_mtime_ns
            host = renderer.parent / "MyHost.java"
            host.write_text("// owned by someone else", encoding="utf8")
            items[0]["source"]["body"]["speed"] = 0.5
            write(items)
            write(items, "resources-only")
            write(None, "runtime-only")
            self.assertEqual(before, renderer.stat().st_mtime_ns)
            self.assertIn("someone else", host.read_text("utf8"))
            self.assertNotIn("demo_0", renderer.read_text("utf8"))
            self.assertEqual(len(list(dest.rglob("RigPose.java"))), 1)
            root = dest / "src/main/resources/fauna"
            self.assertEqual(len(list((root / "catalog").glob("*.json"))), 7)
            cat = json.loads((root / "catalog/demo_0.json").read_bytes())
            self.assertEqual(cat["body"]["speed"], 0.5)
            self.assertEqual(cat["visual"]["groups"]["hat"], ["visor"])
            write(items[:1], "resources-only")
            self.assertEqual(len(list((root / "catalog").glob("*.json"))), 1)
            self.assertFalse(
                (
                    dest / "src/main/resources/assets/fauna/textures/entity/demo_1.png"
                ).exists()
            )
            renderer.write_text("manual edit", encoding="utf8")
            with self.assertRaisesRegex(ValueError, "Edited"):
                write(items)
            self.assertEqual(renderer.read_text("utf8"), "manual edit")
            self.assertEqual(len(list((root / "catalog").glob("*.json"))), 1)

    def test_standalone_resource_tree(self):
        with tempfile.TemporaryDirectory() as temp:
            dest = Path(temp) / "out"
            export_bundle(
                [model("bird")], "fauna", "dev.test", dest, strategy="resources-only"
            )
            self.assertFalse(list(dest.rglob("*.java")))
            export_bundle(
                None, "fauna", "dev.test", dest, strategy="runtime-only", update=True
            )
            self.assertEqual(len(list(dest.rglob("CoatMixin.java"))), 1)

    def test_rule_validation(self):
        base = {
            "target": "minecraft:chicken",
            "model": "bird",
            "conditions": {"baby": False, "dimension": "minecraft:overworld"},
        }
        doc = {"entities": [model("bird")], "replacements": [base]}
        self.assertEqual(resolve_entries(doc)[1], [base])
        with self.assertRaises(ValueError):
            resolve_entries([model("bird"), model("bird")])
        for bad in [
            {"target": "minecraft:player"},
            {"model": "typo"},
            {"conditions": {"tamed": "false"}},
            {"conditions": {"flag": True}},
        ]:
            with self.assertRaises(ValueError):
                resolve_entries({**doc, "replacements": [{**base, **bad}]})

    def test_lod_and_emission_keep_logic(self):
        data = starter("optimized")
        before = deepcopy(data)
        info, rig, _ = compile_one(
            data, performance={"tiers": [[0, None, 0], [24, 2, 10]], "keep": ["visor"]}
        )
        self.assertEqual(data, before)
        self.assertEqual(rig["clips"], before["clips"])
        self.assertEqual(
            [b["name"] for b in rig["bones"]], [b["name"] for b in before["bones"]]
        )
        near, far = info["performance"]["tiers"]
        self.assertGreater(near["glowBoxes"], 0)
        self.assertLess(near["glowBoxes"], near["boxes"])
        self.assertLess(far["boxes"], near["boxes"])
        self.assertTrue(
            all(
                p["faces"][1] for p in rig["visual"]["pieces"] if p["source"] == "visor"
            )
        )
        with self.assertRaises(ValueError):
            compile_one(data, performance={"tiers": [[0, 2, 5]]})

    def test_static_merge_and_internal_faces(self):
        data = starter("optimized")
        data["bones"].append(
            {
                "name": "plate",
                "parent": "core",
                "pivot": [0, 10, 0],
                "rotate": [0, 0, 0],
                "boxes": [
                    {"material": "body", "center": [i, 0, 0], "size": [2, 2, 2]}
                    for i in [0, 2]
                ],
            }
        )
        info, rig, _ = compile_one(
            data, performance={"tiers": [[0, None, 0], [1, 1, 5]]}
        )
        self.assertEqual(info["performance"]["mergedLeaves"]["plate"], "core")
        plate = [p for p in rig["visual"]["pieces"] if p["source"] == "plate"]
        self.assertEqual(plate[0]["center"], [0, 10, 0])
        self.assertEqual([p["faces"][0].bit_count() for p in plate], [5, 5])
        data["clips"]["idle"]["tracks"]["plate"] = data["clips"]["idle"]["tracks"][
            "core"
        ]
        info, _, _ = compile_one(data, performance=True)
        self.assertNotIn("plate", info["performance"]["mergedLeaves"])


class Contact(unittest.TestCase):
    def setUp(self):
        self.data = {
            "bones": [
                {
                    "name": "toe",
                    "parent": None,
                    "pivot": [0, 4, 0],
                    "rotate": [0, 0, 0],
                    "boxes": [{"center": [0, 0, 0], "size": [2, 6, 8]}],
                }
            ],
            "clips": {
                "brace": {
                    "length": 1,
                    "curve": "linear",
                    "tracks": {"toe": [[0, 0, 0, 0, 0, 0, 0], [1, 0, 0, 0, 90, 0, 0]]},
                }
            },
        }

    def test_fractional_repro(self):
        old = deepcopy(self.data)
        self.assertFalse(check_motion(self.data, {"step": 1})["findings"])
        result = check_motion(self.data)
        self.assertEqual(result["samples"], 5)
        (hit,) = result["findings"]
        self.assertEqual(hit["tick"], 0.5)
        self.assertAlmostEqual(hit["amount"], 0.9497, places=4)
        self.assertEqual(hit["keyframes"]["toe"], [0, 1])
        self.assertEqual(hit["box"], 0)
        self.assertEqual(self.data, old)
        self.assertFalse(
            check_motion(
                self.data,
                {
                    "exclude": [
                        {"bone": "toe", "clip": "brace", "start": 0.25, "end": 0.75}
                    ]
                },
            )["findings"]
        )
        self.assertFalse(check_motion(self.data, {"floor": -1})["findings"])
        with self.assertRaises(ValueError):
            check_motion(self.data, {"step": 0})

    def test_bone_selection_and_diagnostics(self):
        other = deepcopy(self.data["bones"][0])
        other["name"] = "other"
        self.data["bones"].append(other)
        self.data["clips"]["rest"] = {"length": 1, "tracks": {}}
        cfg = {
            "clips": ["brace"],
            "subtrees": ["other"],
            "intersections": [["toe", "other"]],
            "plants": [
                {
                    "bone": "toe",
                    "point": [0, 0, 4],
                    "start": 0,
                    "end": 1,
                    "clip": "brace",
                }
            ],
        }
        hits = check_motion(self.data, cfg)["findings"]
        self.assertEqual({r["kind"] for r in hits}, {"intersection", "slide"})
        hits = check_motion(
            self.data, {"joins": [{"from": "brace", "to": "rest"}], "maxSpeed": 1}
        )["findings"]
        self.assertEqual({r["kind"] for r in hits}, {"floor", "speed", "join"})
