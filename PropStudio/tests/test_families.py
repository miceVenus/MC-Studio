import json
import tempfile
import unittest
from itertools import product
from pathlib import Path

from PIL import Image

from blockstudio import Scene, compile_scene, export_template, import_template
from blockstudio.state import Pose, State
from propstudio import MaterialFamily, Project
from propstudio.catalog import compare, volume
from propstudio.examples import chocolate
from propstudio.export import plan
from propstudio.templates import combinations


def transform(box, pose):
    x, y, z, u, v, w = box
    a = pose.vector((x - 8, y, z - 8))
    b = pose.vector((u - 8, v, w - 8))
    return [f(a[k], b[k]) + (8 if k != 1 else 0) for f in (min, max) for k in range(3)]


class FamilyTest(unittest.TestCase):
    def test_state_round_trip(self):
        pack = chocolate().compile(strict=True)
        cat = pack.catalog()
        self.assertEqual((len(pack.blocks), pack.report()["states"]), (9, 575))
        states = []
        checks = 0
        for rid, entry in cat.blocks.items():
            for props in combinations(entry["properties"]):
                state = State.make(rid, props)
                states.append(state)
                before = cat.physical(state)
                for turns, flip in product(range(4), (False, True)):
                    pose = Pose(turns=turns, flip=flip)
                    target = pose.state(state)
                    self.assertTrue(cat.check(target))
                    self.assertEqual(pose.inverse().state(target), state)
                    after = cat.physical(target)
                    for field in ("boxes", "collision"):
                        self.assertEqual(
                            volume([transform(b, pose) for b in before[field]]),
                            volume(after[field]),
                            (rid, props),
                        )
                        checks += 1
        self.assertEqual(checks, 9200)
        scene = Scene("workshop:all_forms", (25, 1, 23))
        scene.stamp(
            [str(s) for s in states], [[i % 25, 0, i // 25, i] for i in range(len(states))], uid="sample"
        )
        raw = export_template(scene.compile(catalog=cat, strict=True))
        restored = compile_scene(import_template(raw, "workshop:restored"), catalog=cat, strict=True)
        self.assertEqual(len(restored.grid), len(states))
        for i, state in enumerate(states):
            self.assertEqual(restored.grid[i % 25, 0, i // 25].state, state)

    def test_shape_difference(self):
        a = chocolate(extended=True).catalog()
        b = chocolate(extended=True).catalog()
        self.assertEqual(compare(a, b)["states"], 634)
        block = b.blocks["workshop:milk_chocolate_block"]
        block["collision"] = [[0, 0, 0, 16, 0.5, 16], [0, 0.5, 0, 16, 16, 16]]
        self.assertTrue(compare(a, b)["ok"])
        block["collision"][1][1] = 0.625
        self.assertEqual(compare(a, b)["mismatches"], 1)
        del b.blocks["workshop:mint"]
        self.assertEqual(compare(a, b)["mismatches"], 2)

    def test_templates_and_drops(self):
        pack = chocolate(extended=True).compile(strict=True)
        files, manifest = plan(pack)
        resources = "src/main/resources/"
        models = resources + "assets/workshop/models/"
        states = resources + "assets/workshop/blockstates/"
        for key, block in pack.blocks.items():
            item = json.loads(files[models + f"item/{key}.json"])
            self.assertTrue(
                item["parent"].startswith("minecraft:")
                or models + item["parent"].split(":")[1] + ".json" in files
            )
            variants = json.loads(files[states + key + ".json"])
            for state in combinations(block.domains):
                if "variants" in variants:
                    choices = [
                        (dict(pair.split("=") for pair in cond.split(",")) if cond else {}, v)
                        for cond, v in variants["variants"].items()
                    ]
                    match = [v for cond, v in choices if cond.items() <= state.items()]
                    self.assertEqual(len(match), 1, state)
                else:
                    match = [
                        part["apply"]
                        for part in variants["multipart"]
                        if part.get("when", {}).items() <= state.items()
                    ]
                for ref in match:
                    self.assertIn(models + ref["model"].split(":")[1] + ".json", files)
        self.assertFalse(any("Ticker" in p or "Renderer" in p or "Entity" in p for p in files))
        loot = resources + "data/workshop/loot_table/blocks/milk_chocolate_"
        self.assertIn(b'"lower"', files[loot + "door.json"])
        self.assertIn(b'"count": 2', files[loot + "slab.json"])
        self.assertIn(
            b"workshop:milk_chocolate_bricks",
            files[resources + "data/workshop/recipe/milk_chocolate_stairs.json"],
        )
        self.assertEqual(files, plan(pack)[0])
        self.assertEqual(len(files), len(manifest["files"]) + 1)
        embedded, _ = plan(pack, mode="embedded")
        self.assertNotIn("build.gradle", embedded)
        self.assertFalse(any("mods.toml" in p or "StudioMod.java" in p for p in embedded))
        self.assertIn(resources + "META-INF/LICENSE-PropStudio.txt", embedded)

    def test_override_and_derive(self):
        mat = MaterialFamily("demo:milk", "#975538", sound="minecraft:wood").generate(
            "block", "bricks", "stairs"
        )
        mat.override("stairs", base="bricks").override("bricks", texture="#553011")
        clone = mat.derive("white", texture="#ffefdb").override("bricks", texture="#eeeeee")
        pack = Project("demo").add(mat.generate("stairs"), clone).compile()
        self.assertEqual(pack.blocks["milk_stairs"].color, "#553011")
        self.assertEqual(pack.blocks["white_stairs"].color, "#eeeeee")
        self.assertEqual(pack.blocks["milk_stairs"].cfg["sound"], "wood")
        self.assertFalse(pack.blocks["milk_stairs"].cfg["flammable"])

    def test_reject_ambiguous_data(self):
        for changes in (
            {"id": "Milk"},
            {"id": "workshop"},
            {"base": "stairs"},
            {"base": "broken"},
            {"teleport": True},
            {"resistance": float("inf")},
            {"hardness": True},
            {"sound": 'wood"); System.exit(1);/*'},
            {"names": {"zz": "Missing"}},
            {"tags": ["minecraft:abc/../../oops"]},
        ):
            pack = chocolate()
            if changes == {"id": "workshop"}:
                pack.block("workshop", texture="#eeeeee")
            pack.document["families"]["milk_chocolate"]["forms"]["stairs"].update(changes)
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                pack.compile()
        loop = MaterialFamily("kit", "#884422").generate("block", "bricks").override("block", base="bricks")
        with self.assertRaisesRegex(ValueError, "Loop"):
            Project("demo").add(loop).compile()
        inherited = Project("demo").add(MaterialFamily("kit", "#aabbcc").generate())
        self.assertEqual(len(inherited.validate()["warnings"]), 2)
        with self.assertRaisesRegex(ValueError, "Strict"):
            inherited.compile(strict=True)

    def test_relative_png(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            file = root / "糖.png"
            Image.new("RGBA", (32, 32), "#874b53").save(file)
            source = root / "blocks.json"
            item = Project("demo").block("sugar", texture="糖.png")
            item.save(source)
            pack = Project.read(source).compile()
            self.assertEqual(pack.blocks["sugar"].color, "#874b53")
            Image.new("RGB", (16, 15), "#998855").save(file)
            with self.assertRaisesRegex(ValueError, "square"):
                Project.read(source).compile()
            for ref in (
                "../sugar.png",
                "dir/../sugar.png",
                "dir/CON.png",
                "/images/a.png",
                "C:/images/b.png",
            ):
                with self.subTest(ref=ref), self.assertRaises(ValueError):
                    Project("demo", base=root).block("sugar", texture=ref).compile()
