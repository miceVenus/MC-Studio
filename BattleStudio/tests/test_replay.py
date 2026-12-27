from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from battlestudio import audit, replay, runner, spec

ROOT = Path(__file__).resolve().parents[1]


class Archive(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.output = self.root / "run"
        self.output.mkdir()
        env = {
            "profile": "minimal",
            "seed": 9007199254740993,
            "seedText": "9007199254740993",
            "minecraft": "1.21.1",
            "loader": "21.1.268",
            "dimension": "minecraft:overworld",
        }
        mods = self.root / "mods"
        mods.mkdir()
        self.jar = mods / "fixture.jar"
        with ZipFile(self.jar, "w") as z:
            z.writestr(
                "META-INF/neoforge.mods.toml",
                '[[mods]]\nmodId="fixture"\nversion="1.0"',
            )
        self.client = SimpleNamespace(
            meta={
                "mods": {self.jar.name: replay.sha(self.jar.read_bytes())},
                "width": 1280,
                "height": 720,
            },
            run=self.root,
            call=lambda op: env,
        )
        self.suite = {
            "format": "battlestudio/1",
            "id": "example",
            "title": "test",
            "fixtures": {
                "area": [
                    {
                        "op": "paste",
                        "template": "altar.nbt",
                        "markers": "altar.markers.json",
                        "pos": [0, 0, 0],
                    }
                ]
            },
            "cases": [
                {
                    "id": "A",
                    "title": "case",
                    "ticks": 1,
                    "setup": ["area"],
                    "expect": [{"event": "damage", "count": 0}],
                }
            ],
        }
        self.source = self.root / "test.json"
        self.source.write_text(json.dumps(self.suite), "utf8")
        for name in ("altar.nbt", "altar.markers.json"):
            (self.root / name).write_bytes((ROOT / "scenarios" / name).read_bytes())
        self.doc, _ = replay.archive(
            self.source,
            spec.expand(self.source),
            self.output,
            self.client,
            env,
            ["A"],
            1,
            [],
        )
        self.archive = self.output / "replay"

    def test_indirect(self):
        self.assertEqual(self.doc["environment"]["seed"], "9007199254740993")
        self.assertTrue(
            replay.check(self.output, client=self.client, current=self.source)["ok"]
        )
        self.assertEqual(
            [a["path"] for a in self.doc["dependencies"]],
            ["original.json", "suite.json", "altar.markers.json", "altar.nbt"],
        )
        self.assertEqual(
            self.doc["catalog"]["mods"]["fixture.jar"][0]["version"], "1.0"
        )
        (self.root / "altar.markers.json").write_bytes(b"old")
        self.assertEqual(
            replay.check(self.output, current=self.source)["changes"][0]["path"],
            "current/altar.markers.json",
        )
        self.assertTrue(replay.check(self.archive)["ok"])

    def test_changes_detected_before_run(self):
        (self.archive / "altar.nbt").write_bytes(b"stale fixture")
        self.jar.write_bytes(b"stale runtime")
        diff = replay.check(self.output, client=self.client)
        self.assertEqual(
            {r["path"] for r in diff["changes"]}, {"mods/fixture.jar", "altar.nbt"}
        )
        row = self.doc["dependencies"][0]
        row["revision"] = "anything"
        (self.archive / "manifest.json").write_bytes(replay.canonical(self.doc))
        self.assertEqual(
            replay.check(self.output)["changes"][0]["path"], "manifest.json.revision"
        )

    def test_paths_and_points(self):
        for name in ("..", "../escape.nbt", "C:/outside", "/etc", "a\\b"):
            with self.assertRaises(ValueError):
                replay.local_path(self.archive, name)
        ctx = {"result": {"anchor": [0, 1, -4]}}
        self.assertEqual(
            spec.resolve({"$point": "$result.anchor", "offset": [3, 1, 2]}, ctx),
            [3, 2, -2],
        )
        with self.assertRaises(ValueError):
            spec.resolve({"$point": "$result.anchor", "offset": [1, False, 0]}, ctx)

    def test_seal(self):
        runner.save(self.output / "environment.json", self.doc["environment"])
        result = {
            "id": "A",
            "verdict": "passed",
            "metrics": {"hpLost": {}, "impacts": 0, "hits": 0},
            "ticks": 1,
            "checks": [{"ok": True}],
            "frames": [{"file": "t0000.png"}],
        }
        (self.output / "A").mkdir()
        img = self.output / "A/t0000.png"
        img.write_bytes(b"bytes only")
        runner.save(self.output / "A/result.json", result)
        runner.save(
            self.output / "results.json",
            {
                "id": "example",
                "run": "run",
                "cases": [{**result, "folder": "A"}],
                "expected": 1,
                "verdict": "passed",
                "combatPassed": 1,
                "allVerified": True,
                "replayRevision": self.doc["revision"],
            },
        )
        audit.seal(self.output)
        self.assertTrue(audit.review(self.output)["ok"])
        with self.assertRaises(FileExistsError):
            audit.seal(self.output)
        img.write_bytes(b"different")
        self.assertEqual(audit.review(self.output)["errors"][0]["path"], "A/t0000.png")

    def test_restrict_live(self):
        doc = self.suite
        doc["cases"][0].update(ticks=12, frames=[3], presentation={"timing": "network"})
        self.source.write_text(json.dumps(doc), "utf8")
        with self.assertRaisesRegex(ValueError, "Intermediate"):
            spec.expand(self.source)
        doc["cases"][0]["frames"] = [12]
        self.source.write_text(json.dumps(doc), "utf8")
        self.assertEqual(spec.expand(self.source)["id"], doc["id"])


if __name__ == "__main__":
    unittest.main()
