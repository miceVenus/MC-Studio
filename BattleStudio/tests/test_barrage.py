import importlib.util
import math
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

from battlestudio import cli, runner, spec
from battlestudio.ballistics import RecipeError, clip
from battlestudio.barrage import Plan
from battlestudio.barrage_adapter import adapters, schedule, source
from battlestudio.barrage_evidence import compare, counterexamples, synthetic_capture
from battlestudio.barrage_view import boundary, camera_layers, dodge, window
from battlestudio.replay import canonical

FIXTURE = Path(__file__).resolve().parents[1] / "scenarios" / "refraction.json"


def observation(doc, tick):
    return next(frame["observations"][0] for frame in doc["frames"] if frame["tick"] == tick)


class CastTests(unittest.TestCase):
    def setUp(self):
        self.suite = spec.load(FIXTURE)
        self.plan = Plan(self.suite)
        self.tr = self.plan.trial("T1")

    def test_fan_axis_center_edge_wave(self):
        launches = self.tr.pool.launches
        self.assertEqual(len({s["id"] for s in launches}), 47)
        for i, (t, n) in enumerate(zip([16, 29, 42, 55, 68], [11, 11, 9, 9, 7])):
            row = [s for s in launches if s["row"] == i]
            self.assertEqual(len(row), n)
            self.assertAlmostEqual(row[-1]["angle"] - row[0]["angle"], 108 * 0.52**i)
            for j in (0, 1, n // 2, n - 1):
                f = 2 * j / (n - 1) - 1
                a = math.radians(54 * f * 0.52**i)
                dy = -2.5 / 16.86 + 0.017 * abs(f) + math.sin(2 * math.pi * f) * 0.104 * (1 - 0.235 * i)
                v = (math.sin(a), dy, math.cos(a))
                expected = [p + 1.38 * speed / math.hypot(*v) for p, speed in zip((0.5, 103.52, 3.64), v)]
                shot = next(s for s in self.tr.at(t)["shards"] if s["id"] == row[j]["id"])
                self.assertAlmostEqual(math.dist(shot["current"], expected), 0, places=9)
                self.assertAlmostEqual(math.dist(shot["previous"], shot["current"]), 1.38)
        summary = self.tr.summary()
        self.assertEqual(summary["pool"]["registeredEntities"], 0)
        self.assertEqual(sum(summary["pool"]["expired"].values()), 47)
        self.assertEqual(summary["pool"]["peakActive"], 40)
        self.assertEqual([x["tick"] for x in summary["shards"]["attempts"]], [27, 40, 53, 66, 79])

    def test_clock_retime_and_random_access(self):
        self.suite["barrage"]["sceneStart"] = 20
        tr = Plan(self.suite, fire=100).trial("T1")
        data = schedule(tr)
        self.assertEqual((data["warning"], data["damage"], data["fade"]), ([74, 100], [100, 123], [123, 131]))
        self.assertEqual(data["eligibleAgain"], 113)
        self.assertEqual(data["transition"], 138)
        self.assertEqual(data["launches"], self.tr.pool.launches)
        self.assertEqual(tr.at(150)["phaseTick"], 12)
        self.assertIn("pearl_open", tr.at(150)["events"])
        self.assertEqual((tr.at(112)["sceneTick"], tr.at(112)["gameTime"]), (132, 1112))
        self.assertEqual(tr.summary()["laser"]["attemptTicks"], [100, 113])
        for t in [119, 13, 109, 96, 18.5, 16, 95, 109]:
            self.assertEqual(self.tr.at(t), self.plan.trial("T1").at(t))
        s = self.tr.at(16.5)["shards"][0]
        self.assertAlmostEqual(math.dist(s["previous"], s["position"]), 0.69)
        self.assertTrue(self.tr.at(119)["visual"]["fade"])
        self.assertFalse(self.tr.at(119)["laser"]["active"])
        self.assertFalse(self.tr.at(127)["visual"]["fade"])
        self.assertEqual(Plan(self.suite, clock={"events": {"fire": 100}}).times, tr.t)

    def test_only_import_bound_times(self):
        from battlestudio.barrage import bind_times

        foreign = dict(
            id="another:skill",
            instance={},
            events={"fireAt": 100, "sweep": {"event": "fireAt", "offset": -82}},
        )
        mapped = bind_times(foreign, {"fire": "fireAt", "row0": "sweep"})
        tr = Plan(self.suite, clock=mapped).trial("T1")
        self.assertEqual(tr.t["reset"], 113)
        self.assertEqual(tr.pool.launches[0]["born"], 18)
        self.assertEqual(tr.r["instance"], self.tr.r["instance"])
        self.assertNotEqual(tr.plan.capture_revision, self.tr.plan.capture_revision)
        with self.assertRaises(RecipeError):
            bind_times(foreign, {"fire": "no_such_event"})

    def test_cases_and_windows(self):
        for key, ticks in zip(self.plan.runs, [[96, 109], [], [], [], [96, 109], [96, 112]], strict=True):
            tr = self.plan.trial(*key)
            summary = tr.summary()
            self.assertTrue(summary["ok"])
            self.assertEqual(summary["laser"]["attemptTicks"], ticks)
        self.assertEqual(self.tr.summary()["laser"]["contacts"], 23)
        self.assertEqual(self.plan.trial("T5", "before").at(108)["laser"]["eligibility"], "already_attempted")
        self.assertEqual(self.plan.trial("T5", "after").at(109)["laser"]["eligibility"], "outside")
        self.assertAlmostEqual(boundary(self.plan.trial("T2"))["finalClearance"], 2.86)
        d = dodge(self.tr)
        self.assertEqual((d["latestSuccess"], d["earliestFailure"]), (90, 91))
        self.assertTrue(window([dict(start=90, success=True), dict(start=89, success=False)])["overlap"])

    def test_normal_and_cover(self):
        section = boundary(self.tr)
        self.assertEqual([r["contact"] for r in section["probes"]], [True, True, False] * 2)
        self.assertAlmostEqual(section["bounds"][1], 1.14)
        self.assertAlmostEqual(section["intent"]["decorationOnly"], 0.56)
        tr = self.plan.trial("T4")
        self.assertIsNone(tr.at(84)["laser"]["firstBlock"])
        self.assertEqual(tr.at(85)["laser"]["firstBlock"]["block"], [0, 102, 10])
        self.assertTrue(tr.at(85)["visual"]["warning"])
        self.assertEqual([r["clear"] for r in boundary(tr)["cover"]], [True, False])
        self.assertEqual([r["contact"] for r in boundary(tr)["cover"]], [True, False])
        # Expanding the target through a thin obstacle still requires line of sight.
        p = tr.probe((0.5, 101, 10.3), tr.walls(96))
        self.assertTrue(p["contact"])
        self.assertFalse(p["clear"])
        eye = camera_layers(tr, tr.at(85))
        self.assertIsNotNone(eye["wall"])
        self.assertIn("danger", eye)
        self.assertNotIn("danger", camera_layers(tr, tr.at(119)))

    def test_visual_radii_are_independent(self):
        for radius, issue in ((0.84, "danger_uncovered"), (1.4, "visual_excess")):
            self.suite["barrage"]["visual"]["outer"] = radius
            tr = Plan(self.suite).trial("T1")
            self.assertEqual(boundary(tr)["intent"]["issues"], [issue])
            self.assertEqual(tr.summary()["laser"], self.tr.summary()["laser"])
        self.suite["barrage"]["visual"]["outer"] = 1.14
        tr = Plan(self.suite, fire=94).trial("T1")
        self.assertIn("short_warning", boundary(tr)["intent"]["issues"])

    def test_sweep_and_debounce(self):
        self.assertIsNotNone(clip((-2, 0, 0), (2, 0, 0), (-0.01, -0.1, -0.1, 0.01, 0.1, 0.1)))
        e = self.suite["barrage"]["emission"]
        e.update(
            rows=[dict(at="row0", count=1), dict(at="row0", count=1), dict(at="row1", count=1)], speed=22
        )
        tr = Plan(self.suite).trial("T1")
        self.assertEqual([s["eligibility"] for s in tr.at(16)["shards"]], ["eligible", "debounce"])
        self.assertEqual(tr.at(29)["shards"][-1]["eligibility"], "eligible")
        self.assertEqual(Plan(self.suite).trial("T3").at(16)["shards"][0]["expired"], "wall")

    def test_locked_shard_dynamic_los(self):
        self.suite["cases"][3]["walls"][0]["start"] = 18
        tr = Plan(self.suite).trial("T4")
        self.assertIn("occluded", [s["eligibility"] for s in tr.at(27)["shards"]])
        self.suite["barrage"]["emission"]["wallMode"] = "dynamic"
        tr = Plan(self.suite).trial("T4")
        self.assertFalse(tr.summary()["shards"]["attempts"])

    def test_composable_patterns_and_seeding(self):
        r = self.suite["barrage"]
        e = r["emission"]
        e.update(kind="ring", rows=[dict(at="row0", count=4)], wave=0, edgeLift=0)
        self.assertEqual([q["angle"] for q in Plan(self.suite).trial("T1").pool.launches], [0, 90, 180, 270])
        e.update(kind="spiral", twist=30, spacing=1, jitter=1)
        r["motion"] = dict(
            delay=dict(ticks=2),
            seek=dict(turn=4),
            split=dict(age=2, count=2, arc=30, depth=2),
            bounce=dict(count=1),
            **{"return": dict(age=6)},
        )
        tr = Plan(self.suite).trial("T1")
        self.assertEqual([q["born"] for q in tr.pool.launches], [18, 19, 20, 21])
        self.assertEqual(tr.summary()["pool"]["total"], 28)
        self.assertEqual(canonical(tr.finish()), canonical(Plan(self.suite).trial("T1").finish()))
        r["seed"] += 1
        self.assertNotEqual(tr.pool.launches, Plan(self.suite).trial("T1").pool.launches)

    def test_reflected_subtick_and_return(self):
        r = self.suite["barrage"]
        r["emission"].update(rows=[dict(at="row0", count=1)], speed=10)
        r["motion"] = {"bounce": {"count": 1}}
        tr = Plan(self.suite).trial("T3")
        s = tr.at(16.9)["shards"][0]
        self.assertEqual(len(s["segments"]), 2)
        self.assertLess(s["position"][2], 10)
        r["motion"] = {"return": {"age": 2}}
        self.assertIn("returned", Plan(self.suite).trial("T1").summary()["pool"]["expired"])

    def test_hard_budgets_and_structured_errors(self):
        r = self.suite["barrage"]
        for k in ("total", "perTick", "steps", "depth"):
            with self.subTest(budget=k):
                r["budgets"] = {k: 1}
                r["motion"] = {"split": dict(age=2, count=2, arc=30, depth=2)} if k == "depth" else {}
                with self.assertRaises(RecipeError) as err:
                    Plan(self.suite).trial("T1").finish()
                self.assertEqual(err.exception.details["code"], "budget_exceeded")
                self.assertEqual(err.exception.details["expected"]["field"], "/barrage/budgets/" + k)
        r.update(motion={}, budgets={"lifetime": 1})
        self.assertEqual(Plan(self.suite).trial("T1").summary()["pool"]["expired"], {"lifetime": 47})
        r["events"]["fire"] = {"event": "reset", "offset": -13}
        with self.assertRaises(RecipeError) as err:
            Plan(self.suite)
        self.assertEqual(err.exception.details["code"], "event_cycle")

    def test_counterexamples(self):
        outcomes = counterexamples(self.plan)
        self.assertTrue(all(x["ok"] for x in outcomes.values()))
        self.assertEqual(outcomes["warning_late"]["firstDifference"]["tick"], 74)
        self.assertEqual(outcomes["wall_early"]["firstDifference"]["tick"], 84)
        self.assertEqual(outcomes["server_missing"]["gaps"], [dict(source="server", start=96, end=99)])
        self.assertTrue(all(x["actualDamageCount"] is None for x in outcomes.values()))

    def test_synthetic_stale_and_wrong_clock(self):
        doc = synthetic_capture(self.tr)
        observation(doc, 96)["laser"].update(hpLost=100, hpBefore=100, hpAfter=0)
        self.assertIsNone(compare(self.tr, doc)["actualDamage"])
        stale = compare(Plan(self.suite, fire=100).trial("T1"), doc)
        self.assertEqual(stale["status"], "stale")
        self.assertIsNone(stale["actualDamageCount"])
        changed = deepcopy(doc)
        changed["instance"]["cast"] = "another"
        with self.assertRaises(RecipeError):
            compare(self.tr, changed)
        doc["frames"].append(doc["frames"][0])
        with self.assertRaises(RecipeError):
            compare(self.tr, doc)

    def test_attributed_health_and_missing_trace(self):
        doc = synthetic_capture(self.tr)
        # Mock an external capture, including unrelated hits on the same tick.
        doc["synthetic"] = False
        rows = []
        for i, t in enumerate((96, 109), 1):
            obs = observation(doc, t)
            obs["laser"]["attackId"] = i
            rows.append(
                dict(
                    seq=i,
                    tick=t + 5,
                    gameTime=1000 + t,
                    dimension="minecraft:overworld",
                    event="damage",
                    uuid=obs["targetUUID"],
                    data=dict(attackId=i, hpBefore=20 - i, hp=17 - i, lost=3),
                )
            )
        rows.append(dict(rows[0], seq=3, data=dict(attackId=3, hpBefore=9, hp=1, lost=8)))
        result = compare(self.tr, doc, rows)
        self.assertIsNone(compare(self.tr, doc, [])["actualDamageCount"])
        self.assertEqual(
            (result["status"], result["actualDamageCount"], result["actualDamage"]), ("passed", 2, 6)
        )
        rows[0]["gameTime"] += 1
        self.assertIsNone(compare(self.tr, doc, rows)["actualDamage"])
        del observation(doc, 104)["laser"]
        self.assertEqual(compare(self.tr, doc, rows)["status"], "insufficient")

    def test_immunity_and_no_late_damage(self):
        tr = self.plan.trial("T5", "before")
        doc = synthetic_capture(tr)
        doc["synthetic"] = False
        observation(doc, 96)["laser"].update(attackId=2, hpBefore=20, hpAfter=13, hpLost=7)
        observation(doc, 109)["laser"].update(attackId=3, hpBefore=13, hpAfter=13, hpLost=0, reason="immune")
        e = compare(tr, doc)
        self.assertEqual(e["status"], "passed")
        self.assertEqual(e["actualDamageCount"], 1)
        self.assertEqual(e["healthChanges"][-1]["reason"], "immune")
        observation(doc, 119)["laser"].update(attackId=4, hpBefore=13, hpAfter=11, hpLost=2)
        self.assertEqual(compare(tr, doc)["firstDifference"]["tick"], 119)

    def test_vanilla_take_uses_its_own_clock_and_motion(self):
        from battlestudio.barrage_take import bind

        record = dict(
            scene="T5-after", subjectFeet=[0.5, 208, 0.5], startSceneTick=25, **self.plan.recipe["instance"]
        )
        setup = dict(driver="vanilla", skill="gamebridge:calibration", seed=771, combat=dict(distance=14))
        times = dict(lock=13, warning=74, fire=96, reset=109, stop=119, fade=127, transition=138, last=151)
        actions = dict(moves=[dict(at=97, pos=[4, 0, 14]), dict(at=110, pos=[0, 0, 14])])
        fixture = bind(self.suite, setup, record, actions, times)
        trial = Plan(fixture).trial("T5", "after")
        self.assertEqual(trial.at(109)["sceneTick"], 134)
        self.assertTrue(trial.at(109)["laser"]["eligible"])
        self.assertFalse(trial.at(109)["laser"]["contact"])
        self.assertEqual(trial.summary()["laser"]["attemptTicks"], [96, 110])
        self.assertEqual(trial.pool.total, 0)
        with self.assertRaises(RecipeError):
            bind(self.suite, setup, record, actions, dict(times, fire=100))

    def test_recorded_visual_gap_keeps_calibration_unverified(self):
        doc = synthetic_capture(self.tr)
        for f in doc["frames"]:
            obs = f["observations"][0]
            obs["visual"].pop("outer")
            f["observations"].append(
                dict(event="vfx.rendered", data=dict(changedPixels=2, bridgeFrame=f["tick"] + 1000))
            )
        e = compare(self.tr, doc)
        self.assertEqual(e["status"], "insufficient")
        self.assertEqual(e["gaps"], [dict(source="visual.widths", start=74, end=119)])
        self.assertEqual(e["firstVisibleFrame"], 1074)
        self.assertIsNone(e["actualDamage"])
        observation(doc, 109)["laser"]["eligible"] = False
        self.assertEqual(compare(self.tr, doc)["firstDifference"]["source"], "server.eligible")

    def test_cli_offline_and_sealing(self):
        self.assertEqual(len(cli.run(["check", str(FIXTURE)])["cases"]), 5)
        self.assertEqual(cli.run(["barrage", "compile", str(FIXTURE), "--fire", "100"])["damage"], [100, 123])
        r = cli.run(["barrage", "sample", str(FIXTURE), "--ticks", "119,13", "109", "96"])
        self.assertEqual([f["tick"] for f in r["frames"]], [119, 13, 109, 96])
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(runner, "toolkit", side_effect=AssertionError),
        ):
            r = cli.run(["run", str(FIXTURE), "--out", tmp, "--only", "T1"])
            self.assertTrue(r["ok"])
            self.assertFalse(r["allVerified"])
            self.assertTrue(Path(r["report"]).is_file())
            root = Path(r["folder"])
            self.assertTrue(cli.run(["replay-check", str(root), "--current", str(FIXTURE)])["ok"])
            self.assertTrue(cli.run(["replay", str(root), "--out", tmp])["ok"])
            self.assertTrue(cli.run(["report", str(root)])["ok"])
            (root / "T1" / "frames.jsonl").write_bytes(b"{}")
            self.assertFalse(cli.run(["audit", str(root)])["ok"])
            self.assertFalse(cli.run(["replay", str(root), "--out", tmp])["ok"])
            with self.assertRaises(ValueError):
                cli.run(["demo", str(FIXTURE)])

    def test_same_view_images_survive_replay(self):
        from PIL import Image

        doc = synthetic_capture(self.tr)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "capture.json"
            frame = next(f for f in doc["frames"] if f["tick"] == 96)
            frame["view"] = dict(
                camera=dict(eye=[0.5, 101.62, 20.5], target=[0.5, 103.52, 3.64], fov=70),
                player="clean.png",
                overlay="overlay.png",
            )
            frame["gameTime"] = 1000 + frame.pop("tick")
            for k in ("clean", "overlay"):
                Image.new("RGB", (32, 18), "blue" if k == "clean" else "black").save(root / (k + ".png"))
            runner.save(path, doc)
            args = ["barrage", "regress", str(FIXTURE), "--only", "T1", "--capture", str(path), "--out", tmp]
            result = cli.run(args)
            self.assertTrue(result["ok"])
            self.assertFalse(result["allVerified"])
            self.assertEqual(result["cases"][0]["status"], "synthetic")
            sealed = Path(result["folder"])
            self.assertEqual(len(list((sealed / "T1").glob("*.png"))), 2)
            Image.new("RGB", (64, 18), "black").save(root / "clean.png")
            with self.assertRaises(ValueError):
                cli.run(args)
            self.assertTrue(cli.run(["replay", str(sealed), "--out", tmp])["ok"])
            next((sealed / "T1").glob("*.png")).write_bytes(b"damaged")
            self.assertFalse(cli.run(["replay-check", str(sealed)])["ok"])

    def test_wrong_instance_and_missing_data_cannot_pass(self):
        doc = synthetic_capture(self.plan.trial("T2"))
        doc["synthetic"] = False
        observation(doc, 74)["visual"]["frame"] = 927
        observation(doc, 74).update(frameMs=12, networkBytes=800)
        result = compare(self.plan.trial("T2"), doc)
        self.assertEqual(result["actualDamageCount"], 0)
        self.assertEqual(
            (result["firstVisibleFrame"], result["frameSamples"], result["networkBytes"]), (927, 1, 800)
        )
        del observation(doc, 100)["laser"]
        result = compare(self.plan.trial("T2"), doc)
        self.assertIsNone(result["actualDamageCount"])
        self.assertEqual(result["status"], "insufficient")
        with self.assertRaises(RecipeError):
            compare(self.tr, doc)

    @unittest.skipUnless(importlib.util.find_spec("gamebridge"), "Standalone install")
    def test_existing_mcp_routes_without_a_world(self):
        from gamebridge.mcp import Server

        with (
            tempfile.TemporaryDirectory() as tmp,
            patch("gamebridge.mcp.root", return_value=Path(tmp) / "GameBridge"),
        ):
            scenarios = Path(tmp) / "BattleStudio/scenarios"
            scenarios.mkdir(parents=True)
            runner.save(scenarios / "refraction.json", self.suite)
            api = Server("offline")
            api.bridge = object()  # Fail on any accidental world operations.
            self.assertEqual(len(api.invoke("battle_check", {"suite": "refraction"})["cases"]), 5)
            r = api.invoke("battle_run", dict(suite="refraction", only=["T1"]))
            self.assertIsNone(r["cases"][0]["metrics"]["hpLost"])
            run = dict(run=r["run"])
            self.assertTrue(api.invoke("battle_audit", run)["ok"])
            self.assertEqual(api.invoke("battle_evidence", dict(run, case="T1"))["scope"], "barrage")
            self.assertEqual(api.invoke("battle_damage", run)["total"], 0)
            self.assertTrue(api.invoke("battle_replay_check", run)["ok"])
            self.assertTrue(api.invoke("battle_replay", run)["ok"])

    @unittest.skipUnless(importlib.util.find_spec("mcstudio"), "Standalone install")
    def test_joint_schedule_adapter(self):
        from mcstudio.combat.session import Session

        doc = source(self.tr)
        doc["events"]["fire"] = 100
        joint = Session(Path.cwd(), doc, adapters(doc["instance"], doc["seed"]))
        joint.prepare("preview", "wire")
        samples = joint.sample([113, 96, 100, 123])
        self.assertEqual(
            [s["tracks"][0]["sample"]["laser"]["attempt"] for s in samples], [True, False, True, False]
        )
        track = joint.registry.export(joint.tracks[0], "schedule")
        self.assertEqual(track["compiled"]["damage"], [100, 123])
        clock = dict(joint.meta, format="mcstudio.schedule/1", tracks=[track])
        plan = Plan(self.suite, clock=clock)
        self.assertEqual(plan.times["reset"], 113)
        self.assertEqual(plan.capture_revision, joint.revision)
