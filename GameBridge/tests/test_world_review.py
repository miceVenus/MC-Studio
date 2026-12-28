"""Offline coverage for guarded placement, camera evidence and recovery journaling."""

import sys
import unittest
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from gamebridge import client, layout, operations, placements, world_review
from gamebridge.review_plan import plan_source


class Review(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.out = self.root / "result"
        self.src = self.root / "input"
        base = self.src / "layout"
        base.mkdir(parents=True)
        payload = b"opaque NBT for the server"
        (base / "part.nbt").write_bytes(payload)
        at = [48, 80, 0]
        size = [1, 1, 1]
        self.dim = "minecraft:overworld"
        spec = {
            "format": "blockstudio.chunks/1",
            "id": "demo:patch",
            "origin": at,
            "size": size,
            "marker_sha256": placements.marker_digest({}),
            "records": 1,
            "chunks": [
                {
                    "id": "p",
                    "world": at,
                    "size": size,
                    "offset": [0, 0, 0],
                    "chunk": [3, 0, 0],
                    "path": "part.nbt",
                    "blocks": 1,
                    "air": 0,
                    "sha256": placements.digest(payload),
                }
            ],
        }
        client.write(base / "layout.json", spec)
        sha = placements.digest((base / "layout.json").read_bytes())
        self.camera = {
            "kind": "sight",
            "id": "lamp",
            "eye": [48.5, 80.62, 5.5],
            "target": [48.5, 80.62, 0.5],
            "mode": "first_person",
        }
        self.doc = {
            "format": "world-review/1",
            "base": "a" * 64,
            "revision": "b" * 64,
            "dimension": self.dim,
            "layout": {
                "format": spec["format"],
                "folder": "layout",
                "revision": sha,
                "records": 1,
                "chunks": 1,
                "air": 0,
            },
            "changes": [{"at": at, "before": "minecraft:air", "after": "minecraft:stone"}],
            "cells": 1,
            "checks": [self.camera],
        }
        client.write(self.src / "review.json", self.doc)
        self.info = {
            "session": "demo",
            "seed": "7",
            "dimension": self.dim,
            "observer": "id",
            "level": "GB_new",
            "gameMode": "survival",
            "origin": at,
            "size": size,
            "checks": ["lamp"],
            "entry": None,
            "layoutSha256": sha,
            "watch": [],
        }
        self.status = {
            **self.info,
            "seedText": "7",
            "frozen": True,
            "blockOrigin": [0, 0, 0],
            "worldSettings": {"effective": {"gameMode": "survival"}},
        }
        self.receipt = {"session": "demo", "instanceId": "job", "revision": sha, "layoutSha256": sha}
        self.bridge = Mock()
        self.active = {"state": "idle"}

        def call(op, **args):
            if op == "layout":
                return self.active
            self.assertIn(op, ("freeze", "status"))
            return self.status

        def apply(folder, **kwargs):
            self.assertEqual(kwargs["changes"], self.doc["changes"])
            self.assertEqual(kwargs["policy"], "loaded")
            kwargs["staged"](self.receipt)
            self.active = {**self.receipt, "state": "complete", "written": 1}
            return self.active

        def reset(receipt):
            self.assertEqual(layout.identity(receipt), self.receipt)
            self.active = {"state": "idle"}
            return {"state": "restored"}

        self.bridge.call.side_effect = call
        self.bridge.place_layout.side_effect = apply
        self.bridge.reset_layout.side_effect = reset
        self.bridge.check_blocks.return_value = {"ok": True, "cells": [{}], "conflicts": []}

    def run_review(self, shots, resume=False):
        with (
            patch.object(world_review, "binding", return_value=self.info),
            patch.object(world_review, "position"),
            patch.object(world_review, "capture", side_effect=shots),
        ):
            return world_review.execute(
                self.bridge, self.src, self.out, session="demo", seed=7, resume=resume
            )

    def test_zip_and_revision(self):
        archive = self.root / "bundle.zip"
        with zipfile.ZipFile(archive, "w") as z:
            for p in self.src.rglob("*"):
                if p.is_file():
                    z.write(p, p.relative_to(self.src))
        with plan_source(archive) as (plan, _, _, _):
            self.assertEqual(plan["layoutSha256"], self.info["layoutSha256"])
            self.assertNotEqual(plan["revision"], plan["layoutSha256"])
        with zipfile.ZipFile(archive, "a") as z:
            z.writestr("layout/../x.nbt", b"")
        with self.assertRaisesRegex(ValueError, "archive path"):
            with plan_source(archive):
                pass
        (self.src / "layout/part.nbt").write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "sha256"):
            with plan_source(self.src):
                pass

    def test_no_write_if_conflict(self):
        self.bridge.check_blocks.return_value = {"ok": False, "conflicts": [{"at": [48, 80, 0]}], "cells": []}
        self.assertFalse(self.run_review([])["ok"])
        self.bridge.place_layout.assert_not_called()
        self.bridge.reset_layout.assert_not_called()
        report = client.read(self.out / "results.json")
        self.assertEqual(report["attempts"][0]["reads"]["before"]["conflicts"][0]["at"], [48, 80, 0])

    def test_capture_failure_restores_then_resume(self):
        result = self.run_review([{}, RuntimeError("timeout"), {}])
        self.assertFalse(result["ok"])
        self.assertTrue(result["restored"])
        self.assertIsNone(result["pending"])
        self.assertEqual(self.bridge.check_blocks.call_count, 3)
        frames = []
        for name in ("before.png", "after.png", "restored.png"):
            (self.out / name).write_bytes(b"image")
            frames.append({"image": name, "sha256": placements.digest(b"image")})
        self.assertTrue(self.run_review(frames, resume=True)["ok"])
        self.assertTrue(self.run_review([], resume=True)["ok"])
        self.assertEqual(self.bridge.place_layout.call_count, 2)
        (self.out / "after.png").write_bytes(b"changed")
        self.assertTrue(self.run_review(frames, resume=True)["ok"])
        self.assertEqual(self.bridge.place_layout.call_count, 3)

    def test_reset_failure_keeps_receipt(self):
        self.bridge.reset_layout.side_effect = RuntimeError("lost connection")
        result = self.run_review([{}, {}])
        self.assertFalse(result["ok"] or result["restored"])
        self.assertEqual(result["pending"], self.receipt)
        self.active["instanceId"] = "other"
        with self.assertRaisesRegex(ValueError, "Different layout"):
            self.run_review([], resume=True)
        self.bridge.reset_layout.assert_called_once()

    def test_missing_reply_after_begin(self):
        def lost(folder, **kwargs):
            kwargs["staged"](self.receipt)
            self.active = {**self.receipt, "state": "placing"}
            raise RuntimeError("lost response")

        self.bridge.place_layout.side_effect = lost
        result = self.run_review([{}, {}])
        self.assertFalse(result["ok"])
        self.assertTrue(result["restored"])
        self.bridge.reset_layout.assert_called_once()

    def test_camera_must_match(self):
        frame = {
            "worldEye": self.camera["eye"],
            "yaw": -180,
            "pitch": 0,
            "fov": 70,
            "worldFov": 70,
            "cameraMode": "first",
            "observer": "id",
            "dimension": self.dim,
            "gameMode": "survival",
            "context": {"session": "demo"},
            "frame": 20,
            "terrain": {"review": {"ready": True, "rebuiltFrame": 12}},
        }
        world_review.confirm_frame(frame, self.camera, self.info)
        for bad in (
            {"cameraMode": "free"},
            {"worldFov": 77},
            {"worldEye": [48, 80, 5]},
            {"frame": 12},
            {"observer": "other"},
            {"pitch": 3},
        ):
            with self.assertRaises(ValueError):
                world_review.confirm_frame({**frame, **bad}, self.camera, self.info)

    def test_refuse_old_server_and_wrong_context(self):
        self.bridge.call.side_effect = None
        self.bridge.call.return_value = {"capabilities": {"layout": {"installed": True}}}
        with self.assertRaisesRegex(client.BridgeError, "guarded"):
            layout.start(self.bridge, self.src / "layout", changes=self.doc["changes"], seed=7)
        self.bridge.meta = {
            "session": "demo",
            "seed": 7,
            "profile": "minimal",
            "reopen": True,
            "extended": True,
        }
        with self.assertRaisesRegex(ValueError, "fresh"):
            world_review.binding(self.bridge, self.info, "demo", 7, {}, None)
        with self.assertRaisesRegex(ValueError, "session"):
            world_review.binding(self.bridge, self.info, "other", 7, {}, None)
        with self.assertRaisesRegex(ValueError, "overlaps"):
            world_review.check_position({**self.status, "blockOrigin": self.info["origin"]}, self.info)

    def test_input_contract(self):
        operations.check_fields("settings", {"autoJump": False})
        operations.check_fields(
            "layout",
            {
                "action": "check",
                "session": "demo",
                "dimension": self.dim,
                "seed": "7",
                "cells": [{"at": [48, 80, 0]}],
            },
        )
        with self.assertRaises(ValueError):
            operations.check_fields("settings", {"autoJump": 1})
        with self.assertRaises(ValueError):
            operations.check_fields("camera", {"mode": "first", "worldPos": [0, 0, 0]})
