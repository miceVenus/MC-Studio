import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from blockstudio import Project, Scene, StudioError, compile_scene, export_template
from blockstudio.history import History
from blockstudio.inspect import inspect_scene


def garden():
    d = Scene("demo:outer", [60, 60, 60], params={"length": 18})
    d.prefab("petal").line([0, 0, 0], [{"$expr": "length-1"}, 0, 0], "minecraft:stone", uid="ridge")
    d.instance("petal", "a", [1, 1, 1]).instance("petal", "b", [1, 1, 2])
    d.group("base").block([1, 0, 1], "minecraft:obsidian")
    d.marker("boss", "boss", [1, 2, 1], to=[7, 9, 7], facing="east", path=[[1, 1, 1], [1, 1, 5]])
    return d


class Projects(unittest.TestCase):
    def test_incremental(self):
        p = Project(garden().data)
        for change, count in [
            ({"target": "$scene", "set": {"params.length": 24}}, 49),
            ({"target": "a/@ridge", "set": {"block": "minecraft:dirt"}}, 49),
            ({"target": "b", "copy": "c", "move": [0, 0, 1]}, 73),
            ({"target": "c", "set": {"enabled": False}}, 49),
            ({"target": "c", "set": {"enabled": True}}, 73),
        ]:
            res = p.patch(change)
            fresh = compile_scene(p.source)
            self.assertEqual(p.scene.grid, fresh.grid)
            self.assertEqual(export_template(p.scene), export_template(fresh))
            self.assertEqual(res["blocks"], count)
            self.assertGreaterEqual(res["incremental"]["reused"], 1)
        self.assertEqual(p.scene.grid[1, 1, 1].state.id, "minecraft:dirt")
        self.assertEqual(p.scene.grid[1, 1, 2].state.id, "minecraft:stone")

    def test_reference(self):
        with TemporaryDirectory() as scratch:
            root = Path(scratch)
            garden().save(root / "sub.json")
            r = Scene("demo:big", [256, 256, 256], origin=[-1400, 65, -200], space="world")
            r.reference("sub.json", "花园", [-1360, 70, -156], rotate=90)
            r.save(root / "main.json")
            p = Project(root / "main.json")
            hit = inspect_scene(p.scene, at=[-1361, 71, -155], world=True)
            self.assertEqual(hit["pos"], (39, 6, 45))
            self.assertEqual(hit["node"]["uid"], "花园/a/@ridge")
            self.assertEqual(hit["node"]["file"], "sub.json")
            mark = p.scene.markers["花园/boss"]
            self.assertEqual(mark["world"], (-1361, 72, -155))
            self.assertEqual(mark["facing"], "south")
            self.assertEqual(mark["world_path"][-1], (-1365, 71, -155))
            self.assertEqual(mark["world_to"], (-1367, 79, -149))
            self.assertEqual(p.scene.summary()["untouched"], 256**3 - 37)
            result = p.patch({"target": "花园", "set": {"params.length": 24}})
            self.assertEqual(result["delta"]["changed"], 12)
            self.assertEqual(result["incremental"]["reused"], 1)
            with self.assertRaises(StudioError):
                p.patch({"target": "花园", "set": {"file": "main.json"}})
            with self.assertRaises(StudioError):
                p.patch({"target": "花园", "set": {"file": "../sub.json"}})

    def test_transaction_history(self):
        with TemporaryDirectory() as scratch:
            path = garden().save(Path(scratch) / "scene.json")
            p = Project(path)
            before = path.read_bytes()
            change = {"target": "$scene", "set": {"params.length": 22}}
            preview = p.patch(change, dry_run=True)
            self.assertEqual(before, path.read_bytes())
            self.assertEqual(preview["delta"]["changed"], 8)
            with self.assertRaises(StudioError):
                p.patch([change, {"target": "b", "move": [99, 1, 2]}])
            self.assertEqual(before, path.read_bytes())
            p.patch(change, expect=preview["before"])
            with self.assertRaises(StudioError):
                p.patch(change, expect=preview["before"])
            h = History(path)
            self.assertEqual(h.step(-1)["revision"], preview["before"])
            self.assertEqual(h.step(1)["revision"], preview["after"])
            self.assertEqual(h.restore(preview["before"])["revision"], preview["before"])

    def test_no_code_in_expressions(self):
        for value in ("x.y", "len('a')", "[3][0]", "10**8", "__import__('os')"):
            s = garden()
            s.data["prefabs"]["petal"][0]["to"][0]["$expr"] = value
            with self.assertRaises(StudioError):
                s.compile()
