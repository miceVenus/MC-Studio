"""The real headless WebGL2 path is optional only when no browser is installed."""

import tempfile
import unittest
from pathlib import Path

from blockstudio import PickMap, Project, Scene, StudioError, compare_views, pick, render
from blockstudio.common import load, save
from blockstudio.inspect import inspect_scene
from blockstudio.render import browser_binary

try:
    BROWSER = browser_binary()
except StudioError:
    BROWSER = None


def wall(root):
    s = Scene("test:wall", [4, 4, 4])
    s.group("panel").block((1, 1, 0), "minecraft:stone", uid="wall").block(
        (1, 1, 1), "minecraft:glass", uid="glass"
    ).block((1, 1, 2), "minecraft:stone_slab[type=bottom]", uid="step")
    s.save(root / "wall.json")
    s = Scene("test:project", [8, 5, 5], origin=(-7, 50, 4))
    s.reference("wall.json", "first")
    s.reference("wall.json", "second", (4, 0, 0))
    s.marker("start", "entrance", (1, 1, 4), facing="north")
    return s.save(root / "scene.json")


@unittest.skipUnless(BROWSER, "Chrome, Edge or Chromium not installed")
class Pixels(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scratch = tempfile.TemporaryDirectory()
        cls.root = root = Path(cls.scratch.name)
        cls.path = wall(root)
        project = Project(cls.path)
        cls.img = root / "original/hero.png"
        render(
            project.scene,
            cls.img.parent,
            width=256,
            height=256,
            eye=(1.5, 1.5, 6),
            target=(1.5, 1.5, 0.5),
            ortho_height=2,
        )
        cls.camera = load(cls.img.with_suffix(".camera.json"))

    @classmethod
    def tearDownClass(cls):
        cls.scratch.cleanup()

    def test_visible_surfaces_and_projection(self):
        with PickMap(self.img) as index:
            slab = index.pick(128, 168)
            self.assertEqual(slab["state"], "minecraft:stone_slab[type=bottom]")
            self.assertEqual(slab["world"], (-6, 51, 6))
            self.assertEqual(slab["node"]["uid"], "first/panel/@step")
            self.assertEqual(slab["node"]["file"], "wall.json")
            self.assertEqual(slab["normal"], [0.0, 0.0, 1.0])
            self.assertEqual(len(slab["neighbors"]), 6)
            self.assertEqual(index.pick(128, 96)["id"], "minecraft:glass")
            self.assertFalse(index.pick(0, 0)["hit"])
            self.assertFalse(index.project((1, 1, 0))["visible"])
            projection = index.project(slab["pos"])
            self.assertEqual(index.project(slab["world"], world=True), projection)
            self.assertEqual(index.pick(*projection["pixel"])["pos"], slab["pos"])
            rect = index.region(10, 10, 245, 245)
            self.assertEqual(rect["blocks"], 2)
            self.assertEqual(rect["groups"][0][0], "first/panel")
            with self.assertRaises(StudioError):
                index.pick(-1, 0)
            with self.assertRaises(StudioError):
                index.pick(64, 64, cube=True, radius=5)

    def test_single_voxel_follows_reference_and_preserves_generator(self):
        from blockstudio import Document

        p = Project(Document.read(self.path))
        img = self.img
        change = {"block": "minecraft:gold_block"}
        rev = p.patch_pixel(img, 128, 168, change, target="voxel")
        self.assertEqual(rev["delta"]["changed"], 1)
        node = p.scene.inspect((1, 1, 2))
        self.assertEqual(node["state"], change["block"])
        self.assertEqual(node["group"], "first/panel")
        self.assertEqual(node["node"]["op"], "retouch")
        self.assertEqual(node["generated_by"]["uid"], "first/panel/@step")
        self.assertEqual(p.scene.grid[5, 1, 2].state.id, "minecraft:stone_slab")
        img2 = self.root / "retouch/hero.png"
        render(p.scene, img2.parent, camera=self.camera)
        again = p.patch_pixel(img2, 128, 168, {"block": "minecraft:iron_block"}, target="voxel")
        self.assertEqual(again["change"]["target"], node["node"]["uid"])
        p.patch({"target": "first", "set": {"at": [3, 0, 0], "rotate": 90}})
        self.assertEqual(p.scene.grid[1, 1, 1].state.id, "minecraft:iron_block")
        p.patch({"target": "first", "set": {"enabled": False}})
        self.assertTrue(any(w["code"] == "retouch_dormant" for w in p.scene.warnings))
        self.assertNotIn((1, 1, 1), p.scene.grid)
        p.patch({"target": "first", "set": {"enabled": True}})
        self.assertEqual(p.scene.grid[1, 1, 1].state.id, "minecraft:iron_block")

    def test_multi_view_transaction(self):
        from blockstudio import request
        from blockstudio.history import History

        with tempfile.TemporaryDirectory() as tmp:
            path = wall(Path(tmp))
            p = Project(path)
            other = Path(tmp) / "other/hero.png"
            render(p.scene, other.parent, camera=self.camera, clip=(0, 0, 0, 3, 3, 0))
            a = {
                "image": str(self.img),
                "x": 128,
                "y": 168,
                "target": "voxel",
                "change": {"block": "minecraft:gold_block"},
            }
            b = {
                "image": str(other),
                "x": 128,
                "y": 168,
                "target": "voxel",
                "change": {"block": "minecraft:iron_block"},
            }
            attempted = [a, b, {**a, "x": 130}]
            dry = request(
                {
                    "command": "patch-pixels",
                    "args": [str(path), "-"],
                    "stdin": attempted,
                    "options": {"dry_run": True},
                }
            )
            self.assertEqual(dry["requested"], 3)
            self.assertEqual(dry["applied"], 2)
            self.assertEqual(dry["picks"][2]["duplicate_of"], 0)
            self.assertEqual(dry["delta"]["changed"], 2)
            self.assertEqual(History(path).list()["total"], 0)
            with self.assertRaises(StudioError) as caught:
                p.patch_pixels([a, b, {**a, "change": {"omit": True}}])
            self.assertEqual(caught.exception.code, "pixel_conflict")
            with self.assertRaises(StudioError) as caught:
                p.patch_pixels([a, b, {**a, "x": 0}])
            self.assertEqual(caught.exception.at, "edits[2]")
            self.assertEqual(History(path).list()["total"], 0)
            edit = p.patch_pixels(attempted)
            self.assertEqual(edit["after"], dry["after"])
            self.assertEqual(p.scene.grid[1, 1, 2].state.id, "minecraft:gold_block")
            self.assertEqual(p.scene.grid[1, 1, 0].state.id, "minecraft:iron_block")
            self.assertEqual(History(path).step(-1)["revision"], dry["before"])

    def test_through_and_clip(self):
        project = Project(self.path)
        render(project.scene, self.root / "behind", camera=self.camera, through=True)
        self.assertEqual(pick(self.root / "behind/hero.png", 128, 96)["id"], "minecraft:stone")
        with self.assertRaisesRegex(StudioError, "camera"):
            compare_views(self.img, self.root / "behind/hero.png")
        render(project.scene, self.root / "clip", camera=self.camera, clip=(0, 0, 0, 3, 3, 0), gray=True)
        self.assertEqual(pick(self.root / "clip/hero.png", 128, 168)["id"], "minecraft:stone")

    def test_edit_replay_and_dependencies(self):
        from blockstudio import Document

        p = Project(Document.read(self.path))
        dry = p.patch_pixel(
            self.img, 128, 168, {"set": {"block": "minecraft:gold_block"}}, target="node", dry_run=True
        )
        self.assertEqual(dry["delta"]["changed"], 1)
        edit = p.patch_pixel(self.img, 128, 168, {"set": {"block": "minecraft:gold_block"}}, target="node")
        self.assertEqual(edit["change"]["target"], "first/panel/@step")
        self.assertEqual(p.node("first/panel/@step")["resolved"]["block"], "minecraft:gold_block")
        self.assertEqual(
            p.node("second/panel/@step")["resolved"]["block"], "minecraft:stone_slab[type=bottom]"
        )
        self.assertEqual(edit["delta"]["changed"], 1)
        self.assertEqual(dry["incremental"]["regenerated"], 1)
        self.assertEqual(edit["incremental"]["regenerated"], 0)
        self.assertEqual(dry["after"], edit["after"])
        self.assertEqual(p.scene.grid[5, 1, 2].state.id, "minecraft:stone_slab")
        with self.assertRaises(StudioError) as caught:
            p.patch_pixel(self.img, 128, 168, {"move": [1, 0, 0]})
        self.assertEqual(caught.exception.code, "stale_image")
        render(p.scene, self.root / "edited", camera=self.camera)
        diff = compare_views(self.img, self.root / "edited/hero.png", self.root / "compare")
        self.assertGreater(diff["visible_changes"], 0)
        self.assertTrue((self.root / "compare/compare.html").is_file())
        self.assertTrue(diff["bbox"])
        actual = Project(self.path)
        self.assertEqual(actual.scene.grid[1, 1, 2].state.id, "minecraft:stone_slab")
        render(actual.scene, self.root / "repeat", camera=self.camera)
        self.assertTrue(compare_views(self.img, self.root / "repeat/hero.png")["same_png"])
        with tempfile.TemporaryDirectory() as tmp:
            other = Path(tmp)
            path = wall(other)
            doc = load(other / "wall.json")
            doc["title"] = "v2"
            save(other / "wall.json", doc)
            with self.assertRaises(StudioError) as changed:
                Project(path).patch_pixel(self.img, 128, 168, {"move": [1, 0, 0]})
            self.assertEqual(changed.exception.details["changed_files"], ["wall.json"])

    def test_image_checksum(self):
        dest = self.root / "wrong.png"
        save(dest, self.img.read_bytes() + b"\0")
        save(dest.with_suffix(".bspick"), self.img.with_suffix(".bspick").read_bytes())
        with self.assertRaises(StudioError) as err:
            pick(dest, 1, 1)
        self.assertEqual(err.exception.code, "stale_image")


class InstanceEditing(unittest.TestCase):
    def test_voxel_overrides_on_imported_stamp(self):
        from blockstudio import export_template, import_template
        from blockstudio.retouch import correction

        s = Scene("test:box", (10, 4, 10)).box((1, 0, 2), (4, 1, 3), "minecraft:stone")
        p = Project(import_template(export_template(s.compile()), "test:new", split="component"))
        group = next(iter(p.scene.groups))
        hit = p.scene.inspect((2, 0, 3))
        p.patch(correction(p.scene, hit, {"block": "minecraft:glass"}))
        self.assertEqual(sum(c.state.id == "minecraft:stone" for c in p.scene.grid.values()), 15)
        self.assertEqual(p.scene.grid[2, 0, 3].state.id, "minecraft:glass")
        p.patch({"target": group, "move": [1, 1, 1]})
        self.assertEqual(p.scene.grid[3, 1, 4].state.id, "minecraft:glass")
        p.patch(correction(p.scene, p.scene.inspect((3, 1, 4)), {"omit": True}))
        self.assertNotIn((3, 1, 4), p.scene.grid)
        p.patch(correction(p.scene, p.scene.inspect((4, 1, 4)), {"block": "minecraft:air"}))
        self.assertTrue(p.scene.grid[4, 1, 4].state.air)

    def test_voxel_block_entity_protection_and_world(self):
        s = Scene("test:entity", (4, 4, 4), space="world", origin=(-5, 8, 5))
        nbt = {"id": "minecraft:chest", "Items": []}
        s.block((-4, 9, 6), "minecraft:chest", nbt=nbt)
        s.retouch((-4, 9, 6), {"block": "minecraft:chest[facing=west]"})
        self.assertEqual(s.compile().grid[1, 1, 1].nbt, nbt)
        s.retouch((-4, 9, 6), {"omit": True})
        with self.assertRaisesRegex(StudioError, "discard_nbt"):
            s.compile()
        s.nodes[-1]["value"]["discard_nbt"] = True
        self.assertFalse(s.compile().grid)

    def test_only_one_element_and_nested_instances(self):
        s = Scene("test:select", [36, 12, 36])
        s.prefab("p").group("rail").line(
            (1, 0, 0), ({"$expr": "index+3"}, 0, 0), "minecraft:stone", uid="edge"
        )
        s.instance("p", "array", (10, 1, 1), count=3, step=(0, 0, 3))
        p = Project(s.data)
        self.assertEqual(p.node("array[1]/rail/@edge")["resolved"]["to"][0], 4)
        p.patch({"target": "array[1]/rail/@edge", "set": {"block": "minecraft:gold_block"}})
        self.assertEqual(sum(c.state.id == "minecraft:gold_block" for c in p.scene.grid.values()), 4)
        p.patch({"target": "array[1]", "copy": "one", "move": [0, 3, 0]})
        self.assertIn("one/rail", p.scene.groups)
        self.assertEqual(sum(c.state.id == "minecraft:gold_block" for c in p.scene.grid.values()), 8)
        p.patch({"target": "one", "set": {"enabled": False}})
        self.assertEqual(len(p.scene.grid), 12)
        page = inspect_scene(p.scene, cells=True, limit=3, offset=1)
        self.assertEqual(page["next_offset"], 4)
        self.assertEqual(len(page["cells"]), 3)

    def test_hidden_restoration_and_stable_name(self):
        s = Scene("test:only", [4, 4, 4])
        s.group("one").block([0, 0, 0], "minecraft:stone", uid="a")
        p = Project(s.data)
        p.patch({"target": "one", "set": {"name": "二"}})
        self.assertEqual(p.scene.grid[0, 0, 0].node, "one/@a")
        p.patch({"target": "one", "set": {"enabled": False}})
        self.assertFalse(p.scene.grid)
        p.patch({"target": "one", "set": {"enabled": True}})
        self.assertEqual(len(p.scene.grid), 1)
