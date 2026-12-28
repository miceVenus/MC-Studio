import copy
import json
import tempfile
import unittest
from pathlib import Path

from battlestudio import combat, comparison, dungeon
from battlestudio.cli import run

SCENARIOS = Path(__file__).resolve().parents[1] / "scenarios"


class FakeBridge:
    def __init__(self, steps=(), outcome="win"):
        self.actions = []
        self.steps = iter(steps)
        self.outcome = outcome
        self.last_receipt = {"seq": 2}
        self.extra = []
        self.elapsed = 0

    def call(self, op, **kwargs):
        if op == "events":
            return {"rows": self.extra, "droppedFromWindow": 0}
        action = kwargs["action"]
        self.actions.append((op, action))
        if action == "start":
            return {"uuid": "locked", "playerHp": 20}
        if action == "stop":
            self.last_receipt = {"seq": 6}
            return {
                "outcome": self.outcome,
                "targetUUID": "locked",
                "ticks": self.elapsed,
                "foodConsumed": 0,
                "hp": 20,
            }
        if action == "release":
            return {"released": True}
        return {}

    def step(self, ticks, *, continuous, until):
        assert continuous and combat.END in until
        step = next(self.steps)
        if isinstance(step, Exception):
            raise step
        self.elapsed += step["ticks"]
        if "match" in step:
            step["match"].setdefault("seq", 6 if step["match"]["event"] == combat.END else 3)
        return step


def plan(**options):
    return {"dimension": "minecraft:overworld", "steps": [{"bot": {"target": "boss", **options}}]}


