"""End-to-end checks suitable for a checkout or a separately installed wheel."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


def run(*args, stdin="", code=0):
    result = subprocess.run(
        [sys.executable, "-B", "-m", "mcstudio", *map(str, args)],
        input=stdin,
        capture_output=True,
        encoding="utf-8",
        env={**os.environ, "PYTHONUTF8": "1"},
        timeout=80,
    )
    if result.returncode != code:
        raise AssertionError(f"{args!r} returned {result.returncode}: {result.stderr} {result.stdout[:300]}")
    return result.stdout


def rpc(root, requests, *flags):
    lines = ["{", json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"})]
    for i, (method, params) in enumerate(requests):
        lines.append(json.dumps({"id": i, "jsonrpc": "2.0", "method": method, "params": params}))
    output = run("mcp", "--root", root, *flags, stdin="\n".join(lines) + "\n")
    results = list(map(json.loads, output.splitlines()))
    assert results[0]["error"]["code"] == -32700
    assert [r["id"] for r in results[1:]] == list(range(len(requests)))
    return results[1:]


def call(name, **arguments):
    return "tools/call", {"name": name, "arguments": arguments}


class UnifiedStudio(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "螃蟹 lab"

    def test_list_and_doctor(self):
        names = {m["command"] for m in json.loads(run("list"))["modules"]}
        self.assertEqual(names, {"battle", "entity", "block", "bridge", "vfx", "world"})
        self.assertTrue(json.loads(run("doctor"))["ok"])

    def test_six_native_clis(self):
        run("init", self.root)
        for key, *args in (
            ("block", "guide"),
            ("entity", "validate", "crystal_crab", "--strict"),
            ("battle", "check"),
            ("bridge", "check", "GameBridge/examples/expedition.yaml"),
            ("vfx", "guide"),
            ("world", "guide"),
        ):
            with self.subTest(module=key):
                reply = json.loads(run("--root", self.root, key, *args))
                self.assertTrue(reply["ok"])
                self.assertIn("usage", run(key, "--help").lower())

    def test_no_workspace_overwrite(self):
        run("init", self.root)
        path = self.root / "EntityStudio/entities/crystal_crab.json"
        path.write_bytes(b"keep me")
        run("init", self.root, code=2)
        run("demo", self.root, code=2)
        self.assertEqual(path.read_bytes(), b"keep me")

    def test_six_mcp_modules(self):
        run("init", self.root)
        first, catalog, *answers = rpc(
            self.root,
            [
                ("initialize", {"protocolVersion": "2025-03-26"}),
                ("tools/list", {}),
                call("list_scenes"),
                call("studio_guide"),
                call("entity_check", id="crystal_crab"),
                call("battle_check", suite="crystal_crab"),
                call("world_guide"),
                call("vfx_guide"),
                call("vfx_init", output="VFXStudio/flower.json"),
                call("world_init", output="WorldStudio/map.json"),
            ],
        )
        self.assertEqual(first["result"]["protocolVersion"], "2025-03-26")
        names = [t["name"] for t in catalog["result"]["tools"]]
        self.assertEqual(len(names), len(set(names)))
        for reply in answers:
            self.assertFalse(reply["result"]["isError"], reply)
        self.assertTrue((self.root / "VFXStudio/flower.json").is_file())
        self.assertTrue((self.root / "WorldStudio/map.json").is_file())

    def test_selected_mcp_modules(self):
        self.root.mkdir()
        catalog, hidden, outside, ok = rpc(
            self.root,
            [
                ("tools/list", {}),
                call("lab_status"),
                call("vfx_init", output="../escaped.json"),
                ("ping", {}),
            ],
            "--modules",
            "vfx",
            "world",
        )
        prefixes = {t["name"].split("_")[0] for t in catalog["result"]["tools"]}
        self.assertEqual(prefixes, {"vfx", "world"})
        self.assertEqual(hidden["error"]["code"], -32602)
        self.assertTrue(outside["result"]["isError"])
        self.assertFalse((self.root.parent / "escaped.json").exists())
        self.assertEqual(ok["result"], {})

    def test_bridge_only(self):
        run("init", self.root)
        guide, hidden = rpc(
            self.root, [call("studio_guide"), call("entity_check", id="crystal_crab")], "--modules", "bridge"
        )
        info = json.loads(guide["result"]["content"][0]["text"])
        self.assertEqual(info["entities"], [])
        self.assertEqual(info["suites"], [])
        self.assertEqual(hidden["error"]["code"], -32602)

    def test_runtime_templates(self):
        run("init", self.root)
        run(
            "--root",
            self.root,
            "entity",
            "export-runtime",
            "crystal_crab",
            "--namespace",
            "reef",
            "--package",
            "dev.reef",
            "--mode",
            "standalone",
            "--out",
            "player",
        )
        player = self.root / "player"
        self.assertTrue((player / "gradle/wrapper/gradle-wrapper.jar").is_file())
        self.assertTrue((player / "src/main/java/dev/reef/StudioMob.java").is_file())
        self.assertTrue((player / "src/main/resources/META-INF/neoforge.mods.toml").is_file())
        self.assertTrue((player / "src/main/resources/META-INF/LICENSE-EntityStudio.txt").is_file())

    def test_offline_demo(self):
        report = json.loads(run("demo", self.root))
        self.assertTrue(report["ok"])
        self.assertEqual(report["combat"]["warningTick"], 16)
        self.assertEqual(report["combat"]["damageTick"], 24)
        self.assertEqual(len(report["combat"]["effectIds"]), 6)
        for backend in ("vfx1", "photon"):
            self.assertTrue((self.root / report["combat"][backend]).is_file())
        self.assertEqual(report["arena"]["evidence"], "synthetic")
        self.assertEqual(report["arena"]["placementVerdict"], "unknown")
        self.assertEqual(report["experiment"]["steps"], 48)
        self.assertTrue((self.root / report["arena"]["preview"]).is_file())
        (scenes,) = rpc(self.root, [call("list_scenes")])
        self.assertIn("demo:arena", scenes["result"]["content"][0]["text"])
        self.assertTrue((self.root / "out/flow/streams.json").is_file())
        self.assertNotIn(str(self.root), (self.root / "report.json").read_text(encoding="utf8"))
