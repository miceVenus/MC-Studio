"""Cross-surface tests for JSON CLI, Python, MCP, snapshot and build contracts."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from blockstudio import Scene, StudioError, request
from blockstudio.build import build
from blockstudio.common import dumps, load, loads, save
from blockstudio.interface import guide_topic
from blockstudio.mcp import BY_NAME, PROTOCOLS, Workspace, dispatch
from blockstudio.render import browser_binary

try:
    BROWSER = browser_binary()
except StudioError:
    BROWSER = None


def sample():
    s = Scene("test:fixture", (8, 6, 8), origin=(-65, 46, 87))
    g = s.group("panel", params={"height": 2})
    g.box([1, 0, 1], [2, {"$expr": "height-1"}, 2], "minecraft:stone", uid="surface")
    g.marker("at", "npc", [1, 2, 1], facing="west", name_zh="一号")
    return s


class Interface(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.path = sample().save(self.root / "fixture.json")

    def test_dynamic_reference(self):
        doc = guide_topic()
        commands = guide_topic("commands")
        self.assertEqual(list(commands), doc["commands"])
        self.assertTrue(commands["catalog scan"]["options"]["assets"]["repeatable"])
        self.assertIn("world", commands["pick"]["options"])
        self.assertIn("component", commands["patch-pixel"]["options"]["target"]["choices"])
        self.assertIn("loft", guide_topic("nodes")["nodes"])
        self.assertIn("rails", guide_topic("loft")["requires"])
        self.assertIn("Project.patch_pixel", guide_topic("python"))
        self.assertIn("target", guide_topic("Project.patch_pixel")["signature"])
        self.assertIn("scene.Selection.copy", guide_topic("python"))
        self.assertIn("path", guide_topic("analysis")["checks"])
        self.assertIn("manual.scene", guide_topic("manual")["pages"])
        self.assertIn("patch-pixel", guide_topic("manual.api")["markdown"])
        self.assertIn("##", guide_topic("manual.scene.1")["markdown"])
        with self.assertRaises(StudioError):
            guide_topic("manual.../file")
        self.assertTrue(request({"command": "validate", "args": ["-"], "stdin": doc["example"]})["ok"])
        for topic in ("commands", "python", "nodes", "analysis", "mcp", "request"):
            self.assertTrue(json.loads(dumps(guide_topic(topic))))

    def test_batch_success_and_structured_errors(self):
        doc = [
            {"argv": ["inspect", str(self.path), "--at", 1, 0, 2]},
            {"command": "inspect", "args": [str(self.path)], "options": {"at": [-64, 46, 89], "world": True}},
            {
                "command": "validate",
                "args": ["-"],
                "stdin": sample().group("bad").block((-1, 0, 1), "minecraft:stone").nodes,
            },
            {"argv": ["guide", "--unknown"]},
            {"command": "mcp"},
            {"command": "request"},
            {"argv": ["--version"]},
            {"command": "guide", "options": {"topic": "nodes"}},
        ]
        result = request(doc)
        self.assertFalse(result["ok"])
        rows = result["results"]
        self.assertEqual([r["index"] for r in rows], list(range(len(doc))))
        self.assertEqual(rows[0]["state"], rows[1]["state"])
        self.assertEqual([r["ok"] for r in rows], [True, True, False, False, False, False, False, True])
        with self.assertRaises(StudioError):
            loads('{"k":1,"k":2}')
        with self.assertRaises(StudioError):
            request([{}] * 257)
        proc = subprocess.run(
            [sys.executable, "-m", "blockstudio", "request", "-"],
            input=dumps(doc).encode(),
            capture_output=True,
            timeout=15,
        )
        self.assertEqual(proc.returncode, 2)
        self.assertEqual(loads(proc.stdout), loads(dumps(result)))
        self.assertFalse(proc.stderr)

    def test_transaction_and_history(self):
        path = str(self.path)
        rev = request({"argv": ["snapshot", path]})["revision"]
        change = {"target": "panel", "set": {"params.height": 4}}
        dry = {
            "command": "patch",
            "args": [path, "-"],
            "options": {"dry_run": True, "expect": rev[:12]},
            "stdin": change,
        }
        response = request(dry)
        self.assertEqual(response["delta"]["changed"], 8)
        self.assertEqual(request({"argv": ["validate", path]})["revision"], rev)
        written = request({**dry, "options": {"expect": rev}})
        self.assertEqual(written["revision"], response["after"])
        stale = request(
            [
                dry,
                {
                    "command": "edit",
                    "args": [path, "-"],
                    "options": dry["options"],
                    "stdin": {"op": "block", "at": [6, 0, 0], "block": "minecraft:stone"},
                },
            ]
        )
        self.assertTrue(all(r["error"]["code"] == "stale_revision" for r in stale["results"]))
        self.assertEqual(request({"argv": ["diff", path, "--rev", rev]})["changed"], 8)
        self.assertEqual(request({"argv": ["undo", path]})["revision"], rev)
        self.assertEqual(request({"argv": ["redo", path]})["revision"], written["revision"])
        bad = request(
            [
                {
                    "command": "patch",
                    "args": [path, "-"],
                    "stdin": [change, {"target": "panel", "move": [11, 0, 0]}],
                }
            ]
        )
        err = bad["results"][0]["error"]
        self.assertEqual(err["code"], "out_of_bounds")
        self.assertEqual(err["node"], "panel/@surface")
        self.assertEqual(err["group"], "panel")
        self.assertIn("world", err)
        self.assertEqual(request({"argv": ["history", path]})["revision"], written["revision"])
        request({"argv": ["restore", path, rev]})
        self.assertEqual(request({"argv": ["history", path]})["revision"], rev)
        request(
            {
                "command": "edit",
                "args": [path, "-"],
                "stdin": {"op": "omit", "from": [1, 0, 1], "to": [1, 0, 1]},
            }
        )
        self.assertEqual(request({"argv": ["inspect", path, "--at", 1, 0, 1]})["kind"], "untouched")

    def test_publish_and_conflict(self):
        output = self.root / "built"
        s = sample().worldgen("#minecraft:is_overworld", spacing=24, separation=6)
        a = build(s.data, output)
        self.assertEqual(a["sha256"], build(s.data, output)["sha256"])
        files = load(a["manifest"])["files"]
        self.assertEqual(sum("/worldgen/" in k for k in files), 3)
        self.assertEqual(load(output / "resources/data/test/worldgen/structure/fixture.json")["size"], 1)
        unrelated = save(output / "notes.txt", "keep")
        b = request(
            {
                "command": "build",
                "args": [str(self.path)],
                "options": {"out": str(output), "no_preview": True},
            }
        )
        self.assertFalse(b["worldgen"])
        self.assertFalse(Path(a["preview"]).exists())
        self.assertFalse((output / "resources/data/test/worldgen/structure/fixture.json").exists())
        self.assertEqual(unrelated.read_text(), "keep")
        template = Path(b["template"])
        save(template, b"manual")
        with self.assertRaises(StudioError) as e:
            build(s.data, output)
        self.assertEqual(e.exception.code, "output_conflict")
        self.assertEqual(template.read_bytes(), b"manual")
        self.assertFalse(Path(a["preview"]).exists())
        self.assertEqual(load(b["manifest"])["worldgen"], False)


class MCP(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.workspace = Workspace(self.root)
        self.doc = sample().data
        self.rid = {"id": self.doc["id"]}
        self.rev = self.call("write_scene", {"scene": self.doc})["revision"]

    def rpc(self, method, **params):
        return dispatch(self.workspace, {"jsonrpc": "2.0", "id": 7, "method": method, "params": params})

    def call(self, tool, args, failed=False):
        answer = self.rpc("tools/call", name=tool, arguments=args)["result"]
        result = answer["structuredContent"]
        self.assertEqual(answer["isError"], failed, str(result)[:512])
        self.assertEqual(loads(answer["content"][0]["text"]), loads(dumps(result)))
        return result["error"] if failed else result

    def test_stdio(self):
        init = self.rpc("initialize", protocolVersion=PROTOCOLS[1])["result"]
        self.assertEqual(init["protocolVersion"], PROTOCOLS[1])
        self.assertEqual({r["name"] for r in self.rpc("tools/list")["result"]["tools"]}, set(BY_NAME))
        self.assertEqual(self.rpc("unknown")["error"]["code"], -32601)
        self.assertIsNone(dispatch(self.workspace, {"jsonrpc": "2.0", "method": "notifications/initialized"}))
        lines = [
            {"jsonrpc": "2.0", "method": "initialize", "id": 1},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "method": "tools/call", "id": 2, "params": {"name": "list_scenes"}},
        ]
        proc = subprocess.run(
            [sys.executable, "-m", "blockstudio", "mcp", "--root", str(self.root)],
            input=("invalid\n" + "\n".join(map(dumps, lines)) + "\n").encode(),
            capture_output=True,
            timeout=15,
        )
        self.assertEqual(proc.returncode, 0)
        error, handshake, listing = [loads(line) for line in proc.stdout.splitlines()]
        self.assertEqual(error["error"]["code"], -32700)
        self.assertEqual(handshake["result"]["serverInfo"]["name"], "blockstudio")
        self.assertEqual(listing["result"]["structuredContent"]["scenes"], [self.rid["id"]])

    def test_root_replacement_and_bounded_reads(self):
        self.assertIn("curve", self.call("scene_guide", {"topic": "nodes"})["nodes"])
        self.assertEqual(self.call("read_scene", {"id": "test:../danger"}, True)["code"], "invalid_id")
        self.assertEqual(
            self.call("import_nbt", {**self.rid, "path": "../else.nbt"}, True)["code"], "workspace_path"
        )
        self.assertEqual(
            self.call("render_scene", {**self.rid, "tag": "../else"}, True)["code"], "workspace_path"
        )
        self.assertEqual(self.call("write_scene", {"scene": self.doc}, True)["code"], "stale_revision")
        s = sample()
        s.group("cells").stamp(
            ["minecraft:stone"], [[x, y, z, 0] for y in range(6) for z in range(8) for x in range(8)]
        )
        self.call("write_scene", {"scene": s.data, "expect": self.rev})
        page = self.call("read_scene", {**self.rid, "offset": 1, "limit": 1})
        self.assertTrue(page["truncated"])
        self.assertEqual(page["scene"]["nodes"][0]["nodes"][0]["blocks"]["total"], 384)
        self.assertIsNone(page["next_offset"])
        full = self.call("read_scene", {**self.rid, "offset": 1, "limit": 1, "full": True})
        self.assertEqual(len(full["scene"]["nodes"][0]["nodes"][0]["blocks"]), 384)
        self.assertFalse(full["truncated"])
        region = self.call("inspect_scene", {**self.rid, "cells": True, "limit": 3, "offset": 1})
        self.assertEqual(region["next_offset"], 4)
        self.assertEqual(len(region["cells"]), 3)
        record = self.call("export_markers", self.rid)
        self.assertEqual(load(record["output"])["markers"]["panel/at"]["world"], [-64, 48, 88])
        self.assertEqual(self.call("revisions", {**self.rid, "action": "undo"})["revision"], self.rev)

    @unittest.skipUnless(BROWSER, "No WebGL2 renderer installed")
    def test_mcp_feedback(self):
        args = {
            **self.rid,
            "tag": "v1",
            "camera": {
                "eye": [1.5, 1.5, 6],
                "target": [1.5, 1.5, 0.5],
                "projection": "ortho",
                "ortho_height": 3,
                "width": 160,
                "height": 128,
            },
        }
        response = self.rpc("tools/call", name="render_scene", arguments=args)["result"]
        self.assertFalse(response["isError"], response["structuredContent"])
        self.assertEqual(response["content"][1]["mimeType"], "image/png")
        image = response["structuredContent"]["shots"]["hero"]
        params = {"image": image}
        dry = self.call(
            "patch_pixels",
            {
                **self.rid,
                "dry_run": True,
                "edits": [
                    {
                        **params,
                        "x": 80,
                        "y": 64,
                        "target": "voxel",
                        "change": {"block": "minecraft:gold_block"},
                    }
                ],
            },
        )
        self.assertEqual(dry["delta"]["changed"], 1)
        camera = self.call("read_camera", params)["camera"]
        self.assertEqual(camera["width"], 160)
        hit = self.call("pick_pixel", {**params, "x": 80, "y": 64})
        self.assertEqual(hit["node"]["uid"], "panel/@surface")
        visible = self.call("project_pixel", {**params, "at": list(hit["world"]), "world": True})
        self.assertTrue(visible["visible"])
        self.assertTrue(self.call("pick_region", {**params, "rect": [0, 0, 159, 127]})["blocks"])
        edit = {**params, **self.rid, "x": 80, "y": 64, "change": {"set": {"params.height": 3}}}
        self.assertEqual(self.call("patch_pixel", {**edit, "dry_run": True})["delta"]["changed"], 4)
        self.assertEqual(self.call("patch_pixel", edit)["delta"]["changed"], 4)
        self.assertEqual(self.call("patch_pixel", edit, True)["code"], "stale_image")
        result = self.call("render_scene", {**self.rid, "tag": "v2", "camera": camera})["shots"]["hero"]
        self.assertNotEqual(result, image)
        self.assertGreater(
            self.call("compare_views", {"before": image, "after": result})["visible_changes"], 0
        )