class TestBot(unittest.TestCase):
    def test_examples_and_legacy(self):
        for example in SCENARIOS.glob("bot_*.yaml"):
            with self.subTest(path=example):
                result = run(["check", str(example), "--expand"])
                self.assertTrue(result["ok"])
                if example.stem != "bot_loadout":
                    self.assertEqual(["battlestudio"], result["requires"])
        old = run(["check", str(SCENARIOS / "arrow_dodge.yaml")])
        self.assertNotIn("requires", old)
        self.assertNotIn("bots", old)

    def test_presets(self):
        expected = {
            "melee": [],
            "shield": ["shield"],
            "archer": ["bow"],
            "dodge_melee": ["strafe"],
            "cover_archer": ["seek_cover", "bow"],
        }
        for name, flags in expected.items():
            c = combat.configuration({"target": "boss", "style": name})
            for key in ("bow", "shield", "strafe", "seek_cover"):
                self.assertEqual(c[key], key in flags)
        for level, reaction in [("beginner", 12), ("normal", 7), ("expert", 3)]:
            self.assertEqual(
                combat.configuration({"target": "boss", "level": level})["reaction_ticks"], reaction
            )

    def test_invalid_bot_spec(self):
        for invalid in (
            {"target": "observer"},
            {"target": "../../bad"},
            {"style": "give"},
            {"level": []},
            {"timeout": True},
            {"timeout": 0},
            {"seed": -1},
            {"attack": True},
            {"combat": {"aim_error": float("nan")}},
            {"defense": {"reaction_ticks": 1.5}},
            {"defense": {"mistake_chance": 1.2}},
            {"defense": {"dodge": "teleport"}},
            {"style": "archer", "defense": {"shield": True}},
            {"defense": {"senses": ["unknown"]}},
            {"survival": {"eat_below": 0.5}},
            {"survival": {"food_slot": 10}},
            {"survival": {"food_slot": 1}, "combat": {"weapon_slot": 1}},
            {"warnings": [{"event": combat.END}]},
            {"warnings": [{"event": "cast", "where": {"data": []}}]},
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                combat.validate_plan(plan(**invalid))

    def test_mixed_plan_validates_regular_steps(self):
        p = plan()
        p["steps"].append({"teleport": [1, 2]})
        with self.assertRaises(ValueError):
            combat.validate_plan(p)
        p = plan()
        p["steps"][0]["spawn"] = {}
        with self.assertRaises(ValueError):
            combat.validate_plan(p)

    def test_warning_filters_target_uuid_and_cue(self):
        rule = {"event": "timeline", "where": {"data.cue.action": "warning"}}
        row = {"event": "timeline", "actor": "boss", "uuid": "locked", "data": {"cue": {"action": "warning"}}}
        self.assertTrue(combat.matches(rule, row, "locked"))
        self.assertFalse(combat.matches(rule, row, "new"))
        self.assertFalse(combat.matches(rule, dict(row, data={}), "locked"))
        client = dict(row, uuid="player", data={**row["data"], "entityUUID": "locked"})
        self.assertTrue(combat.matches(rule, client, "locked"))
        bot = {"target": "boss", "warnings": [rule]}
        b = FakeBridge(
            [
                {"ticks": 5, "match": dict(row, uuid="other")},
                {"ticks": 4, "match": row},
                {"ticks": 12, "match": {"event": combat.END}},
            ]
        )
        out = combat.fight(b, "boss", bot, {})
        self.assertEqual(1, b.actions.count(("plugin", "warn")))
        self.assertEqual(out["outcome"], "win")
        self.assertTrue(out["released"])
        self.assertEqual((out["startSeq"], out["endSeq"]), (2, 6))

    def test_error_and_target_loss_release_keys(self):
        for error in (RuntimeError("disconnected"), {"ticks": 0}, {"ticks": 1}):
            b = FakeBridge([error], "target_lost")
            partial = {}
            with self.assertRaises((RuntimeError, ValueError)):
                combat.fight(b, "boss", {"target": "boss"}, partial)
            self.assertEqual(b.actions[-2:], [("plugin", "stop"), ("plugin", "release")])
            self.assertTrue(partial["released"])

    def test_timeout_is_a_valid_combat_outcome(self):
        b = FakeBridge([{"ticks": 40}], "timeout")
        self.assertEqual(combat.fight(b, "boss", {"target": "boss", "timeout": 40}, {})["outcome"], "timeout")

    def test_death_and_sound_same_tick(self):
        b = FakeBridge([{"ticks": 4, "match": {"event": "sound", "data": {}}}])
        b.extra = [{"event": combat.END, "seq": 5}]
        cfg = {"target": "boss", "warnings": [{"event": "sound", "actor": "any"}]}
        result = combat.fight(b, "boss", cfg, {})
        self.assertEqual((result["ticks"], result["endSeq"]), (4, 5))
        self.assertNotIn(("plugin", "warn"), b.actions)


class TestComparison(unittest.TestCase):
    def test_strategy_matrix_is_independent(self):
        source = plan()
        p = copy.deepcopy(source)
        a, b = comparison.variants(p, ["shield", "archer"], 1, 2)
        self.assertEqual(source, p)
        self.assertEqual(combat.bots(a)[0]["combat"]["weapon_slot"], 1)
        self.assertEqual(combat.bots(b)[0]["combat"]["weapon_slot"], 2)
        c = comparison.seeded(b, 400)
        self.assertEqual(combat.bots(c)[0]["seed"], 400)
        self.assertNotIn("seed", combat.bots(b)[0])
        with self.assertRaises(ValueError):
            comparison.variants(source, ["melee", "melee"])

    def row(self, outcome="win", baseline="matched", passed=True):
        f = combat.fight(FakeBridge([{"ticks": 40}], outcome), "boss", {"target": "boss"}, {})
        r = {
            "experiment": {"fights": [dict(f, trace=2)]},
            "baseline": {"state": baseline},
            "ok": passed,
            "strategy": 0,
        }
        hit = {"segment": 2, "seq": 4, "target": "observer", "hpLost": 3}
        comparison.collect(
            r, [hit, dict(hit, seq=1), dict(hit, seq=8), dict(hit, target="boss"), dict(hit, segment=1)]
        )
        return r

    def test_baselines_damage_scope_and_denominator(self):
        loss = self.row("loss", passed=False)
        loss["failedAssertionAfterFight"] = True
        rows = [
            self.row(),
            loss,
            self.row("timeout"),
            self.row("mutual"),
            self.row(baseline="different"),
            self.row(baseline="unknown"),
            self.row(passed=False),
        ]
        s = comparison.summarize(0, rows, {"target": "boss"})
        self.assertEqual(s["comparable"], 4)
        self.assertEqual(s["excluded"], 3)
        self.assertEqual(s["meanObservedLoss"], 3)
        self.assertEqual(s["winRate"], 0.25)
        self.assertEqual(s["meanKillTicks"], 40)
        self.assertIsNone(comparison.summarize(0, rows[-2:], {"target": "boss"})["winRate"])

    def test_html_and_unknown_damage(self):
        r = self.row()
        comparison.collect(r, [{"segment": 2, "seq": 4, "target": "observer", "hpLost": None}])
        s = comparison.summarize(0, [r], {"target": "boss"})
        self.assertEqual(s["noObservedDamageWins"], 0)
        self.assertEqual(s["unresolvedHits"], 1)
        result = {"snapshot": "</h1><script>x</script>", "runs": [r], "summary": [s], "strategies": ["a"]}
        result["findings"] = comparison.findings(result)
        with tempfile.TemporaryDirectory() as tmp:
            comparison.render(result, Path(tmp))
            self.assertNotIn("<script>x", Path(tmp, "index.html").read_text("utf8"))
            json.dumps(result, allow_nan=False)

    def test_findings_require_paired_seeds(self):
        left = [dict(self.row("loss"), seed=i) for i in range(3)]
        right = [dict(self.row(), strategy=1, seed=i) for i in range(1, 4)]
        r = {
            "strategies": ["same.yaml", "same.yaml"],
            "runs": left + right,
            "summary": [
                comparison.summarize(0, left, {"style": "melee"}),
                comparison.summarize(1, right, {"style": "archer"}),
            ],
        }
        self.assertFalse(comparison.findings(r))
        right[-1]["seed"] = 0
        self.assertEqual(len(comparison.findings(r)), 1)
        right[-1]["baseline"]["state"] = "different"
        self.assertFalse(comparison.findings(r))

    def test_failure_before_target_binding_has_no_combat_stats(self):
        row = {"experiment": {"fights": [{"trace": None}], "failure": "missing target"}}
        comparison.collect(row, [])
        self.assertFalse(comparison.comparable(row))
        self.assertNotIn("observedCombatLoss", row)

    def test_unavailable_plugin_before_setup(self):
        class Bare:
            def call(self, op):
                self.op = op
                return {}

        try:
            import gamebridge.experiment  # noqa: F401
        except ModuleNotFoundError:
            self.skipTest("GameBridge not installed")
        b = Bare()
        with self.assertRaisesRegex(ValueError, "CombatBot missing"):
            dungeon.run(b, plan())
        self.assertEqual(b.op, "status")
