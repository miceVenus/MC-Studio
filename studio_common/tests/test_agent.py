"""Public agent-facing API, JSON commands, optimistic edits, history, local MCP."""

from __future__ import annotations

import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import VFXStudio as FX
import WorldStudio as WS
from studio_common import mcp
from studio_common.cli import dispatch
from studio_common.project import StudioError, loads, read, staged_directory

ROOT = Path(__file__).resolve().parents[2]


class Agent(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.file = self.root / "effect.json"

    def fx(self, verb, **kwargs):
        reply = mcp.call(FX.Project, self.root, "vfx_" + verb, kwargs)
        return json.loads(reply["content"][0]["text"])

    def test_edit_conflict_and_undo(self):
        first = self.fx("init", output="effect.json", options={"preset": "garden", "seed": "771"})
        editor = FX.Project(self.file)
        old = self.file.read_bytes()
        delta = {"tracks.vines.count": 8, "/tracks/pollen/life": 18}
        trial = self.fx("patch", source="effect.json", changes=delta)
        self.assertTrue(trial["dry_run"])
        self.assertEqual(self.file.read_bytes(), old)
        with self.assertRaises(StudioError):
            editor.patch(delta)
        second = editor.patch(delta, expect=first["revision"][:9])
        self.assertEqual(second["revision"], trial["revision"])
        self.assertEqual(self.fx("read", source="effect.json", track="vines")["track"]["count"], 8)
        with self.assertRaisesRegex(StudioError, "changed on disk"):
            editor.patch({"tracks.vines.count": 9}, expect=first["revision"])
        with self.assertRaisesRegex(StudioError, "conflict"):
            FX.Project(self.file).patch(delta, expect=first["revision"])
        self.assertEqual(self.fx("history", source="effect.json")["revisions"], [first["revision"]])
        result = self.fx(
            "restore",
            source="effect.json",
            expect=second["revision"],
            revision=first["revision"][:8],
            dry_run=False,
        )
        self.assertEqual(result["revision"], first["revision"])
        self.assertEqual(self.file.read_bytes(), old)
        self.assertIn(second["revision"], self.fx("history", source="effect.json")["revisions"])

    def test_corrupt_history(self):
        first = self.fx("init", output="effect.json")["revision"]
        newer = FX.Project(self.file).patch({"duration": 71}, expect=first)["revision"]
        path = self.root / ".effect.json.history" / (first + ".json")
        path.write_text("{}", "utf8")
        with self.assertRaises(StudioError):
            FX.Project(self.file).restore(first, expect=newer)
        self.assertEqual(FX.Project(self.file).revision, newer)

    def test_shapes_and_bad_requests(self):
        self.fx("init", output="effect.json")
        original = self.file.read_bytes()
        for changes in (
            {"tracks.vines.count": 49},
            {"tracks.no_such_track.count": 1},
            {"tracks.ready.start": 42},
            {"tracks.vines.start": 51},
            {"tracks.spores.speed": [[0.4, 2], [0.4, 1]]},
            {"format": "vfx/2"},
            {"tracks.9.enabled": False},
            {"constructor": 0},
        ):
            with self.subTest(change=changes), self.assertRaises((ValueError, KeyError)):
                self.fx(
                    "patch",
                    source="effect.json",
                    changes=changes,
                    dry_run=False,
                    expect=FX.Project(self.file).revision,
                )
        self.assertEqual(self.file.read_bytes(), original)
        for bad in ('{"x":1,"x":2}', '{"x":NaN}', '{"x":1e450}'):
            with self.assertRaises(ValueError):
                loads(bad)
        for args in [
            {"source": "../game.json"},
            {"source": str(self.file)},
            {"source": "./"},
            {"source": "file.json:part"},
            {"source": "effect.json", "options": {"arbitrary": ""}},
            {"source": "effect.json", "options": {"tick": False}},
            {"source": "effect.json", "options": {"count": 200}},
            {"source": "effect.json", "options": {"tick": -1}},
        ]:
            with self.assertRaises(StudioError):
                self.fx("inspect", **args)
        with self.assertRaises(FileExistsError):
            self.fx("init", output="effect.json")

    def test_anchor_determinism(self):
        doc = FX.Project.example("sword")
        anchors = {"blade": {"position": [2, 3, 4], "basis": [[0, 0, 1], [0, 1, 0], [-1, 0, 0]]}}
        a = doc.inspect(tick=18, anchors=anchors, solo="sparks")
        b = doc.inspect(tick=18, anchors=anchors)
        self.assertEqual(a["tracks"][0], next(x for x in b["tracks"] if x["id"] == "sparks"))
        self.assertEqual(a["tracks"][0]["origin"], [2, 3, 4])
        self.assertEqual(a, doc.inspect(tick=18, anchors=anchors, solo="sparks"))
        with self.assertRaisesRegex(StudioError, "anchors.blade"):
            doc.inspect(tick=18, anchors={"blade": [1, 2]})
        self.assertEqual(FX.Project.example().markers(69, 70)[0]["event"], "combat_ready")
        self.assertEqual(FX.Project.example().markers(70, 90), [])

    def test_grid_review_preserves_probe(self):
        doc = WS.Project.example(seed="9007199254740993")
        doc.doc["bounds"]["size"] = 24
        g = WS.Project(doc.doc).grid()
        self.assertEqual(g["seed"], "9007199254740993")
        raw = WS.Project(g)
        with self.assertRaisesRegex(StudioError, "read-only"):
            raw.patch({"columns.0.1": 1}, dry_run=True)
        review = raw.review()
        with self.assertRaises(StudioError):
            review.patch({"grid.seed": "0"}, dry_run=True)
        with self.assertRaises(StudioError):
            review.patch({"scene.terrain.base": 5}, dry_run=True)
        after = self.root / "review.json"
        review.patch({"scene.environment.sky": "#525754", "view.mode": "map"}, output=after)
        self.assertEqual(WS.Project(after).grid(), g)
        self.assertEqual(WS.Project(after).analyze()["verdict"], "unobserved")
        with self.assertRaisesRegex(StudioError, "grid"):
            WS.Project(after).survey(count=1)

    def test_fixed_seed_survey(self):
        frozen = WS.Project.example().doc
        frozen["bounds"]["size"] = 24
        p = WS.Project(frozen)
        rows = p.survey(seeds=["-9223372036854775808", "9007199254740993", "9223372036854775807"])
        self.assertEqual(rows["summary"]["count"], 3)
        self.assertEqual(rows["rows"][1]["seed"], "9007199254740993")
        self.assertEqual(rows["summary"]["passed"] + len(rows["summary"]["replaySeeds"]), 3)
        for row in rows["rows"]:
            self.assertAlmostEqual(sum(row["biome"].values()), 1.0)

    def test_import_isolation(self):
        d = FX.Project.example()
        blob = d.doc
        copydoc = copy.deepcopy(blob)
        copydoc["name"] = "</script><script>alert('no')</script>"
        doc = FX.Project(copydoc)
        out = self.root / "build"
        report = doc.build(out)
        self.assertEqual(len(report["files"]), 3)
        self.assertNotIn(copydoc["name"], (out / "preview.html").read_text("utf8"))
        self.assertEqual(read(out / "source.vfx.json"), copydoc)
        with self.assertRaises(FileExistsError):
            doc.build(out)

    def test_build_can_retry_after_preview_failure(self):
        project = FX.Project.example()
        out = self.root / "exports" / "effect"
        with patch("studio_common.project.inline_html", side_effect=OSError("preview failed")):
            with self.assertRaisesRegex(OSError, "preview failed"):
                project.build(out)
        self.assertEqual(list(out.parent.iterdir()), [])
        result = project.build(out)
        self.assertEqual(result["directory"], str(out))
        self.assertEqual(read(out / "manifest.json")["revision"], project.revision)

    def test_export_preserves_directory_created_during_build(self):
        out = self.root / "taken"
        with self.assertRaises(FileExistsError):
            with staged_directory(out) as folder:
                (folder / "partial").touch()
                self.assertFalse(out.exists())
                out.mkdir()
        self.assertEqual(list(self.root.iterdir()), [out])
        self.assertEqual(list(out.iterdir()), [])

    def test_rpc_recovers_after_bad_input(self):
        data = (
            b"\xff\n"
            b'{"jsonrpc":"2.0","method":"notifications/initialized"}\n'
            b'{"jsonrpc":"2.0","id":1,"method":"initialize"}\n'
            b'{"jsonrpc":"2.0","id":2,"method":"ping","params":[]}\n'
            b'{"jsonrpc":"2.0","id":3,"method":"ping"}\n'
        )
        for studio in ("VFXStudio", "WorldStudio", "mcstudio"):
            with self.subTest(studio=studio):
                cmd = [sys.executable, "-B", "-m", studio, "mcp", "--root", str(self.root)]
                if studio == "mcstudio":
                    cmd.extend(["--modules", "vfx", "world"])
                proc = subprocess.run(cmd, cwd=ROOT, input=data, capture_output=True, check=True, timeout=20)
                bad, init, params, ping = map(json.loads, proc.stdout.splitlines())
                self.assertIsNone(bad["id"])
                self.assertEqual(bad["error"]["code"], -32700)
                self.assertEqual(init["result"]["serverInfo"]["name"], studio.lower())
                self.assertEqual(params["error"]["code"], -32602)
                self.assertEqual(ping, {"jsonrpc": "2.0", "id": 3, "result": {}})

    def test_rpc_discards_one_oversized_line(self):
        # Below the character limit but above the byte limit, with another full request after it.
        label = "蟹" * (8 * 1024 * 1024 // 3)
        oversized = json.dumps({"jsonrpc": "2.0", "method": "ping", "id": label}, ensure_ascii=False)
        proc = subprocess.run(
            [sys.executable, "-B", "-m", "WorldStudio", "mcp", "--root", str(self.root)],
            cwd=ROOT,
            input=oversized.encode() + b'\n{"jsonrpc":"2.0","id":4,"method":"ping"}\n',
            capture_output=True,
            check=True,
            timeout=20,
        )
        error, ping = map(json.loads, proc.stdout.splitlines())
        self.assertEqual(error["error"]["code"], -32700)
        self.assertEqual(ping, {"jsonrpc": "2.0", "id": 4, "result": {}})

    def test_rpc_roundtrip(self):
        for studio, prefix in [("VFXStudio", "vfx"), ("WorldStudio", "world")]:
            methods = [
                ("initialize", {"protocolVersion": "2025-06-18"}),
                ("tools/list", {}),
                ("tools/call", {"name": prefix + "_init", "arguments": {"output": prefix + ".json"}}),
                ("tools/call", {"name": prefix + "_validate", "arguments": {"source": prefix + ".json"}}),
                ("tools/call", {"name": prefix + "_validate", "arguments": {"source": "../bad.json"}}),
                ("ping", {}),
            ]
            lines = [
                json.dumps({"jsonrpc": "2.0", "id": n, "method": name, "params": args})
                for n, (name, args) in enumerate(methods)
            ]
            lines.insert(1, '{"jsonrpc":"2.0","method":"notifications/initialized"}')
            p = subprocess.run(
                [sys.executable, "-B", "-m", studio, "mcp", "--root", str(self.root)],
                cwd=ROOT,
                text=True,
                encoding="utf8",
                input="\n".join(lines) + "\n",
                capture_output=True,
                check=True,
                timeout=45,
            )
            results = [json.loads(line)["result"] for line in p.stdout.splitlines()]
            self.assertEqual(len(results), 6)
            self.assertEqual(results[0]["protocolVersion"], "2025-06-18")
            self.assertTrue(len(results[1]["tools"]) >= 20)
            self.assertFalse(results[2]["isError"])
            self.assertFalse(results[3]["isError"])
            self.assertTrue(results[4]["isError"])
            self.assertEqual(results[5], {})

    def test_request(self):
        for studio in (WS.Project, FX.Project):
            doc = dispatch(studio, {"action": "init", "options": {"seed": "-12"}})
            self.assertEqual(doc["seed"], "-12")
            for invalid in (
                {"action": "command"},
                {"action": "init", "options": {"ignore": 1}},
                {"action": "init", "unknown": 5},
                {"action": "validate"},
            ):
                with self.assertRaises(StudioError):
                    dispatch(studio, invalid)
