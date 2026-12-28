"""GameBridge protocol fixtures. Never open a save or connect to a process."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from blockstudio import (
    Scene,
    StudioError,
    audit_journey,
    bridge_plan,
    check_playtest,
    compare_playtests,
    playtest,
    playtest_suite,
    request,
)
from blockstudio.analysis import _png
from blockstudio.common import load, save
from blockstudio.journey_bridge import _signed
from blockstudio.mcp import Workspace

OFFSET = (10, 126, 0)


def road(obstacle=False):
    s = Scene("lab:road", (9, 6, 5), origin=(-10, 0, -3))
    s.box((0, 0, 0), (8, 0, 4), "minecraft:stone")
    s.block((8, 2, 2), "minecraft:sea_lantern")
    if obstacle:
        s.group("room").box((5, 1, 2), (5, 4, 2), "minecraft:red_concrete", uid="wall")
    c = s.compile()
    cfg = {
        "id": "door",
        "space": "local",
        "dimension": "lab:test",
        "from": [0, 1, 2],
        "to": [4, 1, 2],
        "modes": {"walk": {"engine": "tiles"}},
        "start_mode": "walk",
        "goal_mode": "walk",
    }
    return c, bridge_plan(audit_journey(c, cfg))


class Lab:
    def __init__(self, folder, session="test"):
        self.folder = folder
        self.log = []
        self.tick = 0
        self.session = session
        self.frozen = False
        self.held = set()
        self.xyz = [0.5, 127, -0.5]
        self.auto = True
        self.jump = 12
        self.yaw = 45
        self.photo_error = False
        self.stuck = False
        self.lag = False
        self.actor = "follow"
        self.telemetry = True
        self.speed = 0.25
        self.on_step = lambda: None
        self.hits = False
        self.hp = 20
        self.flying = False

    def call(self, method, **args):
        self.log.append((method, args))
        if method == "status":
            if not self.frozen and "forward" in self.held:
                self.advance(2)
            return {
                "session": self.session,
                "level": "demo",
                "dimension": "lab:test",
                "observer": "p",
                "tick": self.tick + 101,
                "blockOrigin": [100, 10, 100],
                "frozen": self.frozen,
                "observerWorld": [0.5, 127, -0.5] if self.lag else list(self.xyz),
            }
        if method == "observe":
            player = {
                "worldPos": list(self.xyz),
                "uuid": "p",
                "hp": self.hp,
                "held": ["key." + k for k in self.held],
                "yaw": self.yaw,
                "pitch": 0,
                "sprinting": "sprint" in self.held,
                "onGround": True,
                "passenger": False,
                "flying": self.flying,
            }
            if self.telemetry:
                player.update(
                    autoJump=self.auto,
                    jumpCount=self.jump,
                    horizontalCollision=self.hits,
                    verticalCollision=True,
                    verticalCollisionBelow=not self.hits,
                )
            return {"dimension": "lab:test", "player": player}
        if method == "settings":
            if not self.telemetry:
                return {}
            self.auto = args.get("autoJump", self.auto)
            return {"autoJump": self.auto}
        if method == "input":
            key = args.get("key")
            if args["action"] == "press":
                self.held.add(key)
            elif args["action"] == "release":
                self.held.discard(key)
            elif args["action"] == "clear":
                self.held.clear()
            elif args["action"] == "aim":
                self.yaw = args["yaw"]
            else:
                raise AssertionError(args)
        elif method == "freeze":
            self.frozen = True
        elif method == "resume":
            self.frozen = False
        elif method == "photo":
            assert self.frozen and not self.held
            if self.photo_error:
                raise RuntimeError("camera unavailable")
            return {"file": save(self.folder / (args["name"] + ".png"), _png(1, 1, [bytes([10, 20, 30])]))}
        elif method == "entity":
            if self.actor == "gone":
                return {"entities": [], "dimension": "lab:test"}
            p = [0.5, 127, -0.5] if self.actor == "idle" else list(self.xyz)
            p[0] -= 1
            return {
                "dimension": "lab:test",
                "entities": [
                    {
                        "type": "test:mob",
                        "uuid": "mob" if self.actor != "swap" else "new",
                        "alive": True,
                        "ai": True,
                        "targetUUID": "p",
                        "worldPos": p,
                    }
                ],
            }
        elif method != "camera":
            raise AssertionError(method)
        return {}

    def step(self, count, continuous):
        assert self.frozen and continuous
        return self.advance(count)

    def advance(self, count):
        self.tick += count
        if "forward" in self.held and not self.stuck:
            self.xyz[0] += self.speed * count
        self.on_step()
        return {"ticks": count}


class Playtest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.lab = Lab(self.root)
        self.scene, self.plan = road()
        self.case = {"id": "bridge", "mode": "forward_only"}

    def run_case(self, mode="forward_only", *, folder="run", baseline=None, **options):
        cfg = {**self.case, "mode": mode, **options}
        run = playtest(
            self.lab,
            self.plan,
            cfg,
            execute=True,
            output=self.root / folder,
            scene=self.scene,
            offset=OFFSET,
            baseline=baseline,
        )
        self.assertTrue(check_playtest(self.plan, self.root / folder, scene=self.scene)["consistent"])
        return run

    def test_preflight_pure_walk_inputs_and_replay(self):
        check = playtest(self.lab, self.plan, self.case, offset=OFFSET)
        self.assertTrue(check["ready"])
        self.assertEqual([m for m, _ in self.lab.log], ["status", "observe"])
        result = self.run_case()
        self.assertTrue(result["passed"])
        self.assertEqual(result["metrics"]["jumps"], 0)
        self.assertEqual(result["metrics"]["head_hits"], 0)
        self.assertEqual([a["action"] for a in result["inputs"]], ["aim", "press", "clear"])
        self.assertEqual(result["inputs"][1]["key"], "forward")
        self.assertTrue(self.lab.auto)
        self.assertFalse(self.lab.held or self.lab.frozen)
        self.assertTrue((self.root / "run/preview.html").is_file())
        self.assertFalse((self.root / "run/failure.png").exists())
        self.assertNotIn("photo", [m for m, _ in self.lab.log])
        with self.assertRaises(StudioError):
            playtest(self.lab, self.plan, dict(self.case, auto_jump=True), offset=OFFSET)

    def test_stall_evidence_is_bounded_and_preserves_original_pause(self):
        self.lab.frozen = True
        self.lab.stuck = True
        result = self.run_case(max_stuck_ticks=40, failure_capture={"history_seconds": 1})
        self.assertEqual(result["failure"]["code"], "stalled")
        issue = load(self.root / "run/failure.json")
        self.assertEqual(issue["world"], [-9.5, 1, -0.5])
        self.assertTrue(issue["nearby"][0]["node"])
        self.assertEqual(issue["from_tick"], 20)
        self.assertEqual(issue["history"]["trace"][0]["tick"], 20)
        self.assertEqual(issue["history"]["trace"][0]["held"], ["forward"])
        self.assertTrue((self.root / "run/failure.png").is_file())
        self.assertTrue(self.lab.frozen and self.lab.auto)
        self.assertFalse(self.lab.held)

    def test_no_telemetry_never_certifies_zero_jumps(self):
        self.lab.telemetry = False
        self.lab.photo_error = True
        result = self.run_case()
        self.assertTrue(result["reached"])
        self.assertEqual(result["outcome"], "unverified")
        self.assertEqual(result["unverified"], ["auto_jump", "jumps"])
        self.assertIsNone(result["metrics"]["jumps"])
        self.assertEqual(result["metrics"]["jump_inputs"], 0)
        self.assertIn("camera unavailable", result["failure"]["photo_error"])
        self.assertFalse(self.lab.held)

    def test_paused_steps_are_separate_from_realtime_baselines(self):
        previous = self.run_case(clock="stepped")
        self.assertTrue(previous["passed"])
        self.assertEqual(previous["metrics"]["ticks"], self.lab.tick)
        self.lab = Lab(self.root)
        with self.assertRaises(StudioError):
            self.run_case(folder="new", baseline=previous)
        self.assertNotIn("input", [m for m, _ in self.lab.log])

    def test_input_error_restores_state_and_preserves_original_evidence(self):
        def fail():
            raise RuntimeError("movement interrupted")

        self.lab.on_step = fail
        with patch("blockstudio.playtest_review._overlay", side_effect=RuntimeError("no 3D")):
            result = self.run_case()
        self.assertEqual(result["failure"]["code"], "bridge")
        self.assertIn("movement interrupted", result["failure"]["message"])
        self.assertEqual(load(self.root / "run/review-errors.json")["preview.html"], "no 3D")
        self.assertTrue((self.root / "run/failure.png").is_file())
        self.assertTrue((self.root / "run/index.html").is_file())
        self.assertFalse(self.lab.frozen or self.lab.held)
        self.assertTrue(self.lab.auto)

    def test_failed_arrival_regression_and_replay_error_location(self):
        previous = self.run_case()
        self.lab = Lab(self.root)
        self.lab.stuck = True
        result = self.run_case(folder="wall", baseline=previous)
        self.assertTrue(result["regression"]["regressed"])
        self.assertEqual(
            load(self.root / "wall/comparison.json")["reasons"], ["lost_acceptance", "lost_arrival"]
        )
        result["failure"]["world"][0] += 1
        del result["revision"]
        with self.assertRaises(StudioError):
            check_playtest(self.plan, _signed(result))

    def test_in_memory_baseline_and_continuous_forward_proof(self):
        before = self.run_case()
        self.lab = Lab(self.root)
        self.lab.speed = 0.125
        after = playtest(
            self.lab, self.plan, self.case, execute=True, offset=OFFSET, baseline=before, max_extra_ticks=1
        )
        self.assertEqual(after["regression"]["reasons"], ["slower"])
        self.assertTrue(check_playtest(self.plan, after)["passed"])
        save(self.root / "slower.json", after)
        enforced = request(
            {
                "command": "playtest-check",
                "args": [str(self.root / "run/plan.json"), str(self.root / "slower.json")],
                "options": {"enforce": True},
            }
        )
        self.assertFalse(enforced["ok"])
        self.assertEqual(enforced["regression"]["reasons"], ["slower"])
        after["trace"][2]["held"] = []
        del after["revision"]
        with self.assertRaises(StudioError):
            check_playtest(self.plan, _signed(after))

    def test_cue_must_be_visible_before_gate(self):
        gate = {"id": "room", "box": [-9, 1, -1, -8, 2, 0], "cue": "exit"}
        lamp = {"id": "exit", "at": [-2, 2, -1]}
        self.assertTrue(self.run_case("explore", gates=[gate], landmarks=[lamp])["passed"])
        self.lab = Lab(self.root)
        late = self.run_case("explore", folder="late", gates=[gate], landmarks=[dict(lamp, start=3)])
        self.assertEqual(late["failure"]["code"], "unseen_approach")
        self.assertEqual(late["failure"]["gate"], "room")

    def test_real_jump_even_without_input_and_head_collision(self):
        self.lab.on_step = lambda: setattr(self.lab, "jump", 13)
        result = self.run_case()
        self.assertEqual(result["failure"]["code"], "max_jumps")
        self.assertEqual(result["metrics"]["jump_inputs"], 0)
        self.lab = Lab(self.root)
        self.lab.on_step = lambda: setattr(self.lab, "hits", True)
        result = self.run_case("walk", folder="head", max_head_hits=0)
        self.assertEqual(result["failure"]["code"], "max_head_hits")
        self.assertEqual(result["metrics"]["wall_hits"], 1)

    def test_session_loss_or_server_lag_never_confirms_arrival(self):
        self.lab.on_step = lambda: setattr(self.lab, "session", "other")
        result = self.run_case(failure_capture={"screenshot": False})
        self.assertEqual(result["failure"]["code"], "context_changed")
        self.assertFalse(self.lab.held)
        self.lab = Lab(self.root)
        self.lab.lag = True
        result = self.run_case("walk", folder="lag", max_ticks=12)
        self.assertFalse(result["reached"])
        self.assertFalse(result["passed"])

    def test_heading_sprint_and_invalid_start(self):
        self.lab.on_step = lambda: setattr(self.lab, "yaw", 0)
        self.assertEqual(self.run_case()["failure"]["code"], "heading_changed")
        self.lab = Lab(self.root)
        self.assertTrue(self.run_case("sprint", folder="sprint")["metrics"]["sprinted"])
        self.lab = Lab(self.root)
        self.lab.held.add("attack")
        with self.assertRaises(StudioError):
            self.run_case(folder="conflict")
        self.assertNotIn("input", [m for m, _ in self.lab.log])

    def test_exploration_and_sight_checks_include_blocker(self):
        gate = {"id": "room", "box": [-9, 1, -1, -8, 2, 0]}
        self.assertTrue(self.run_case("explore", gates=[gate])["passed"])
        self.lab = Lab(self.root)
        gate["box"] = [80, 1, 80, 81, 2, 81]
        bad = self.run_case("explore", folder="wrong", gates=[gate])
        self.assertEqual(bad["failure"]["code"], "missed_gate")
        landmark = {"id": "exit", "at": [-2, 2, -1]}
        self.lab = Lab(self.root)
        self.lab.yaw = -90
        self.assertTrue(self.run_case("sight", landmarks=[landmark], folder="open")["passed"])
        self.lab = Lab(self.root)
        self.lab.yaw = -90
        self.scene, self.plan = road(True)
        closed = self.run_case("sight", landmarks=[landmark], folder="closed")
        self.assertEqual(closed["failure"]["code"], "unseen_landmark")
        self.assertEqual(closed["landmarks"]["exit"]["last_miss"]["blocker"]["node"], "room/@wall")

    def test_chase_and_escape(self):
        target = {"id": "guard"}
        self.assertTrue(self.run_case("chase", target=target)["passed"])
        self.lab = Lab(self.root)
        self.lab.actor = "idle"
        self.assertEqual(
            self.run_case("chase", folder="lost", target=target, max_gap=2, max_lag_ticks=2)["failure"][
                "code"
            ],
            "lost_pursuer",
        )
        self.lab = Lab(self.root)
        self.lab.actor = "idle"
        self.assertTrue(self.run_case("escape", folder="safe", target=target, escape_distance=4)["passed"])
        self.lab = Lab(self.root)
        self.assertEqual(
            self.run_case("escape", folder="risk", target=target)["failure"]["code"], "unsafe_exit"
        )
        self.lab = Lab(self.root)
        self.lab.on_step = lambda: setattr(self.lab, "actor", "swap")
        self.assertEqual(
            self.run_case("chase", folder="swap", target=target)["failure"]["code"], "target_replaced"
        )

    def test_baseline_mcp_cli_and_tamper(self):
        before = self.run_case()
        self.lab = Lab(self.root)
        self.scene, self.plan = road(True)
        self.lab.speed = 0.125
        after = self.run_case(folder="after", baseline=before)
        result = compare_playtests(before, after, max_extra_ticks=2)
        self.assertTrue(result["regressed"])
        self.assertFalse(result["same_map"])
        self.assertTrue((self.root / "after/comparison.json").is_file())
        ws = Workspace(self.root)
        self.assertTrue(
            ws.call("check_playtest", {"plan": "after/plan.json", "receipt": "after"})["consistent"]
        )
        self.assertTrue(
            ws.call("compare_playtests", {"before": "run", "after": "after", "max_extra_ticks": 2})[
                "regressed"
            ]
        )
        self.assertFalse(
            request(
                {
                    "command": "playtest-compare",
                    "args": [str(self.root / "run"), str(self.root / "after")],
                    "options": {"enforce": True, "max_extra_ticks": 2},
                }
            )["ok"]
        )
        after["trace"][-1]["server_feet"][0] -= 3
        with self.assertRaises(StudioError):
            check_playtest(self.plan, after)
        del after["revision"]
        with self.assertRaises(StudioError):
            check_playtest(self.plan, _signed(after))

    def test_suite_and_incompatible_baseline(self):
        entries = [
            {
                "bridge": Lab(self.root, name),
                "plan": self.plan,
                "spec": dict(self.case, id=name),
                "offset": OFFSET,
            }
            for name in ("a", "b")
        ]
        self.assertTrue(playtest_suite(entries)["ready"])
        self.assertTrue(playtest_suite(entries, execute=True, output=self.root / "set")["passed"])
        with self.assertRaises(StudioError):
            compare_playtests(self.root / "set/case-000", self.root / "set/case-001")
        with self.assertRaises(StudioError):
            playtest_suite([entries[0], entries[0]])
