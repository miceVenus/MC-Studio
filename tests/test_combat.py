"""Cross-module contract and seek tests. No game, Node, desktop or project plug-in required."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mcstudio import combat
from mcstudio.guide import lookup
from mcstudio.mcp import Server
from mcstudio.workspace import configure, create
from studio_common.project import read, save


class Combat(unittest.TestCase):
    def setUp(self):
        configure()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = create(Path(tmp.name) / "lab")
        self.path = self.root / combat.SAMPLE

    def request(self, action, *, ok=True, adapters=None, **options):
        options.setdefault("source", combat.SAMPLE)
        result = combat.run(self.root, "combat_" + action, options, adapters=adapters)
        self.assertEqual(result["ok"], ok, str(result)[:450])
        json.dumps(result, allow_nan=False)
        return result if ok else result["error"]

    def test_retime_and_immutable_export(self):
        before = self.path.read_bytes()
        edit = {"event": "fire", "tick": 100}
        dry = self.request("retime", **edit)
        self.assertTrue(dry["dryRun"])
        self.assertEqual(set(dry["changes"]), {"fire", "lance", "reset", "end", "clear"})
        out = "later.json"
        self.assertEqual(
            self.request("retime", ok=False, output=out, expect="old", **edit)["code"], "revision_conflict"
        )
        self.assertFalse((self.root / out).exists())
        saved = self.request("retime", output=out, expect=dry["before"], **edit)
        self.assertEqual(dry["revision"], saved["revision"])
        schedule = self.request("export", source=out)
        self.assertEqual(schedule["events"]["stunned"], 138)
        self.assertEqual(schedule["events"]["reset"], 113)
        tracks = {r["id"]: (r["startTick"], r["endTick"]) for r in schedule["tracks"]}
        self.assertEqual(tracks["warning"], (74, 100))
        for k in ("spray", "beam", "damage"):
            self.assertEqual(tracks[k], (100, 123))
        self.assertEqual(tracks["fade"], (123, 131))
        self.assertEqual([tracks["fan" + str(i)][0] for i in range(5)], [16, 29, 42, 55, 68])
        self.assertEqual(sum(r.get("data", {}).get("count", 0) for r in schedule["tracks"]), 47)
        self.request("export", source=out, output=combat.SAMPLE, ok=False)
        self.assertEqual(self.path.read_bytes(), before)

    def test_order_subticks_boundaries_and_preview(self):
        ticks = [119, 13, 109, 96, 96.5, 96]
        sequential = self.request("sample", range=[0, 120, 0.5])["frames"]
        frames = self.request("sample", ticks=ticks)["frames"]
        self.assertEqual(frames, [sequential[int(2 * t)] for t in ticks])
        self.assertEqual([r["id"] for r in frames[0]["tracks"]], ["fade"])
        self.assertEqual(frames[2]["events"], ["reset"])
        self.assertIsNone(frames[2]["observation"])
        self.assertEqual(frames[2]["evidence"], "unobserved")
        self.assertEqual([r["tick"] for r in self.request("sample", around=["fire"])["frames"]], [95, 96, 97])
        self.assertEqual(len(self.request("sample", range=[0, 1, 0.1])["frames"]), 11)
        for options in (
            {"range": [0, 1, 0]},
            {"range": [0, 12000, 1]},
            {"ticks": [True]},
            {"around": ["nope"]},
            {},
        ):
            self.request("sample", ok=False, **options)
        result = self.request("sample", ticks=ticks, output="paired")
        index = read(self.root / result["index"])
        self.assertEqual([r["tick"] for r in index["frames"]], ticks)
        folder = self.root / "paired"
        for item in index["frames"]:
            self.assertTrue((folder / item["frame"]).is_file())
            for path in item["simulated"].values():
                self.assertTrue((folder / path).read_bytes().startswith(b"\x89PNG"))
        self.assertEqual((folder / "0003/player.png").read_bytes(), (folder / "0005/player.png").read_bytes())
        self.assertNotEqual(
            (folder / "0003/player.png").read_bytes(), (folder / "0004/player.png").read_bytes()
        )
        self.request("sample", ticks=[96], output="paired", ok=False)

    def test_manifest_negative_cases_and_palette(self):
        doc = read(self.path)
        ref = doc["components"][0]
        beam = next(row for row in doc["tracks"] if row["id"] == "beam")
        beam["params"]["color"] = "#6c3ee1"
        save(self.root / "soul.json", doc)
        exported = self.request("export", source="soul.json", output="cannon.json")
        self.assertEqual(exported["output"], "cannon.json")
        row = next(r for r in read(self.root / "cannon.json")["tracks"] if r["id"] == "beam")
        self.assertEqual(row["recipe"]["guides"][1]["color"], "#6c3ee1")
        self.assertEqual(row["params"]["radius"], 0.55)
        for action in ("sample", "export"):
            opts = {"ticks": [96]} if action == "sample" else {}
            error = self.request(action, target="unsupported", ok=False, **opts)
            self.assertEqual(error["code"], "unsupported_target")
        for i, (target, k, v, code) in enumerate(
            [
                (beam, "component", "demo:HelixBeam@2.0.0", "version_mismatch"),
                (beam, "params", {"radius": -1}, "invalid_parameters"),
                (beam, "params", {"typo": True}, "invalid_parameters"),
                (ref, "dependencies", ["demo:Missing@1.0.0"], "missing_component"),
                (ref, "sockets", ["nonexistent"], "missing_socket"),
                (doc["events"], "fire", {"event": "end", "offset": -23}, "event_cycle"),
            ]
        ):
            path = f"invalid{i}.json"
            old = target[k]
            target[k] = v
            save(self.root / path, doc)
            self.assertEqual(self.request("validate", ok=False, source=path)["code"], code)
            self.assertEqual(read(self.root / path), doc)
            target[k] = old

    def test_explicit_adapter_replay(self):
        doc = read(self.path)
        manifest = doc["components"][0]
        del manifest["recipe"]
        save(self.root / "local.json", doc)
        key = "demo:HelixBeam@1.0.0"
        catalog = self.request("inspect", source="local.json")["components"]
        self.assertEqual(catalog[key]["implementation"], "missing")
        error = self.request("sample", ticks=[96], source="local.json", ok=False)
        self.assertEqual(error["code"], "missing_implementation")
        adapters = {
            key: combat.Adapter(
                sample=lambda ctx, state: dict(state=state, phase=ctx["localTick"]),
                advance=lambda ctx, state: (state or ctx["seed"]) + ctx["tick"],
                export=lambda track, target: {"turns": track["params"]["turns"], "target": target},
            )
        }

        def go(**opts):
            return self.request("sample", source="local.json", adapters=adapters, **opts)["frames"]

        ref = go(range=[96, 118, 1])
        self.assertEqual(go(ticks=[109, 96, 108, 109]), [ref[13], ref[0], ref[12], ref[13]])
        self.assertEqual(go(ticks=[109])[0], ref[13])
        beam = next(r for r in ref[13]["tracks"] if r["id"] == "beam")
        self.assertEqual(beam["sample"]["state"], 37 + sum(range(96, 110)))
        compiled = self.request("export", source="local.json", adapters=adapters)
        self.assertEqual(
            next(r["compiled"] for r in compiled["tracks"] if "compiled" in r),
            {"turns": 4, "target": "schedule"},
        )
        self.request("validate", source="local.json", ok=False)

    def test_stale_evidence_never_moves(self):
        baseline = self.request("inspect")
        self.request("sample", ticks=[96], output="render")
        capture = dict(
            format="mcstudio.capture/1",
            skill=baseline["skill"],
            revision=baseline["revision"],
            instance=baseline["instance"],
            synthetic=True,
            frames=[
                dict(
                    gameTime=1096,
                    observations=[{"type": "attempt"}],
                    view=dict(
                        camera=read(self.path)["camera"],
                        player="render/0000/player.png",
                        overlay="render/0000/overlay.png",
                    ),
                )
            ],
        )
        save(self.root / "test.json", capture)
        r = self.request("sample", capture="test.json", ticks=[95, 96])
        self.assertEqual(r["frames"][0]["evidence"], "unobserved")
        self.assertEqual(r["frames"][1]["evidence"], "synthetic")
        self.assertEqual(r["frames"][1]["observation"], capture["frames"][0])
        self.request("retime", event="fire", tick=100, expect=baseline["revision"], output="later.json")
        after = self.request("sample", source="later.json", ticks=[96, 100], capture="test.json")
        self.assertEqual(after["evidence"]["status"], "stale")
        self.assertEqual(after["evidence"]["revision"], baseline["revision"])
        self.assertTrue(all(f["observation"] is None for f in after["frames"]))
        capture["instance"]["cast"] = "other"
        save(self.root / "wrong.json", capture)
        self.assertEqual(self.request("validate", capture="wrong.json", ok=False)["code"], "cast_mismatch")

    def test_crab_trace_native_evidence(self):
        source = "examples/combat/crab.json"
        base = self.request("validate", source=source)
        cap = dict(
            format="mcstudio.capture/1",
            revision=base["revision"],
            skill=base["skill"],
            instance=base["instance"],
            synthetic=True,
            trace=dict(
                format="entitystudio.combat-trace-input/1",
                synthetic=True,
                entity=base["trace"]["entity"],
                animation="tidal_crush",
                revision=base["trace"]["revision"],
                hits=[dict(gameTime=1024, player="front", result="hit", damage=8)],
                **base["instance"],
            ),
        )
        save(self.root / "trace.json", cap)
        frames = self.request("sample", source=source, ticks=[24, 22.25, 20.125, 24], capture="trace.json")[
            "frames"
        ]
        self.assertEqual(frames[0], frames[-1])
        self.assertEqual(frames[0]["trace"]["contacts"]["front"]["hits"][0]["damage"], 8)
        self.assertEqual(frames[0]["evidence"], "synthetic")
        self.assertIn("right_palm", frames[1]["sockets"])
        self.assertEqual(frames[2]["trace"]["poseTick"], 20.125)
        self.assertEqual(frames[2]["trace"]["contacts"]["front"]["hits"], [])
        self.request(
            "retime", source=source, event="impact", tick=26, output="slower.json", expect=base["revision"]
        )
        frame = self.request("sample", source="slower.json", ticks=[26], capture="trace.json")["frames"][0]
        self.assertTrue(frame["trace"]["damageCue"])
        self.assertFalse(frame["trace"]["observations"])
        self.assertEqual(frame["trace"]["poseTick"], 24)

    def test_marker_import_and_conflict(self):
        from entitystudio import handoff

        model = read(self.root / "EntityStudio/entities/crystal_crab.json")
        rows = model["timelines"]["tidal_crush"]
        rows.append(dict(id="extra", tick=40, track="marker", action="demo"))
        handoff.export(model, self.root / "old", bake=False)
        result = self.request("import_markers", interface="old/interface.zip", clip="tidal_crush")
        doc = result["source"]
        self.assertEqual(doc["events"]["extra"], 40)
        self.assertEqual(doc["owner"], "demo")
        self.assertNotIn("damage", doc["events"])
        save(self.root / "imported.json", doc)
        rows[-1]["id"] = "fire"
        handoff.export(model, self.root / "new", bake=False)
        problem = self.request("import_markers", interface="new/interface.zip", clip="tidal_crush", ok=False)
        self.assertEqual(problem["code"], "event_conflict")
        self.assertEqual(problem["expected"]["path"], "/events/fire")
        self.assertIn("timeline.json/clips/tidal_crush", problem["actual"]["path"])
        (self.root / "old/interface.zip").unlink()
        self.assertEqual(self.request("validate", source="imported.json")["events"]["extra"], 40)

    def test_linked_motion_and_beam(self):
        from battlestudio.barrage import Plan
        from battlestudio.barrage_evidence import synthetic_capture
        from mcstudio.linked import SUITE, adapters, project
        from VFXStudio.beam import Beam
        from VFXStudio.beam_combat import compiled_sources

        save(self.root / "link.json", project())
        args = {"source": "link.json", "adapters": adapters()}
        frames = self.request("sample", ticks=[119, 13, 109, 96, 84, 85, 96.5], **args)["frames"]
        for index in (0, 2, 3, 4, 5, 6):
            battle, beam = [row["sample"] for row in frames[index]["tracks"]]
            self.assertEqual(battle["laser"]["endpoint"], beam["endpoint"])
        self.assertGreater(frames[4]["tracks"][1]["sample"]["endpoint"][2], 60)
        self.assertAlmostEqual(frames[5]["tracks"][1]["sample"]["endpoint"][2], 10)
        self.assertEqual(frames[3]["tracks"][0]["sample"]["laser"]["eligibility"], "occluded")
        self.assertEqual(frames[0]["tracks"][1]["sample"]["phase"], "afterglow")
        self.assertEqual(frames[3]["evidence"], "unobserved")
        rev = self.request("inspect", **args)["revision"]
        self.request("retime", event="fire", tick=100, expect=rev, output="moved.json", **args)
        args["source"] = "moved.json"
        result = self.request("sample", ticks=[96, 100, 122, 123], **args)
        self.assertEqual(
            [f["tracks"][1]["sample"]["phase"] for f in result["frames"]],
            ["warning", "beam", "beam", "afterglow"],
        )
        self.assertEqual(
            [f["tracks"][0]["sample"]["laser"]["active"] for f in result["frames"]],
            [False, True, True, False],
        )
        schedule = self.request("export", **args)
        battle, beam = schedule["tracks"]
        self.assertEqual(beam["compiled"]["timing"]["fire"], 100)
        self.assertEqual(battle["compiled"]["events"]["end"], 123)
        self.assertEqual(len(battle["compiled"]["launches"]), 47)
        native = Plan(read(SUITE), clock=schedule)
        replay = Beam(compiled_sources(schedule)[0]["source"])
        self.assertEqual(native.times["fire"], replay.fire)
        self.assertEqual(native.times["end"], replay.end)
        save(self.root / "observed.json", synthetic_capture(native.trial("T4")))
        observed = self.request("sample", ticks=[100], capture="observed.json", **args)
        self.assertEqual(observed["frames"][0]["evidence"], "synthetic")

    def test_mcp_schema_cli_and_isolation(self):
        server = Server(self.root, "lab", ["combat"], include_guide=True)
        self.assertEqual(set(server.routes), set(combat.EXAMPLES) | {"mcstudio_guide"})
        self.assertFalse(lookup(Server(self.root, "lab", ["vfx"]), "combat_sample")["ok"])
        for tool in combat.EXAMPLES:
            self.assertEqual(lookup(server, tool)["inputSchema"], server.schemas[tool])

        def call(**kwargs):
            req = {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": "combat_sample", "arguments": kwargs},
            }
            return server.receive(req)["result"]["structuredContent"]

        args = {"source": combat.SAMPLE, "ticks": [95, 96, 96.5]}
        cli = subprocess.run(
            [
                sys.executable,
                "-m",
                "mcstudio",
                "--root",
                str(self.root),
                "combat",
                "sample",
                combat.SAMPLE,
                "--ticks",
                "95",
                "96",
                "96.5",
            ],
            capture_output=True,
            check=True,
        )
        self.assertEqual(json.loads(cli.stdout), call(**args))
        self.assertEqual(
            call(**args, target="bad"), combat.run(self.root, "combat_sample", dict(args, target="bad"))
        )
        self.assertFalse(call(source="../outside.json", ticks=[96])["ok"])
        with patch.dict(sys.modules, {"entitystudio": None, "entitystudio.combat_trace": None}):
            self.assertTrue(call(**args)["ok"])
            error = self.request("sample", source="examples/combat/crab.json", ticks=[24], ok=False)
            self.assertEqual(error["code"], "missing_dependency")
