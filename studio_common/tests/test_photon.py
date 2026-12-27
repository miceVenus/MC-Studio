"""Agent actions tested through the same root and discovery rules as MCP stdio."""

import json
import tempfile
import unittest
from pathlib import Path

import VFXStudio as FX
from studio_common import mcp
from studio_common.cli import dispatch
from studio_common.project import StudioError, read, sha
from VFXStudio.photon import native, nbt

SOURCE = Path(__file__).resolve().parents[2] / "examples" / "photon.json"


class PhotonTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()

    def tool(self, action, **args):
        reply = mcp.call(FX.Project, self.root, "vfx_photon_" + action, args)
        return json.loads(reply["content"][0]["text"])

    def test_create_patch_build(self):
        start = self.tool("create", output="a.fxproj", options={"id": "sample:test/spray"})
        self.assertEqual(start["objects"][0]["count"], 64)
        old = (self.root / "a.fxproj").read_bytes()
        options = {
            "expect": start["revision"],
            "changes": {
                "spray.count": 92,
                "spray.maxParticles": 120,
                "spray.speed": [1.5, 2],
                "spray.color": "#7fffd499",
                "spray.shape": "circle",
                "spray.velocity": [1, 2, 3],
                "spray.instancing": False,
            },
        }
        preview = self.tool("patch", source="a.fxproj", options=dict(options, dry_run=True))
        self.assertFalse((self.root / "b.fxproj").exists())
        patched = self.tool("patch", source="a.fxproj", output="b.fxproj", options=options)
        self.assertEqual(patched["revision"], preview["revision"])
        self.assertEqual(old, (self.root / "a.fxproj").read_bytes())
        self.tool("build", source="b.fxproj", output="pack")
        x = self.tool("inspect", source="pack/assets/sample/fx/test/spray.fx")["objects"][0]
        for k, v in options["changes"].items():
            self.assertEqual(x[k.split(".")[1]], v)
        self.assertEqual(read(self.root / "pack/pack.mcmeta")["pack"]["pack_format"], 34)
        self.assertEqual(
            (self.root / "b.fxproj").read_bytes(),
            (self.root / "pack/projects/sample/test/spray.fxproj").read_bytes(),
        )
        with self.assertRaises(StudioError):
            self.tool("patch", source="b.fxproj", output="c.fxproj", options=options)
        self.assertFalse((self.root / "c.fxproj").exists())

    def test_direct_fx_native_extension_fields(self):
        self.tool("create", output="a.fx")
        root = native(self.root / "a.fx")
        root["fxData"]["extra/module"] = {
            "labels": ["🌊\0潮"],
            "future": nbt.typed("long", 2**62 + 1),
            "xs": nbt.typed("int_array", [0, -1, 7]),
            "gain": nbt.typed("float", 0.3),
        }
        root["fxData"]["timeline"] = {"id": nbt.typed("short", 6)}
        (self.root / "foreign.fx").write_bytes(nbt.encode(root))
        pointer = "/fxData/extra~1module/gain"
        self.tool(
            "patch",
            source="foreign.fx",
            output="b.fx",
            options={"changes": {pointer: 0.75, "spray.rate": 0.5}},
        )
        self.assertEqual(
            self.tool("inspect", source="b.fx", options={"path": pointer})["value"], nbt.typed("float", 0.75)
        )
        result = native(self.root / "b.fx")
        root["fxData"]["extra/module"]["gain"]["value"] = 0.75
        for k in ("timeline", "extra/module"):
            self.assertEqual(root["fxData"][k], result["fxData"][k])
        self.assertEqual(self.tool("inspect", source="b.fx")["objects"][0]["rate"], 0.5)
        with self.assertRaises(StudioError):
            self.tool("build", source="b.fx", output="no_id")
        self.tool("build", source="b.fx", output="native", options={"id": "example:patch"})
        self.assertEqual(native(self.root / "native/assets/example/fx/patch.fx"), result)

    def test_catalog_is_deterministic(self):
        for i in ["a", "b"]:
            dispatch(FX.Project, {"action": "photon_build", "source": SOURCE, "output": self.root / i})
        manifest = read(self.root / "a/manifest.json")
        self.assertEqual(manifest, read(self.root / "b/manifest.json"))
        self.assertEqual(sum(r["objects"] for r in manifest["effects"]), 3)
        self.assertEqual(len(manifest["effects"]), 2)
        for f, h in manifest["files"].items():
            self.assertEqual(h, sha((self.root / "a" / f).read_bytes()))

    def test_resource_and_root_safety(self):
        for key in ("bad:../../x", "bad:a//2", "bad:..", "foo:assets/.", "../:a", "foo:/x", "../texture.png"):
            with self.subTest(key=key), self.assertRaises(StudioError):
                self.tool("create", output="forbidden.fx", options={"id": key})
        for output in ("../escape.fx", "app.py", "/root/escape.fx", "C:/outside.fx"):
            with self.assertRaises(StudioError):
                self.tool("create", output=output)
        self.tool("create", output="new.fx")
        with self.assertRaises(FileExistsError):
            self.tool("create", output="new.fx")
        with self.assertRaises(StudioError):
            self.tool(
                "patch", source="new.fx", output="wrong.fxproj", options={"changes": {"spray.count": 2}}
            )
        self.assertFalse((self.root / "forbidden.fx").exists())

    def test_bad_inputs(self):
        for data in (
            {"count": -1},
            {"rate": 0},
            {"shape": "wrong"},
            {"color": "#bad"},
            {"speed": [10, 4]},
            {"looping": 1},
            {"size": [1, 2]},
            {"gradient": [[1, "#ff0000"], [0, "#00ffff"]]},
            {"duration": 0},
            {"bogus": True},
            {"maxParticles": 8, "count": 9},
        ):
            with self.subTest(data=data), self.assertRaises(StudioError):
                self.tool("create", output="bad.json", options={"emitters": [{"name": "bad", **data}]})
        with self.assertRaises(StudioError):
            self.tool("create", output="bad.json", options={"emitters": [{"name": "x"}] * 2})
        (self.root / "corrupt.fx").write_bytes(b"\x1f\x8b")
        with self.assertRaises(ValueError):
            self.tool("inspect", source="corrupt.fx")
        self.tool("create", output="test.fx")
        for changes in (
            {"missing.speed": 1},
            {"/fxData/no": 0},
            {"spray.count": 999999},
            {"spray.speed": [5, 3]},
            {"spray.looping": "yes"},
            {"/version": 11},
        ):
            with self.assertRaises(StudioError):
                self.tool("patch", source="test.fx", output="bad.fx", options={"changes": changes})
        self.assertFalse((self.root / "bad.fx").exists())
