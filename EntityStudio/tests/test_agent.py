from __future__ import annotations

import base64
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "GameBridge"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "examples"))

from resource_roundtrip import fixture, write_bundle

from entitystudio import workspace

BASE = Path(__file__).resolve().parents[1]

try:
    from gamebridge.mcp import TOOLS, Server
except ModuleNotFoundError as exc:
    if exc.name != "gamebridge":
        raise
    raise unittest.SkipTest(
        "Install the GameBridge sibling checkout for MCP integration tests"
    ) from exc


class Agent(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.folder = Path(root.name)
        (self.folder / "entities").mkdir()
        (self.folder / "inbox").mkdir()
        shutil.copyfile(
            BASE / "entities/crystal_crab.json",
            self.folder / "entities/crystal_crab.json",
        )
        env = patch.dict(os.environ, {"ENTITYSTUDIO_HOME": root.name})
        env.start()
        self.addCleanup(env.stop)
        self.server = Server("unit")
        self.crab = {"id": "crystal_crab"}

    def invoke(self, tool, **args):
        response = self.server.receive(
            {
                "jsonrpc": "2.0",
                "method": "tools/call",
                "id": 21,
                "params": {"name": "entity_" + tool, "arguments": args},
            }
        )
        self.assertIn("result", response)
        blocks = response["result"]["content"]
        self.assertFalse(response["result"]["isError"], blocks[0]["text"][:500])
        if len(blocks) > 1:
            self.assertTrue(base64.b64decode(blocks[1]["data"]).startswith(b"\x89PNG"))
        return json.loads(blocks[0]["text"])

    def test_contact_and_shared_export(self):
        contact = self.invoke(
            "motion_check",
            **self.crab,
            config={"step": 0.25, "clips": ["slam"], "subtrees": ["hip_left_0"]},
        )
        self.assertGreater(contact["samples"], 36)
        shared = self.invoke(
            "export_bundle",
            ids=["crystal_crab"],
            namespace="reef",
            package="dev.example.reef",
            options={"crystal_crab": {"performance": {}}},
        )
        self.assertTrue(Path(shared["performance"]).exists())
        self.assertEqual(shared["entities"], ["crystal_crab"])

    def test_transaction_and_rollback(self):
        previous = self.invoke("read", **self.crab)["revision"]
        edits = json.loads((BASE / "examples/add_claw_action.json").read_bytes())
        changed = self.invoke("edit", **self.crab, steps=edits, expect=previous)
        self.assertNotEqual(previous, changed["revision"])
        self.assertEqual(
            self.invoke("timeline", **self.crab, clip="reef_salute")["events"][0][
                "tick"
            ],
            16,
        )
        with self.assertRaisesRegex(ValueError, "Stale revision"):
            self.server.invoke(
                "entity_edit", dict(**self.crab, steps=edits, expect=previous)
            )
        bad = [{"op": "socket", "name": "missing", "bone": "imaginary"}]
        with self.assertRaisesRegex(ValueError, "Unknown bone"):
            self.server.invoke(
                "entity_edit", dict(**self.crab, steps=bad, expect=changed["revision"])
            )
        self.assertEqual(
            self.invoke("read", **self.crab)["revision"], changed["revision"]
        )
        self.assertEqual(
            self.invoke(
                "restore", **self.crab, expect=changed["revision"], old=previous
            )["revision"],
            previous,
        )

    def test_agent_workflow(self):
        self.assertEqual(len(TOOLS), len({t["name"] for t in TOOLS}))
        self.assertEqual(
            len(self.invoke("bones", **self.crab, bone="claw_right")["bones"]), 2
        )
        plan = self.invoke("timeline", **self.crab, clip="tidal_crush")
        self.assertEqual(plan["hit"], 24)
        sample = self.invoke(
            "sample", **self.crab, clip="tidal_crush", tick=24, point=[0, 0.9, 3.65]
        )
        self.assertTrue(sample["contains"]["dive"])
        trail = self.invoke(
            "trail",
            **self.crab,
            clip="tidal_crush",
            socket="right_palm",
            start=20,
            end=24,
            step=0.5,
        )
        self.assertEqual(len(trail["samples"]), 9)
        bundle = self.invoke("handoff", **self.crab)
        self.assertTrue(Path(bundle["zip"]).is_file())
        part = self.invoke("extract", **self.crab, bone="claw_right")
        self.assertTrue(Path(part["file"]).is_file())
        scanned = fixture(workspace.source("crystal_crab"))
        write_bundle(self.folder / "inbox/input.zip", scanned)
        self.assertEqual(self.invoke("scan", input="input.zip")["counts"]["models"], 1)
        new = self.invoke("import", input="input.zip", id="specimen")
        updated = self.invoke(
            "add_clip",
            id="specimen",
            expect=new["revision"],
            label="rise",
            clip={
                "length": 5,
                "loop": False,
                "tracks": {"shell": [[0, 0, 0, 0, 0, 0, 0], [5, 0, 4, 0, 0, 0, 0]]},
            },
        )
        self.assertTrue(
            self.invoke(
                "export_gecko", id="specimen", clips={"rise": "animation.crab.rise"}
            )["added"]
        )
        modified = self.invoke(
            "attach",
            id="specimen",
            source="crystal_crab",
            bone="claw_right",
            parent="shell",
            prefix="extra_",
            expect=updated["revision"],
        )
        self.assertEqual(modified["bones"], 45)
        self.assertEqual(
            self.invoke(
                "restore",
                id="specimen",
                expect=modified["revision"],
                old=new["revision"],
            )["revision"],
            new["revision"],
        )
        for path in (
            "../untrusted.jar",
            "C:/other.zip",
            "/tmp/other.jar",
            "..\\outside",
            "a/../b",
            "a:b",
        ):
            with self.assertRaises(ValueError):
                self.server.invoke("entity_scan", {"input": path})

    @unittest.skipUnless(
        os.getenv("STUDIO_TEST_BROWSER"), "Enable the installed headless browser"
    )
    def test_image_tools(self):
        args = {
            **self.crab,
            "clip": "tidal_crush",
            "tick": 24,
            "size": "640x480",
            "layers": ["circle"],
        }
        image = self.invoke("render", **args)
        px, py = map(round, image["sockets"]["right_palm"])
        result = self.invoke(
            "pick", **self.crab, artifact=image["artifact"], x=px, y=py
        )
        self.assertTrue(result["hit"])
        self.assertEqual(result["bone"], "claw_right")
        self.assertEqual(result["path"], "bones.23.boxes." + str(result["box"]))
        self.assertFalse(
            self.invoke("pick", **self.crab, artifact=image["artifact"], x=0, y=0)[
                "hit"
            ]
        )
        before = self.invoke("compare", **args, before_tick=8)
        self.assertEqual(before["frames"], 2)
        sheet = self.invoke(
            "sheet",
            **self.crab,
            clip="tidal_crush",
            views=["angle", "side"],
            ticks=[8, 24],
            cols=2,
        )
        self.assertEqual(sheet["frames"], 4)
        meta = json.loads(Path(sheet["metadata"]).read_bytes())
        for i, index in enumerate(meta["frames"]):
            x, y = index["sockets"]["shell_center"]["screen"]
            hit = self.invoke(
                "pick",
                **self.crab,
                artifact=sheet["artifact"],
                x=index["x"] + round(x),
                y=index["y"] + round(y),
            )
            self.assertTrue(hit["hit"])
            self.assertEqual(hit["index"], i)
        Path(image["image"]).write_bytes(b"stale")
        with self.assertRaisesRegex(ValueError, "stale"):
            self.server.invoke(
                "entity_pick", dict(**self.crab, artifact=image["artifact"], x=px, y=py)
            )
        result = self.invoke(
            "loop", **self.crab, clip="tidal_crush", size="320x240", fps=5
        )
        self.assertTrue(Path(result["file"]).is_file())
        self.assertEqual(result["frames"], 10)
