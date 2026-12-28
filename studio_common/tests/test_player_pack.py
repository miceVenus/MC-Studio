"""Named VFX exports through the public CLI, MCP tool and Python authoring API."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from studio_common import mcp
from studio_common.project import StudioError, read, save, sha
from VFXStudio import Project, player


def scene(name, duration=8):
    return {
        "format": "vfx/1",
        "id": f"demo:spells/{name}",
        "name": name,
        "duration": duration,
        "seed": "7",
        "anchors": [{"id": name, "position": [0, 1, 0]}],
        "camera": {"target": [0, 1, 0], "distance": 8, "yaw": 0, "pitch": 15, "fov": 42},
        "tracks": [
            dict(kind="ring", id=name, name=name, bind=name, start=0, end=duration, count=10, radius=2),
            dict(kind="event", id="hit", name="Hit", start=4, end=4, event=name),
        ],
    }


class PlayerPack(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()

    def test_mcp_manifest_defaults_overrides_and_files(self):
        save(self.root / "input/left.json", scene("left"))
        manifest = {
            "format": "vfx-player-pack/1",
            "default": "b",
            "clips": [
                {"key": "a", "source": "left.json", "sync_track": "hit", "event_ticks": 2, "substeps": 3},
                {"key": "b", "source": scene("right", 12)},
            ],
        }
        save(self.root / "input/clips.json", manifest)
        opts = {"substeps": 1, "event_ticks": 6, "entitystudio": True, "package": "demo.fx"}
        args = dict(source="input/clips.json", output="mod", options=opts)
        result = json.loads(mcp.call(Project, self.root, "vfx_player", args)["content"][0]["text"])
        self.assertEqual((result["default"], result["clips"]), ("b", ["a", "b"]))
        mod = self.root / "mod"
        report = read(mod / "player.json")
        a, b = report["clips"]
        self.assertEqual((a["substeps"], b["substeps"]), (3, 1))
        self.assertEqual([a["timing"]["end"], b["timing"]["end"]], [4, 6])
        self.assertEqual(a["timing"]["markers"][0]["eventTick"], 2)
        self.assertEqual((report["id"], result["timing"]), (b["id"], b["timing"]))
        self.assertEqual(a["asset"], "/assets/demo/vfx/spells/left.vfxclip")
        for path, digest in report["files"].items():
            self.assertEqual(sha((mod / path).read_bytes()), digest)
        for name in ("VfxPlayer.java", "VfxCatalog.java", "EntitySockets.java"):
            self.assertEqual(len(list(mod.rglob(name))), 1)
            self.assertNotIn("__", (mod / "src/main/java/demo/fx" / name).read_text("utf8"))
        self.assertIn("4 → 2", (mod / "README.md").read_text("utf8"))
        with self.assertRaises(FileExistsError):
            player.build(self.root / "input/clips.json", mod)

    def test_cli_inline_catalog_matches_script_and_independent_bakes(self):
        scenes = {"one": scene("left"), "two": scene("right", 12)}
        save(self.root / "catalog.json", scenes)
        cli, script = self.root / "cli", self.root / "script"
        subprocess.run(
            [sys.executable, "-m", "VFXStudio", "player", self.root / "catalog.json", "-o", cli],
            check=True,
            capture_output=True,
            timeout=60,
        )
        save(self.root / "right.json", scenes["two"])
        pairs = [("one", Project(scenes["one"])), ("two", self.root / "right.json")]
        player.build_many(iter(pairs), script)
        report = read(script / "player.json")
        self.assertEqual(report, read(cli / "player.json"))
        self.assertEqual(report["default"], "one")
        for item in report["clips"]:
            raw = self.root / (item["key"] + ".vfxclip")
            Project(scenes[item["key"]]).bake(raw, substeps=2)
            self.assertEqual(raw.read_bytes(), (cli / ("src/main/resources" + item["asset"])).read_bytes())

    def test_reject_invalid_clips_without_publishing(self):
        left, right = scene("left"), scene("right")
        out = self.root / "invalid"
        for pairs in ([], [("a", left), ("a", right)], [("a", left), ("b", left)], [("../x", left)]):
            with self.subTest(keys=[p[0] for p in pairs]), self.assertRaises(StudioError):
                player.build_many(pairs, out)
            self.assertFalse(out.exists())
        with self.assertRaises(StudioError):
            player.build_many({"a": left}, out, default="missing")
        for invalid in ({"sync_track": "absent"}, {"event_ticks": 0}, {"substeps": 1.5}):
            rows = [{"key": "a", "source": left}, {"key": "b", "source": right, **invalid}]
            with self.subTest(invalid=invalid), self.assertRaisesRegex(StudioError, "Clip b"):
                player.build({"format": "vfx-player-pack/1", "clips": rows}, out)
            self.assertFalse(out.exists())
        self.assertEqual(list(self.root.iterdir()), [])

    def test_manifest_cannot_escape_its_directory(self):
        save(self.root / "outside.json", scene("left"))
        row = {"key": "a", "source": "../outside.json"}
        manifest = self.root / "input/clips.json"
        save(manifest, {"format": "vfx-player-pack/1", "clips": [row]})
        with self.assertRaises(StudioError):
            player.build(manifest, self.root / "invalid")
        self.assertFalse((self.root / "invalid").exists())
