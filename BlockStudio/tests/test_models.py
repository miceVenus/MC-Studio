import base64
import json
import struct
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from blockstudio import StudioError, compile_scene, voxelize
from blockstudio.analysis import _png
from blockstudio.common import save
from blockstudio.model import triangles

CUBE = """v 0 0 0
v 1 0 0
v 1 1 0
v 0 1 0
v 0 0 1
v 1 0 1
v 1 1 1
v 0 1 1
f 1 2 3 4
f 5 6 7 8
f 1 2 6 5
f 3 4 8 7
f 1 4 8 5
f 2 3 7 6"""
RAMP = """v 0 0 0
v 1 0 0
v 1 .5 0
v 0 0 .5
v 1 0 .5
v 1 .5 .5
f 1 2 3
f 4 5 6
f 1 2 5 4
f 2 3 6 5
f 1 3 6 4"""


class Models(unittest.TestCase):
    def test_dimensions_shell_and_solid(self):
        with TemporaryDirectory() as tmp:
            file = save(Path(tmp) / "cube.obj", CUBE)
            for solid in (False, True):
                doc, report = voxelize(file, "test:cube", resolution=8, solid=solid)
                self.assertEqual(report["triangles"], 12)
                c = compile_scene(doc)
                self.assertEqual(len(c.grid), 512 if solid else 296)
                self.assertEqual(c.size, (8, 8, 8))
                self.assertEqual((2, 2, 2) in c.grid, solid)
                self.assertEqual(doc, voxelize(file, "test:cube", voxel_size=0.125, solid=solid)[0])
            with self.assertRaises(StudioError):
                voxelize(file, "test:cube", resolution=10, voxel_size=0.125)

    def test_partial_facing(self):
        with TemporaryDirectory() as tmp:
            file = save(Path(tmp) / "ramp.obj", RAMP)
            allowed = ["minecraft:stone", "minecraft:stone_slab", "minecraft:stone_stairs"]
            doc, r = voxelize(file, "test:ramp", palette=allowed, resolution=8, solid=True, partial=True)
            self.assertEqual(
                r["counts"],
                {
                    "minecraft:stone": 48,
                    "minecraft:stone_slab[type=bottom]": 16,
                    "minecraft:stone_stairs[facing=east,half=bottom,shape=straight]": 16,
                },
            )
            self.assertEqual(compile_scene(doc).size, (8, 4, 4))

    def test_wavefront_materials_uv_and_concave(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            save(root / "cool.png", _png(1, 1, [bytes([42, 74, 225])]))
            save(root / "object.mtl", "newmtl blue\nKd 1 1 1\nmap_Kd cool.png")
            obj = save(
                root / "color.obj",
                """mtllib object.mtl
v 0 0 0
v 3 0 0
v 3 3 0
v 1 1 0
v 0 3 0
vt 0 0
usemtl blue
f -5/1 -4/1 -3/1 -2/1 -1/1
""",
            )
            self.assertEqual(len(triangles(obj)), 3)
            options = [
                {"state": "test:ember", "color": "#af4700"},
                {"state": "test:blue", "color": "#2347cd"},
            ]
            doc, stats = voxelize(obj, "test:color", resolution=12, palette=options)
            self.assertEqual(list(stats["counts"]), ["test:blue"])
            self.assertNotIn((4, 11, 0), compile_scene(doc).grid)
            override = [*options, {"state": "test:wood", "material": "blue"}]
            self.assertEqual(list(voxelize(obj, "test:color", palette=override)[1]["counts"]), ["test:wood"])
            save(obj, "mtllib ../external.mtl")
            with self.assertRaises(StudioError):
                triangles(obj)

    def test_gltf_and_glb_interleaved(self):
        data = b"".join(
            struct.pack("<3f4B", *point, 255, 0, 0, 255)
            for point in ((0, 0, 0), (1, 0, 0), (0, 1, 0), (1, 1, 0))
        )
        doc = {
            "asset": {"version": "2.0"},
            "buffers": [{"byteLength": len(data)}],
            "bufferViews": [{"buffer": 0, "byteOffset": 0, "byteStride": 16, "byteLength": len(data)}],
            "accessors": [
                {"bufferView": 0, "componentType": 5126, "count": 4, "type": "VEC3"},
                {
                    "bufferView": 0,
                    "byteOffset": 12,
                    "componentType": 5121,
                    "normalized": True,
                    "count": 4,
                    "type": "VEC4",
                },
            ],
            "meshes": [{"primitives": [{"attributes": {"POSITION": 0, "COLOR_0": 1}, "mode": 5}]}],
            "nodes": [{"translation": [2, 3, 1], "children": [1]}, {"scale": [3, 2, 1], "mesh": 0}],
            "scenes": [{"nodes": [0]}],
            "scene": 0,
        }
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            text = json.dumps(doc).encode("utf8")
            text += b" " * (-len(text) % 4)
            chunks = (
                struct.pack("<I4s", len(text), b"JSON")
                + text
                + struct.pack("<I4s", len(data), b"BIN\0")
                + data
            )
            glb = save(root / "mesh.glb", struct.pack("<4sII", b"glTF", 2, 12 + len(chunks)) + chunks)
            doc["buffers"][0]["uri"] = (
                "data:application/octet-stream;base64," + base64.b64encode(data).decode()
            )
            gltf = save(root / "mesh.gltf", doc)
            save(root / "vertices.bin", data)
            doc["buffers"][0]["uri"] = "vertices.bin"
            external = save(root / "scene.gltf", doc)
            for file in (glb, gltf, external):
                faces = triangles(file)
                self.assertEqual(len(faces), 2)
                self.assertEqual(faces[0].vertices[0], (2.0, 3.0, 1.0))
                self.assertEqual(faces[0].vertices[1], (5.0, 3.0, 1.0))
                self.assertEqual(faces[0].sample((0.1, 0.3, 0.6)), (255, 0, 0))
                scene, _ = voxelize(file, "test:square", resolution=12)
                self.assertEqual(scene["size"], [12, 8, 1])
                self.assertEqual(len(compile_scene(scene).grid), 96)
            doc["buffers"][0]["uri"] = "https://example.invalid/mesh"
            with self.assertRaisesRegex(StudioError, "relative asset"):
                triangles(save(external, doc))

    def test_invalid_files(self):
        with TemporaryDirectory() as tmp:
            for file, raw in (("invalid.glb", b"glTF"), ("bad.obj", "v 0 0 0\nf 1 2 3"), ("bad.gltf", {})):
                with self.assertRaises(StudioError):
                    triangles(save(Path(tmp) / file, raw))
