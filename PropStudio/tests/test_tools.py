"""Exercise the public command and unified tool surfaces in a clean workspace."""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from mcstudio.mcp import Server
from propstudio.cli import main


class Interfaces(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.server = Server(self.root, "unused", ["prop"], include_guide=True)
        self.path = "PropStudio/props/test.json"

    def tool(self, name, *, ok=True, **args):
        req = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "prop_" + name, "arguments": args},
        }
        result = self.server.receive(req)["result"]
        self.assertEqual(result.get("isError", False), not ok, str(result)[:450])
        return result.get("structuredContent", {})

    def test_project(self):
        new = self.tool("init", preset="workshop", output=self.path)
        data = self.tool("read", source=self.path)
        self.assertEqual(new["revision"], data["revision"])
        self.assertEqual(self.tool("validate", source=self.path, strict=True)["states"], 707)
        doc = data["document"]
        doc["name"] = "Another Workshop"
        opts = {"output": self.path, "document": doc, "expected": data["revision"]}
        self.tool("write", **opts, dry_run=True)
        self.assertNotEqual(self.tool("read", source=self.path)["document"]["name"], doc["name"])
        self.tool("write", **opts)
        self.tool("write", **opts, ok=False)
        self.tool("preview", source=self.path, output="preview.html", block="keepsake_cabinet")
        self.assertIn("Another Workshop", (self.root / "preview.html").read_text("utf-8"))
        self.tool("catalog", source=self.path, output="catalog.json")
        self.assertTrue((self.root / "catalog.json").is_file())
        self.tool("export", source=self.path, output="mod", mode="embedded")
        self.assertTrue((self.root / "mod/propstudio-manifest.json").is_file())
        self.assertFalse((self.root / "mod/build.gradle").exists())
        for extra in ({"allow_breaking": True}, {"build": True}, {"lab": True}, {"mode": "unsupported"}):
            self.tool("export", source=self.path, output="fail", ok=False, **extra)
        self.assertFalse((self.root / "fail").exists())
        self.tool("init", output="../other.json", ok=False)
        self.tool("read", source="../host.json", ok=False)

    def test_agent_edit_conflict_and_restore(self):
        src = {"source": self.path}
        self.tool("init", preset="drawer", output=self.path)
        info = self.tool("inspect", **src, limit=2)
        self.assertEqual((info["total"], info["next"]), (4, 2))
        block = self.tool("inspect", **src, block="walnut_drawer")
        key = block["path"] + ".model.main_pull.glow"
        change = {"changes": {key: 4}, **src}
        preview = self.tool("patch", **change)
        self.assertFalse(preview["written"])
        self.assertEqual(self.tool("history", **src)["revisions"], [])
        self.tool("patch", **change, dry_run=False, ok=False)
        applied = self.tool("patch", **change, dry_run=False, expect=info["revision"])
        self.assertEqual(preview["revision"], applied["revision"])
        self.assertEqual(self.tool("inspect", **src, path=key)["value"], 4)
        self.tool("patch", **change, dry_run=False, expect=info["revision"], ok=False)
        self.tool("patch", **src, changes={key: 50}, dry_run=False, expect=applied["revision"], ok=False)
        self.assertEqual(self.tool("history", **src)["revisions"], [info["revision"]])
        revert = {"revision": info["revision"][:12], "expect": applied["revision"], **src}
        self.assertFalse(self.tool("restore", **revert)["written"])
        self.assertTrue(self.tool("restore", **revert, dry_run=False)["written"])
        self.assertEqual(self.tool("inspect", **src)["revision"], info["revision"])

    def test_agent_ray(self):
        self.tool("init", preset="drawer", output=self.path)
        query = {"source": self.path, "block": "walnut_drawer", "ray": [[8, 28, 19], [8, 3, 19]]}
        frames = self.tool("probe", **query, ticks=[0, 3, 8])["frames"]
        self.assertEqual([f["ray"]["hit"] for f in frames], [False, False, True])
        self.assertEqual({r["action"] for r in frames[-1]["ray"]["candidates"]}, {"insert", "take"})
        self.tool("probe", **query, ticks=[9], ok=False)
        self.tool("probe", **query, ticks=[0] * 33, ok=False)

    def test_agent_extract(self):
        self.tool("init", preset="workshop", output=self.path)
        query = {"source": self.path, "output": "slices/one.json", "block": "walnut_drawer", "strict": True}
        self.assertEqual(self.tool("extract", **query, dry_run=True)["blocks"], ["walnut_drawer"])
        self.assertFalse((self.root / query["output"]).exists())
        info = self.tool("extract", **query)
        self.assertEqual(info["verified"]["poseSamples"], 3)
        self.assertEqual(self.tool("inspect", source=query["output"])["total"], 1)
        self.tool("extract", **query, ok=False)
        self.tool("extract", source=self.path, family="milk_chocolate", output="../elsewhere.json", ok=False)

    def test_agent_instrumentation_and_review(self):
        self.tool("init", preset="drawer", output=self.path)
        opts = {"source": self.path, "output": "watched", "mode": "embedded", "timeline": True}
        self.assertTrue(self.tool("export", **opts)["timeline"])
        self.assertEqual(len(list((self.root / "watched").rglob("PropTimeline.java"))), 1)
        review = dict(opts, dry_run=True, update=True)
        self.tool("export", **review, patch_out="../bad.patch", ok=False)
        diff = self.tool("export", **review, patch_out="dry-run.patch")
        self.assertEqual(diff["patch"]["bytes"], 0)
        self.assertEqual((self.root / "dry-run.patch").read_bytes(), b"")

    def test_cover_probe(self):
        self.tool("init", preset="cover", output=self.path)
        args = {"source": self.path, "block": "brass_shutter", "ticks": [3, 4], "direction": "close"}
        result = self.tool("probe", **args, ray=[[8, 8, -8], [8, 8, 24]])
        self.assertEqual([f["collisionRay"]["hit"] for f in result["frames"]], [False, True])
        out = io.StringIO()
        with redirect_stdout(out):
            code = main(
                [
                    "probe",
                    str(self.root / self.path),
                    "--block",
                    "brass_shutter",
                    "--direction",
                    "close",
                    "--ticks",
                    "3",
                    "4",
                    "--ray",
                    "8",
                    "8",
                    "-8",
                    "8",
                    "8",
                    "24",
                ]
            )
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out.getvalue()), result)

    def test_cli(self):
        def command(*args, success=True):
            out, err = io.StringIO(), io.StringIO()
            with redirect_stderr(err), redirect_stdout(out):
                code = main([str(k) for k in args])
            self.assertEqual(code == 0, success, err.getvalue())
            return json.loads(out.getvalue() or err.getvalue())

        src = self.root / "test.json"
        command("init", src, "--preset", "drawer", "--namespace", "sweetland")
        command("init", src, success=False)
        report = command("validate", src, "--strict")
        self.assertEqual(report["namespace"], "sweetland")
        self.assertEqual(report["blocks"], 4)
        result = command(
            "extract", src, "--block", "walnut_drawer", "-o", self.root / "drawer.json", "--strict"
        )
        self.assertEqual(result["verified"]["states"], 4)
        self.assertEqual(command("inspect", src, "--limit", 1)["next"], 1)
        probe = command("probe", src, "--block", "walnut_drawer", "--ticks", 0, 8)
        self.assertEqual(len(probe["frames"]), 2)
        edits = self.root / "changes.json"
        edits.write_text('{"name":"Workshop II"}', "utf-8")
        self.assertFalse(command("patch", src, "--changes", "@" + str(edits))["written"])
        self.assertEqual(command("history", src)["current"], report["sourceRevision"])
        folder = self.root / "resources"
        command("export", src, "-o", folder, "--mode", "resources", "--build", success=False)
        self.assertFalse(folder.exists())
        command("export", src, "-o", folder, "--mode", "resources")
        self.assertTrue((folder / "assets/sweetland/models/block/walnut_drawer.json").exists())
        self.assertFalse(any(folder.rglob("*.java")))
