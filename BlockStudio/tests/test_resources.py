import base64
import json
import os
import struct
import unittest
import zipfile
import zlib
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from blockstudio import Catalog, Scene, StudioError, audit_resources, request, scan
from blockstudio.analysis import _png
from blockstudio.assets import Assets
from blockstudio.common import save
from blockstudio.config import profile
from blockstudio.mcp import BY_NAME, Workspace, dispatch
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


class PreviewStages(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ, BLOCKSTUDIO_PROFILE=""))
        self.local = self.root / ".local"
        self.local.mkdir()
        self.pack = fixture(self.local / "test.jar")
        save(self.local / "catalog.json", {"test:column": {"default": {"axis": "y"}}})
        self.profile = save(self.local / "profile.json", {"catalog": "catalog.json", "assets": ["test.jar"]})
        self.scene = Scene("test:stages", (6, 2, 2))
        self.scene.block((0, 0, 0), "test:column")

    def build(self, workspace, **options):
        result = dispatch(
            workspace,
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": "build_scene", "arguments": {"id": "test:stages", **options}},
            },
        )["result"]
        self.assertFalse(result["isError"], result["structuredContent"])
        self.assertEqual(
            json.loads(result["content"][0]["text"])["render"], result["structuredContent"]["render"]
        )
        return result["structuredContent"]

    def test_mcp_bake_is_opt_in_per_call_and_preserves_export(self):
        for tool in ("build_scene", "render_scene", "build_level", "audit_journey"):
            option = BY_NAME[tool]["inputSchema"]["properties"]["bake_textures"]
            self.assertIs(option["default"], False)
        workspace = Workspace(self.root, self.profile)
        workspace.call("write_scene", {"scene": self.scene.data})
        with patch.object(Assets, "add", side_effect=AssertionError("shape opened a pack")):
            first = self.build(workspace)
        self.assertEqual(first["render"]["texture_mode"], "shape")
        self.assertIn("色块", first["render"]["texture_hint"])
        self.assertIn("bake_textures=true", first["render"]["texture_hint"])
        self.assertNotIn("fallback_examples", first["render"])
        baked = self.build(workspace, bake_textures=True)
        self.assertEqual(baked["render"]["texture_mode"], "bake")
        self.assertEqual(baked["render"]["textures"], 1)
        self.assertIn("1/1", baked["render"]["texture_hint"])
        self.assertEqual(first["sha256"], baked["sha256"])
        self.assertEqual(first["render"], self.build(workspace)["render"])
        with self.assertRaises(StudioError):
            workspace.call("build_scene", {"id": "test:stages", "bake_textures": "yes"})

    def test_local_bake_resolves_defaults_without_registering_blocks(self):
        for i in range(1, 6):
            self.scene.block((i, 0, 0), f"other:missing_{i}")
        workspace = Workspace(self.root)
        workspace.call("write_scene", {"scene": self.scene.data})
        with patch("blockstudio.config.profile_paths", side_effect=AssertionError("unexpected profile read")):
            first = self.build(workspace)
        save(self.local / "bad.jar", b"unreadable archive")
        save(self.profile, {"catalog": "catalog.json", "assets": ["gone.jar", "test.jar", "bad.jar"]})
        baked = self.build(workspace, bake_textures=True)
        self.assertEqual(first["sha256"], baked["sha256"])
        self.assertFalse(workspace.catalog.blocks)
        info = baked["render"]
        self.assertEqual(info["model_states"], 1)
        self.assertEqual(info["approximate_states"], 5)
        self.assertEqual(info["skipped_sources"], 2)
        self.assertEqual(info["fallback_examples"], [f"other:missing_{i}" for i in range(1, 4)])
        self.assertNotIn(str(self.local), str(info))

    def test_no_external_paths_from_workspace_bake(self):
        work = self.root / "isolated"
        save(work / ".local/profile.json", {"assets": [str(self.pack)]})
        self.scene.block((1, 0, 0), "test:column[axis=y]")
        workspace = Workspace(work)
        workspace.call("write_scene", {"scene": self.scene.data})
        info = self.build(workspace, bake_textures=True)["render"]
        self.assertEqual(info["textures"], 0)
        self.assertEqual(info["skipped_sources"], 1)
        self.assertIn("色块", info["texture_hint"])
        with patch.dict(os.environ, BLOCKSTUDIO_PROFILE=str(self.profile)):
            self.assertEqual(self.build(workspace, bake_textures=True)["render"]["model_states"], 2)

    def test_cli_and_python_only_bake_imported_assets(self):
        with patch.dict(os.environ, BLOCKSTUDIO_PROFILE=str(self.profile)):
            self.assertEqual(payload(self.scene.compile())[1]["texture_mode"], "shape")
            for mode, flags in (("shape", []), ("bake", ["--profile", str(self.profile)])):
                args = ["-", "-o", str(self.root / mode), *flags]
                result = request({"command": "build", "args": args, "stdin": self.scene.data})
                self.assertTrue(result["ok"], result)
                self.assertEqual(result["render"]["texture_mode"], mode)
                self.assertEqual(result["render"]["textures"], int(mode == "bake"))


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
