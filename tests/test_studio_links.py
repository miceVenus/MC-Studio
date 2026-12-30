"""Cross-Studio contracts. These also run from an installed wheel in an empty directory."""

import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

from PIL import Image

from mcstudio import combat, linked
from mcstudio.guide import lookup
from mcstudio.mcp import Server
from mcstudio.workspace import MODULES, configure, create
from studio_common.combat_clock import Problem, validate_schedule
from studio_common.project import read, save, sha


class Links(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = create(Path(tmp.name) / "lab")
        configure(self.root)
        self.adapters = linked.adapters()

    def call(self, action, path, *, ok=True, **args):
        result = combat.run(self.root, "combat_" + action, dict(source=path, **args), adapters=self.adapters)
        self.assertEqual(result["ok"], ok, result.get("error"))
        return result

    def export(self, doc, path="source.json"):
        save(self.root / path, doc)
        self.call("validate", path)
        return self.call("export", path)

    def test_adapter_identity_including_cache_reuse(self):
        for i in range(2):
            doc = linked.project()
            doc["id"] = f"lab:cast_{i}"
            doc["instance"]["cast"] = str(i)
            doc["seed"] = 991 + i
            path = f"cast-{i}.json"
            result = self.export(doc, path)
            for key in ("instance", "seed", "skill"):
                self.assertEqual(result[key], result["tracks"][0]["compiled"][key])
            self.call("sample", path, ticks=[109, 13, 96, 96.5])

    def test_static_edges_fail_before_sampling(self):
        for case in ("missing", "order", "interval", "outputs"):
            doc = linked.project()
            if case == "missing":
                doc["tracks"][1]["data"]["rayTrack"] = "nonexistent"
            elif case == "order":
                doc["tracks"].reverse()
            elif case == "interval":
                doc["events"]["extra"] = 153
                doc["tracks"][1]["end"] = "extra"
            else:
                doc["components"][0]["outputs"] = ["shards"]
            path = case + ".json"
            save(self.root / path, doc)
            for action in ("validate", "export", "sample"):
                opts = dict(ticks=[96]) if action == "sample" else {}
                result = self.call(action, path, ok=False, **opts)
                self.assertIn("rayTrack", result["error"]["path"])

    def test_consumers_reject_drift_even_without_digest(self):
        from battlestudio.barrage import Plan
        from VFXStudio.beam_combat import compiled_sources

        valid = self.export(linked.project())
        legacy = deepcopy(valid)
        legacy.pop("scheduleDigest")
        validate_schedule(legacy)
        for doc in (valid, legacy):
            changed = deepcopy(doc)
            changed["events"]["fire"] = 98
            with self.assertRaisesRegex(ValueError, "timing/fire"):
                Plan(read(linked.SUITE), clock=changed)
            with self.assertRaisesRegex(ValueError, "events/fire"):
                compiled_sources(changed)
            bad = deepcopy(doc)
            bad["tracks"][0]["compiled"]["damage"][0] = 99
            with self.assertRaisesRegex(Problem, "damage"):
                validate_schedule(bad)
        valid["tracks"][0]["compiled"]["ray"]["origin"] = [-1, 2, 3]
        with self.assertRaisesRegex(Problem, "scheduleDigest"):
            validate_schedule(valid)

    def test_edited_recipe_and_other_trial_cannot_borrow_recording(self):
        from battlestudio.barrage import Plan
        from battlestudio.barrage_evidence import compare, synthetic_capture

        clock = self.export(linked.project())
        suite = read(linked.SUITE)
        old = Plan(suite, clock=clock)
        capture = synthetic_capture(old.trial("T4"))
        self.assertEqual(clock["revision"], capture["revision"])
        self.assertNotEqual(clock["revision"], synthetic_capture(old.trial("T1"))["revision"])
        suite["barrage"]["emission"]["speed"] = 0.8
        trial = Plan(suite, clock=clock).trial("T4")
        self.assertEqual(compare(trial, capture)["status"], "stale")

    def test_nested_capture_has_a_single_base_and_pinned_images(self):
        path = "examples/combat/refraction.json"
        info = self.call("inspect", path)
        scene = self.root / "takes" / "d15"
        scene.mkdir(parents=True)
        view = dict(camera=dict(width=32, height=18), player="raw.png", overlay="marks.png")
        capture = dict(
            format="mcstudio.capture/1",
            synthetic=True,
            frames=[dict(tick=0, observations=[], view=view)],
            **{k: info[k] for k in ("skill", "instance", "revision")},
        )
        for key in ("player", "overlay"):
            Image.new("RGB", (32, 18), "red").save(self.root / view[key])
        save(scene / "old.json", capture)
        self.call("validate", path, capture="takes/d15/old.json", ok=False)
        save(scene / "explicit.json", dict(capture, pathBase="workspace"))
        self.call("validate", path, capture="takes/d15/explicit.json")
        for key in ("player", "overlay"):
            Image.new("RGB", (24, 24), "blue").save(scene / view[key])
        self.call("validate", path, capture="takes/d15/old.json", ok=False)
        for key in ("player", "overlay"):
            Image.new("RGB", (32, 18), "blue").save(scene / view[key])
        view["sha256"] = {k: sha((scene / view[k]).read_bytes()) for k in ("player", "overlay")}
        save(scene / "new.json", dict(capture, pathBase="capture"))
        result = self.call("sample", path, capture="takes/d15/new.json", ticks=[0])
        actual = result["frames"][0]["observation"]["view"]
        self.assertEqual(actual["player"], "takes/d15/raw.png")
        Image.new("RGB", (32, 18), "green").save(scene / "raw.png")
        self.call("validate", path, capture="takes/d15/new.json", ok=False)

    def test_installed_guide_walkthrough(self):
        server = Server(self.root, "lab", [*MODULES, "combat"], include_guide=True)

        def invoke(key, args=None, *, success=True):
            if args is None:
                args = lookup(server, key)["example"]
            response = server.receive(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "tools/call",
                    "params": {"name": key, "arguments": args},
                }
            )
            result = response["result"]
            self.assertEqual(not result.get("isError"), success, str(result)[:320])
            return result.get("structuredContent", {})

        invoke("vfx_beam")
        invoke("battle_barrage")
        invoke("entity_joint_pose")
        invoke("entity_material_audit")
        for step in lookup(server, "entity_arena_handoff")["prerequisites"]:
            invoke(step["tool"], step.get("arguments"))
        result = invoke("entity_arena_handoff")
        self.assertEqual(result["frames"], 36)
        invoke("battle_barrage", dict(suite="../foreign.json"), success=False)
        invoke("lab_range_review", dict(pack="range", execute=True), success=False)
        invoke("entity_joint_pose", dict(source="foo", output="bar"), success=False)
        self.assertNotIn("entity_joint_pose", Server(self.root, "lab", ["bridge"]).routes)
        self.assertIsNone(server.bridge.bridge)

    def test_prop_timer_boundaries_follow_retiming(self):
        from propstudio.examples import cover

        p = cover()
        for fire in (96, 100):
            doc = read(self.root / "examples/combat/refraction.json")
            doc["events"]["fire"] = fire
            clock = self.export(doc, f"{fire}.json")
            result = p.probe(
                "brass_shutter",
                schedule=clock,
                event="fire",
                offset=-4,
                direction="close",
                ticks=[5, 4, 3],
                ray=[[8, 8, -8], [8, 8, 24]],
            )
            self.assertEqual(result["timeline"]["actualDamage"], "not_measured")
            self.assertEqual([s["skillTick"] for s in result["frames"]], [fire + 1, fire, fire - 1])
            self.assertEqual(result["frames"][1]["timerOrder"], dict(beforeTimers=False, afterTimers=True))
            self.assertEqual(result["frames"][1]["gameTime"], clock["instance"]["startGameTime"] + fire)
