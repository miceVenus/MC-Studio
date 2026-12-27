import base64
import json
import struct
import unittest
import zipfile
import zlib
from pathlib import Path
from tempfile import TemporaryDirectory

from blockstudio import Catalog, Scene, StudioError, audit_resources, scan
from blockstudio.analysis import _png
from blockstudio.assets import Assets
from blockstudio.common import save
from blockstudio.config import profile
from blockstudio.preview import payload
from blockstudio.state import parse
from blockstudio.texture import Texture


def image(rgb):
    return _png(4, 4, [bytes(rgb) * 4] * 4)


def fixture(path):
    docs = {
        "blockstates/column": {
            "variants": {
                "axis=y": {"model": "test:block/column"},
                "axis=x": {"model": "test:block/column", "x": 90, "y": 90, "uvlock": True},
            }
        },
        "blockstates/fence": {
            "multipart": [
                {"apply": {"model": "test:block/column"}},
                {
                    "when": {"OR": [{"north": "true"}, {"south": "true"}]},
                    "apply": {"model": "test:block/column", "y": 90},
                },
            ]
        },
        "models/block/core": {
            "textures": {"side": "#all"},
            "elements": [
                {
                    "from": [2, 0, 2],
                    "to": [14, 16, 14],
                    "faces": {
                        "up": {"texture": "#all", "cullface": "up"},
                        "north": {"texture": "#side", "rotation": 90},
                    },
                }
            ],
        },
        "models/block/column": {"parent": "test:block/core", "textures": {"all": "test:block/marble"}},
        "lang/en_us": {"block.test.column": "Column"},
        "lang/zh_cn": {"block.test.column": "石柱"},
    }
    with zipfile.ZipFile(path, "w") as jar:
        for filename, doc in docs.items():
            jar.writestr("assets/test/" + filename + ".json", json.dumps(doc))
        jar.writestr("assets/test/textures/block/marble.png", image((65, 12, 30)))
    return path


class Resources(unittest.TestCase):
    def test_assets_overlay_and_labels(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            jar = fixture(root / "pack.jar")
            pack = root / "overlay"
            save(pack / "assets/test/lang/zh_cn.json", {"block.test.column": "黑曜岩柱"})
            save(pack / "assets/test/textures/block/marble.png", image((5, 60, 110)))
            cat = Catalog()
            cat.add_assets(jar, discover=True)
            self.assertEqual(cat.search("石柱")["total"], 1)
            self.assertFalse(cat.check(parse("test:column")))
            self.assertEqual(cat.blocks["test:column"]["property_hints"]["axis"], ["x", "y"])
            cat.add_assets(pack)
            self.assertEqual(cat.search("黑曜岩柱")["total"], 1)
            with Assets([jar, pack]) as assets:
                geo = assets.resolve("test:column", {"axis": "x"})
                self.assertEqual(len(geo), 2)
                self.assertEqual(Texture(base64.b64decode(assets.images[0])).average(), (5, 60, 110))
                self.assertNotEqual(geo[0][3], 2)
                self.assertEqual(len(assets.resolve("test:fence", {"north": "true"})), 4)
                self.assertEqual(len(assets.resolve("test:fence", {})), 2)
            with Assets([pack, jar]) as assets:
                tex = assets.binary("textures", "test:block/marble", "png")
                self.assertEqual(Texture(tex).sample(0.5, 0.5), (65, 12, 30, 255))

    def test_scan_profile_and_authority(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            mods = root / "mods"
            mods.mkdir()
            jar = fixture(mods / "test.jar")
            desc = {
                "properties": {"axis": ["x", "y"]},
                "default": {"axis": "y"},
                "collision": [[6.5, 0, 6.5, 9.5, 16, 9.5]],
                "light": 1,
                "lookup": {"x": 0},
                "variants": [{"light": 8, "collision": []}],
            }
            file = save(root / "registry.json", {"blocks": {"test:column": desc}})
            s = scan(root / "static", mods=mods)
            c, assets = profile(s["profile"])
            self.assertFalse(c.check(parse("test:column")))
            c.merge(Catalog.read(file))
            self.assertTrue(c.check(parse("test:column")))
            c.merge(Catalog.read(s["catalog"]))
            self.assertTrue(c.check(parse("test:column")))
            for q, value in (("test:column", 1), ("test:column[axis=x]", 8)):
                self.assertEqual(c.physical(parse(q))["light"], value)
            self.assertEqual(c.physical(parse("test:column"))["collision"][0][0], 6.5)
            for bad in ("test:column[axis=z]", "test:column[unused=true]", "test:bad"):
                with self.assertRaises(StudioError):
                    c.check(parse(bad))
            result = scan(root / "trusted", mods=mods, inputs=[file])
            self.assertEqual(result["with_states"], 1)
            self.assertEqual(result["coverage"]["totals"]["textured"], 1)
            self.assertEqual(result["zh_cn"], 1)
            self.assertNotIn("test:fence", Catalog.read(result["catalog"]).blocks)
            with self.assertRaises(StudioError):
                scan(root / "trusted", assets=[jar])
            missing = audit_resources(c, [root / "static" / ".." / "mods" / "test.jar"])
            self.assertEqual(missing["totals"]["unverified"], 1)
            self.assertEqual(c.search("Column")["total"], 1)

    def test_manual_texture_and_invalid_resource(self):
        with TemporaryDirectory() as tmp:
            jar = fixture(Path(tmp) / "test.jar")
            s = Scene("test:preview", [2, 2, 2])
            s.block([0, 0, 0], "other:light")
            s.data["appearance"] = {
                "other:light": {
                    "boxes": [[1.5, 2, 3, 11, 12, 13]],
                    "texture": "test:block/marble",
                    "glow": 12,
                }
            }
            data, stats = payload(s.compile(), [jar])
            self.assertEqual(stats["manual_states"], ["other:light"])
            self.assertEqual(len(data["palette"][0]["faces"]), 6)
            self.assertEqual(data["palette"][0]["light"], 12)
            s.data["appearance"]["other:light"]["texture"] = "test:../escape"
            with self.assertRaises(StudioError):
                s.compile()

    def test_packed_png_and_alpha(self):
        def chunk(t, v):
            return struct.pack(">I", len(v)) + t + v + struct.pack(">I", zlib.crc32(t + v))

        for bits in (1, 2, 4, 8):
            head = struct.pack(">2I5B", 2, 1, bits, 3, 0, 0, 0)
            pixels = (1 << (8 - 2 * bits)).to_bytes(1, "big") if bits < 8 else bytes((0, 1))
            tex = Texture(
                b"\x89PNG\r\n\x1a\n"
                + chunk(b"IHDR", head)
                + chunk(b"PLTE", bytes([1, 2, 3, 10, 20, 30]))
                + chunk(b"tRNS", bytes((0, 255)))
                + chunk(b"IDAT", zlib.compress(b"\0" + pixels))
                + chunk(b"IEND", b"")
            )
            self.assertEqual(tex.pixel(0, 0), (1, 2, 3, 0))
            self.assertFalse(tex.opaque())
            self.assertEqual(tex.pixel(1, 0), (10, 20, 30, 255))
            self.assertEqual(tex.average(), (10, 20, 30))
