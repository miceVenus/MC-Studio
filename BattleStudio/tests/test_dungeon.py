import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from battlestudio.cli import run

from battlestudio import dungeon


class Dungeon(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        plan = {"dimension": "test:realm", "steps": [{"wait": 1}]}
        doc = {
            "name": "</script><script>alert(1)</script>",
            "ok": True,
            "format": "gamebridge.result/1",
            "steps": [{"index": 0, "action": "wait", "ok": True}],
            "checks": [],
            "images": [],
            "sessions": [{"session": "a"}],
            "traces": ["events-1.jsonl"],
        }
        row = {
            "seq": 1,
            "traceId": "t",
            "session": "a",
            "tick": 1,
            "event": "begin",
            "dimension": "test:realm",
            "actor": "",
            "data": {},
        }
        for name, data in (
            ("plan.json", plan),
            ("results.json", doc),
            ("events-1.jsonl", row),
        ):
            (self.root / name).write_text(json.dumps(data) + "\n", "utf8")
        self.seal()

    def seal(self):
        hashes = {
            p.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in self.root.iterdir()
            if p.name != "hashes.json"
        }
        (self.root / "hashes.json").write_text(json.dumps(hashes))

    def test_report_and_replay(self):
        self.assertTrue(run(["audit", str(self.root)])["intact"])
        result = run(["report", str(self.root)])
        self.assertNotIn("<script>alert(1)", Path(result["report"]).read_text("utf8"))
        current = self.root / "current.yaml"
        current.write_text("dimension: test:realm\nsteps: [{wait: 2}]")
        self.assertEqual(
            dungeon.replay_check(self.root, current)[0]["mismatches"], ["plan"]
        )
        self.assertTrue(
            run(["audit", str(self.root), "--compare", str(self.root)])["ok"]
        )

    def test_corrupt(self):
        (self.root / "plan.json").write_bytes(b"{}")
        with self.assertRaisesRegex(ValueError, "changed"):
            dungeon.audit(self.root)

    def test_discontinuity(self):
        f = self.root / "events-1.jsonl"
        f.write_text(f.read_text() * 2)
        self.seal()
        with self.assertRaisesRegex(ValueError, "Discontinuous"):
            dungeon.audit(self.root)

    def test_no_reset(self):
        root = Path(__file__).parents[1] / "scenarios"
        self.assertFalse(
            run(["check", str(root / "existing_cow.yaml")])["rebuildsTerrain"]
        )
        self.assertTrue(
            run(["check", str(root / "arrow_dodge.yaml")])["rebuildsTerrain"]
        )
