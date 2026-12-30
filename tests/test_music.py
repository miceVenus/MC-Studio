"""MusicStudio integration tests. No private recordings, plugins or network access."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

from mcstudio import guide
from mcstudio.mcp import Server
from MusicStudio import api, engine
from studio_common.project import read, save
from studio_common.tool_help import argument_error


class Music(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name, "工作区 08").resolve()
        self.root.mkdir()

    def call(self, action, **args):
        return api.run(self.root, "music_" + action, args)

    def test_tools_guide_and_module_filters(self):
        server = Server(self.root, "lab", ["music", "combat"], include_guide=True)
        names = {name for name in server.routes if name.startswith("music_")}
        self.assertEqual(names, set(api.EXAMPLES))
        self.assertIn("combat_sample", server.routes)
        for name in names:
            info = guide.lookup(server, name)
            self.assertEqual(info["module"], "music")
            self.assertIsNone(argument_error(name, info["inputSchema"], info["example"]))
        req = {
            "id": 1,
            "jsonrpc": "2.0",
            "method": "tools/call",
            "params": {"name": "music_render", "arguments": {"source": "demo", "tail": -1}},
        }
        bad = server.receive(req)["result"]
        self.assertTrue(bad["isError"])
        self.assertEqual(bad["structuredContent"]["error"]["example"], api.EXAMPLES["music_render"])
        hidden = Server(self.root, "lab", ["combat"])
        self.assertEqual(hidden.receive(req)["error"]["code"], -32602)
        self.assertFalse(guide.lookup(hidden, "music")["ok"])
        self.assertFalse(list(self.root.iterdir()))

    def test_real_stdio_and_cli_without_backend(self):
        env = dict(os.environ, PYTHONUTF8="1", MCSTUDIO_MUSER=str(self.root / "missing.exe"))
        program = [sys.executable, "-B", "-m", "mcstudio", "--root", str(self.root)]
        calls = [
            ("music_new", {"output": "cue", "tempo": 75}),
            ("music_validate", {"source": "cue"}),
            ("music_inspect", {"source": "cue", "full": True}),
            ("music_render", {"source": "cue", "exe": "arbitrary"}),
            ("music_new", {"output": "cue"}),
        ]
        payload = "".join(
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": i,
                    "method": "tools/call",
                    "params": {"name": name, "arguments": args},
                }
            )
            + "\n"
            for i, (name, args) in enumerate(calls)
        )
        out = subprocess.check_output(
            [*program, "mcp", "--modules", "music"], env=env, input=payload, encoding="utf-8", timeout=25
        )
        results = [json.loads(line)["result"]["structuredContent"] for line in out.splitlines()]
        self.assertEqual([r["ok"] for r in results], [True, False, True, False, False])
        self.assertIn("MCSTUDIO_MUSER", results[1]["error"]["message"])
        self.assertEqual(results[2]["document"]["tempo"], 75)
        self.assertEqual(results[3]["error"]["code"], "invalid_arguments")
        cli = subprocess.check_output([*program, "music", "inspect", "cue", "--full"], env=env, timeout=25)
        self.assertEqual(json.loads(cli), results[2])

    def test_utf8_pipes_under_a_legacy_console_encoding(self):
        env = dict(os.environ, PYTHONIOENCODING="cp1252")
        program = [sys.executable, "-B", "-m", "mcstudio", "--root", str(self.root), "music"]
        title = "夜雨"
        out = subprocess.check_output([*program, "new", title], env=env, timeout=25)
        self.assertEqual(json.loads(out.decode("utf-8"))["name"], title)
        if engine.find_muser():
            document = engine.starter("雨后的庄园", 80)
            out = subprocess.check_output(
                [*program, "write", "version", "--document", "-"],
                input=json.dumps(document, ensure_ascii=False).encode("utf-8"),
                env=env,
                timeout=25,
            )
            self.assertEqual(json.loads(out.decode("utf-8"))["name"], document["name"])

    def test_confinement_and_no_overwrite(self):
        self.assertTrue(self.call("new", output="cue")["ok"])
        for out in ("../out.muser.json", "D:/out.muser.json", "/root.muser.json", "file.exe.json"):
            self.assertFalse(self.call("new", output=out)["ok"])
        keep = self.root / "keep.wav"
        keep.write_bytes(b"original")
        with patch.object(engine, "muser") as run:
            for out in ("keep.wav", "bad.exe", "../outside.wav"):
                self.assertFalse(self.call("render", source="cue", output=out)["ok"])
            self.assertFalse(self.call("preview", source="cue", reference="../bad.muser.json")["ok"])
            self.assertFalse(self.call("export", source="cue", event="test:../outside")["ok"])
            self.assertFalse(self.call("export", source="cue", event="test:con")["ok"])
            self.assertFalse(self.call("catalog", kind="effects", item="--help")["ok"])
            run.assert_not_called()
        self.assertEqual(keep.read_bytes(), b"original")

    def test_audio_paths_and_plugin_rejection(self):
        file = self.root / "mix/take.muser.json"
        doc = engine.starter("studio", 60)
        effects = [{"type": "plugin", "path": "foreign.dll"}]
        with patch.object(engine, "muser") as run:
            for name in ("../../secret.wav", "/tmp/secret.wav", "~/secret.wav", "missing.wav", "C:/clip.wav"):
                doc["tracks"] = [{"instrument": "audio", "clips": [{"audio": {"file": name}}]}]
                self.assertFalse(self.call("write", document=doc, output="mix/take.muser.json")["ok"])
            doc["tracks"] = [{"instrument": "plugin:foo.dll"}]
            self.assertFalse(self.call("write", document=doc, output="mix/take.muser.json")["ok"])
            doc = engine.starter("studio", 60)
            doc["buses"] = [{"name": "bus", "effects": effects}]
            self.assertFalse(self.call("write", document=doc, output="mix/take.muser.json")["ok"])
            run.assert_not_called()
        self.assertFalse(file.exists())

    def test_staging_failures_leave_no_output(self):
        self.call("new", output="cue")
        with patch.object(engine, "muser", side_effect=RuntimeError("muser failure")):
            self.assertFalse(self.call("write", document=engine.starter("test", 80), output="draft")["ok"])
            for action in ("preview", "export", "render"):
                self.assertFalse(self.call(action, source="cue")["ok"])
        self.assertEqual([f.name for f in self.root.rglob("*") if f.is_file()], ["cue.muser.json"])
        self.assertFalse(list((self.root / "out/music").iterdir()))

    def test_offline_export_with_an_audio_stub(self):
        cue = engine.starter("</button><script>bad()</script>", 60)
        cue["tracks"] = [
            {
                "name": "clip",
                "instrument": "audio",
                "clips": [{"start": 0, "length": 1, "audio": {"file": "sample.wav"}}],
            }
        ]
        save(self.root / "MusicStudio/cue.muser.json", cue)

        def silent(path, frames):
            with wave.open(str(path), "wb") as stream:
                stream.setparams((2, 2, 48000, frames, "NONE", ""))
                stream.writeframes(bytes(frames * 4))

        def stub(action, source, *flags):
            self.assertEqual(action, "render")
            self.assertEqual(source, self.root / "MusicStudio/cue.muser.json")
            silent(flags[flags.index("-o") + 1], 48001)

        silent(self.root / "MusicStudio/sample.wav", 48000)
        with patch.object(engine, "muser", side_effect=stub):
            result = self.call("export", source="cue", event="test:house")
            self.assertTrue(result["ok"], result)
            folder = self.root / result["output"]
            self.assertEqual(result["frames"], 48000)
            sound = read(folder / result["manifest"])["house"]["sounds"][0]
            self.assertEqual(sound, {"name": "test:music/house", "stream": True})
            self.assertIn(b"vorbis", (folder / result["sound"]).read_bytes()[:100])
            self.assertFalse(self.call("export", source="cue", event="test:house")["ok"])
            preview = self.call("preview", source="cue", reference="cue")
            content = (self.root / preview["output"]).read_text(encoding="utf-8")
            self.assertEqual(content.count("data:audio/flac;base64,"), 2)
            self.assertNotIn("<script>bad()", content)
            self.assertIn("&lt;script&gt;", content)

    @unittest.skipUnless(engine.find_muser(), "Optional muser binary is not installed")
    def test_native_engine(self):
        self.assertTrue(self.call("doctor")["ok"])
        self.assertIn("reverb", self.call("catalog", kind="effects")["names"])
        self.assertTrue(self.call("new", output="cue")["ok"])
        doc = self.call("inspect", source="cue", full=True)["document"]
        doc["tempo"] = 120
        result = self.call("write", output="new.muser.json", document=doc)
        self.assertTrue(result["ok"], result)
        self.assertEqual(read(self.root / "MusicStudio/cue.muser.json")["tempo"], 90)
        for action in ("validate", "mix_report", "analyze", "render"):
            result = self.call(action, source="new.muser.json")
            self.assertTrue(result["ok"], result)
        self.assertAlmostEqual(result["seconds"], 2, places=3)
        with wave.open(str(self.root / result["output"])) as stream:
            self.assertNotEqual(set(stream.readframes(stream.getnframes())), {0})
