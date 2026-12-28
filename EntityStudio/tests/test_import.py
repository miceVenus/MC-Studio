"""Data-only compatibility fixtures. No third-party mod resources are needed."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "examples"))

from resource_roundtrip import (
    ANIM,
    MODEL,
    SKIN,
    fixture,
    java_fixture,
    write_bundle,
)

from entitystudio import assets, gecko, imports, java_model
from entitystudio.atlas import faces
from entitystudio.compiler import compile_one, png
from entitystudio.geometry import sample
from entitystudio.schema import encode, read
from entitystudio.skins import paste_faces

BASE = Path(__file__).resolve().parents[1]


class Compatibility(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)

    def test_gecko_loop_modes(self):
        for mode, expected in ((True, True), (1, True), (False, False), ("hold_on_last_frame", False)):
            with self.subTest(mode=mode):
                source = json.dumps({"animations": {"idle": {"loop": mode}}})
                clips, _, _ = gecko.animations(source, {"body": "body"}, {}, [])
                self.assertIs(clips["idle"]["loop"], expected)

    def test_gecko_animation_roundtrip(self):
        data = read(BASE / "entities/crystal_crab.json")
        raw = fixture(data)
        jar = write_bundle(self.folder / "reef.jar", raw)
        imported = imports.load(jar, "test", strict=True)
        self.assertEqual(imported["sockets"], data["sockets"])
        self.assertEqual(imported["behavior"]["temper"], "passive")
        self.assertEqual(imported["spawn"]["biomes"], [])
        self.assertEqual(imported["attack"]["damage"], 0)
        imported["clips"]["tidal_crush"] = data["clips"]["tidal_crush"]
        label = "animation.crab.tidal_crush"
        package = imports.export_gecko(
            imported, {"tidal_crush": label}, out=self.folder
        )
        with zipfile.ZipFile(package["archive"]) as archive:
            self.assertEqual(archive.read(MODEL), raw[MODEL])
            self.assertEqual(archive.read(SKIN), raw[SKIN])
            self.assertIn(label, json.loads(archive.read(ANIM))["animations"])
        with self.assertRaisesRegex(ValueError, "overwrite"):
            imports.export_gecko(
                imported, {"tidal_crush": "animation.crab.idle"}, out=self.folder
            )
        second = imports.load(package["archive"], "roundtrip", strict=True)
        for t in range(41):
            # The shared world aim is an input from game logic, not part of the imported asset.
            self.assertEqual(
                sample(second, "tidal_crush", t, aim=[0, 0, 3.65])["sockets"],
                sample(data, "tidal_crush", t, aim=[0, 0, 3.65])["sockets"],
            )
        _, rig, files = compile_one(imported)
        self.assertNotIn("imported", rig)
        self.assertNotIn("skins", rig)
        self.assertFalse(any(k.endswith((".java", ".class", ".jar")) for k in files))
        self.assertNotIn(b'"body":"', files["entitystudio/catalog/test.json"])

    def test_mapping_geometry_and_expressions(self):
        pixels = Image.new("RGBA", (8, 8))
        for x in range(8):
            for y in range(8):
                pixels.putpixel((x, y), (x * 30, y * 30, 60, 255))
        mesh = {
            "minecraft:geometry": [
                {
                    "description": {
                        "texture_width": 8,
                        "texture_height": 8,
                        "identifier": "geometry.test",
                    },
                    "bones": [
                        {
                            "name": "Tip-1",
                            "parent": "Case",
                            "pivot": [2, 4, -2],
                            "locators": {"point": [2, 4, -4]},
                            "cubes": [
                                {
                                    "origin": [1, 3, -3],
                                    "size": [2, 2, 2],
                                    "pivot": [2, 4, -2],
                                    "rotation": [0, 90, 0],
                                    "inflate": 0.125,
                                    "uv": {
                                        "north": {"uv": [2, 0], "uv_size": [-2, 2]},
                                        "up": {
                                            "uv": [0, 0],
                                            "uv_size": [2, 2],
                                            "uv_rotation": 90,
                                        },
                                    },
                                }
                            ],
                        },
                        {"name": "Case", "pivot": [2, 3, -2]},
                    ],
                }
            ]
        }
        anim = {
            "animations": {
                "animation.test.flex": {
                    "animation_length": 0.5,
                    "bones": {
                        "Tip-1": {
                            "position": {
                                "0.0": [0, 0, 0],
                                "0.5": {"vector": [0, 0, -2], "easing": "easeInQuad"},
                            },
                            "rotation": {
                                "0.0": {"post": [0, 0, 0]},
                                "0.5": {"pre": [0, 90, 0], "post": [0, 70, 0]},
                            },
                            "scale": [1, 2, 1],
                        }
                    },
                    "particle_effects": {
                        "0.25": {"effect": "test:trace", "locator": "point"}
                    },
                }
            }
        }
        pack = {MODEL: encode(mesh), ANIM: encode(anim), SKIN: png(pixels)}
        data = imports.load(
            write_bundle(self.folder / "rot.zip", pack), "rot", strict=True
        )
        self.assertEqual(
            [v["name"] for v in data["bones"]], ["case", "tip_1", "tip_1_cube_0"]
        )
        self.assertEqual(data["sockets"]["point"]["offset"], [0, 0, 2])
        self.assertEqual(
            data["clips"]["flex"]["tracks"]["tip_1"][5],
            [5, 0, 0, 0.5, 0, -45, 0, 1, 2, 1],
        )
        self.assertEqual(data["clips"]["flex"]["tracks"]["tip_1"][-1][5], -70)
        self.assertEqual(sample(data, "flex", 5)["events"][0]["socket"], "point")
        _, rig, files = compile_one(data)
        cube = rig["bones"][-1]["boxes"][0]
        self.assertEqual(cube["size"], [2.25] * 3)
        from io import BytesIO

        img = Image.open(BytesIO(files["assets/entitystudio/textures/entity/rot.png"]))
        regions = faces(*cube["uv"], *cube["uvSize"])
        self.assertEqual(img.getpixel(regions[3][:2]), pixels.getpixel((1, 0)))
        self.assertEqual(img.getpixel(regions[0][:2]), pixels.getpixel((0, 1)))
        self.assertEqual(img.getpixel(regions[5][:2])[-1], 0)
        anim["animations"]["animation.test.flex"]["bones"]["Case"] = {
            "position": ["query.anim_time", 0, 0]
        }
        pack[ANIM] = encode(anim)
        dynamic = write_bundle(self.folder / "dynamic.zip", pack)
        live = imports.load(dynamic, "dyn", strict=True)
        self.assertAlmostEqual(live["clips"]["flex"]["tracks"]["case"][5][1], 0.25)
        self.assertIn("case", live["clips"]["flex"]["drivers"])
        anim["animations"]["animation.test.flex"]["bones"]["Case"] = {
            "rotation": [10, "query.unknown_motion", 20]
        }
        pack[ANIM] = encode(anim)
        dynamic = write_bundle(self.folder / "unknown.zip", pack)
        with self.assertRaisesRegex(ValueError, "diagnostics"):
            imports.load(dynamic, "dyn", strict=True)
        fallback = imports.load(dynamic, "dyn")
        self.assertIn("dynamic expression", str(fallback["imported"]["warnings"]))
        self.assertIn("rotation.y", str(fallback["imported"]["warnings"]))
        self.assertEqual(
            fallback["clips"]["flex"]["tracks"]["case"][0][4:7], [10, 0, -20]
        )
        self.assertEqual(imports.original(fallback, "animation"), pack[ANIM])

    def test_mirror_and_faces(self):
        uvs = gecko.box_faces([3, 5], [4, 5, 6], True)
        self.assertEqual(uvs["north"], [13, 11, -4, 5, 0, False])
        self.assertEqual(uvs["east"], [9, 11, -6, 5, 0, False])
        self.assertEqual(uvs["west"], [19, 11, -6, 5, 0, False])
        source = Image.new("RGBA", (2, 2))
        source.putpixel((0, 0), (255, 0, 0, 255))
        dest = Image.new("RGBA", (16, 8))
        paste_faces(
            dest,
            faces(0, 0, 2, 2, 2),
            source,
            {"width": 2, "height": 2},
            {"faces": {"down": [0, 0, 2, 2, 0, True]}},
        )
        self.assertEqual(dest.getpixel((4, 1)), (255, 0, 0, 255))

    def test_java_static_subset(self):
        items = java_fixture(png(Image.new("RGBA", (512, 512), "teal")))
        java = imports.load(write_bundle(self.folder / "test.jar", items), "claw")
        self.assertEqual(java["bones"][0]["pivot"], [0, 12, 0])
        self.assertEqual(java["bones"][1]["pivot"], [0, -4, 6])
        self.assertEqual(
            java["bones"][0]["boxes"][1]["mapping"]["faces"]["north"][2], -12
        )
        self.assertEqual(java["bones"][1]["boxes"][0]["size"], [8.25, 3.25, 3.25])
        with self.assertRaisesRegex(ValueError, "No constant cube layer"):
            java_model.extract(
                b"class Dynamic { void render() { play(); } }", False, [], (32, 32)
            )

    def test_archive_selection(self):
        jar = write_bundle(
            self.folder / "unknown.jar",
            {
                "../outside.png": b"bad",
                "a/b.geo.json": b"{}",
                "a/c.geo.json": b"{}",
                "m.class": b"x",
            },
        )
        scan = assets.scan(jar)
        self.assertIn("../outside.png", scan["skipped"])
        with self.assertRaisesRegex(ValueError, "--model"):
            imports.load(jar, "example")
        with assets.Assets(jar) as files, self.assertRaises(ValueError):
            files.read("../outside.png")
        self.assertNotIn("../outside.png", scan["textures"])
