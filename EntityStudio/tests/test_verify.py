"""Probe timeline, output atomicity and demo version checks without a game process."""

import json
import runpy
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from entitystudio.cli import command
from entitystudio.schema import read
from entitystudio.verify import verify, verify_all

PROJECT = Path(__file__).resolve().parents[1]


class VerifyStage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = read(PROJECT / "entities/crystal_crab.json")

    def test_clock_mapping_and_unknown_stage(self):
        b = Mock()
        b.call.side_effect = [{"frozen": True}, {"revision": "stale"}]
        with self.assertRaisesRegex(ValueError, "revision"):
            verify(self.data, b, "crab", "slam", [12], stage=2)
        self.assertEqual(b.call.call_args.kwargs["tick"], 16)
        with self.assertRaisesRegex(ValueError, "second stage"):
            verify(self.data, b, "crab", "idle", stage=2)
        self.assertEqual(b.call.call_count, 2)

    def test_detects_clock_change(self):
        b = Mock()
        b.call.side_effect = [
            {"frozen": True, "gameTime": 1},
            {"frozen": True, "gameTime": 2},
        ]
        with (
            patch("entitystudio.verify.verify") as probe,
            self.assertRaisesRegex(ValueError, "clock changed"),
        ):
            verify_all(self.data, b, "crab")
        self.assertEqual(probe.call_count, len(self.data["clips"]) + 1)
        self.assertEqual(probe.call_args.kwargs["stage"], 2)

    def test_cli_preserves_last_success_on_probe_mismatch(self):
        with (
            TemporaryDirectory() as tmp,
            patch("entitystudio.review_cli._client"),
            patch("entitystudio.verify.verify_all") as probe,
        ):
            path = Path(tmp) / "last.json"
            args = [
                "verify",
                "crystal_crab",
                "--actor",
                "crab",
                "--all-clips",
                "--out",
                str(path),
            ]
            probe.return_value = {"ok": True, "frames": 191}
            self.assertEqual(command(args), probe.return_value)
            last = path.read_bytes()
            probe.return_value = {"ok": False, "frames": 0}
            self.assertFalse(command(args)["ok"])
            self.assertEqual(path.read_bytes(), last)
            with self.assertRaisesRegex(ValueError, "all-clips"):
                command([*args, "--clip", "slam"])

    def test_stale_jar_rejected_even_for_unchanged_assets(self):
        audit = runpy.run_path(str(PROJECT / "examples/package_crab.py"))["audit"]
        with TemporaryDirectory() as temp:
            folder = Path(temp)
            (folder / "results.json").write_text(
                json.dumps({"session": "live"}), "utf8"
            )
            env = {"session": "live", "mods": {"entitystudio-0.1.0.jar": "old"}}
            (folder / "environment.json").write_text(json.dumps(env), "utf8")
            with self.assertRaisesRegex(
                ValueError, "expected EntityStudio SHA-256 new, got old"
            ):
                audit([folder], "unchanged", "new")
