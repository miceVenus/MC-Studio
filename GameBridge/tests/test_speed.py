"""Time control contract shared by the four entry points. Real ticks live in examples/check_speed.py."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from gamebridge import cli, client, mcp
from gamebridge.experiment import Experiment, replay
from gamebridge.operations import check_fields, describe, step_timeout
from gamebridge.plans import load_plan, step_options, validate

JOB = "ab" * 16
UUID = "ec372e90-9386-4cc5-b704-25d22c16be66"


class SpeedContract(unittest.TestCase):
    def test_modes_and_wall_clock(self):
        for options in (
            {"speed": "max"},
            {"speed": 10},
            {"speed": 0.05},
            {"speed": 500},
            {"mode": "normal"},
            {"mode": "slow", "tps": 6},
            {"mode": "rate", "tps": 100},
            {"tps": 40},
            {"mode": "sprint"},
            {"timeout": 1.5},
            {"background": True},
        ):
            args = {"ticks": 2_400_000, **options}
            with self.subTest(options=options):
                check_fields("step", args)
                self.assertGreater(step_timeout(args), options.get("timeout", 0))
        self.assertGreater(step_timeout({"ticks": 600, "speed": 0.1}), 300)
        self.assertGreater(step_timeout({"ticks": 600, "mode": "slow"}), 120)
        self.assertFalse(describe()["speed"]["clientSynchronized"])
        check_fields(
            "step", {"ticks": 2, "continuous": True, "inputs": [{"at": 1, "action": "press", "key": "jump"}]}
        )

    def test_invalid_steps(self):
        for options in (
            {"speed": "automatic"},
            {"speed": True},
            {"speed": 0},
            {"speed": 501},
            {"speed": float("nan")},
            {"speed": 10**400},
            {"ticks": True},
            {"ticks": "5"},
            {"ticks": 36_001},
            {"ticks": 2_400_001, "speed": "max"},
            {"timeout": float("inf")},
            {"timeout": 0},
            {"mode": "rate"},
            {"tps": 0},
            {"tps": True},
            {"tps": -1},
            {"tps": 10001},
            {"tps": 20, "mode": "slow"},
            {"mode": "normal", "tps": 100},
            {"mode": "sprint", "tps": 200},
            {"speed": 2, "tps": 40},
            {"speed": 1, "mode": "normal"},
            {"scope": "client"},
            {"background": 1},
            {"continuous": True, "speed": 3},
            {"inputs": [], "continuous": True, "background": True},
        ):
            with self.subTest(options=options), self.assertRaises(ValueError):
                check_fields("step", {"ticks": 100, **options})

    def test_until(self):
        alternatives = [
            "boss.spawn",
            "entity.death",
            {
                "event": "damage",
                "type": "minecraft:cow",
                "data": {"kind": "fall"},
                "dimension": "minecraft:overworld",
                "actor": "falling",
                "uuid": UUID,
            },
            {"field": "healthRatio", "uuid": UUID, "compare": "lt", "value": 0.5},
            {"field": "alive", "actor": "observer", "value": True},
            {"field": "entityCount", "type": "minecraft:cow", "value": 1},
            {"field": "block", "pos": [-2, 207, 0], "value": "minecraft:smooth_stone"},
            {"field": "weather", "value": "thunder"},
            {"field": "dayTime", "compare": "ge", "value": 18000},
        ]
        for until in [alternatives, *alternatives]:
            check_fields("step", {"ticks": 20, "speed": "max", "until": until})
        for until in (
            [],
            "",
            ["death"] * 65,
            None,
            [False],
            {"event": "death", "data": 5},
            {"event": "join", "type": "cow"},
            {"event": "death", "uuid": "bad"},
            {"event": "death", "extra": 1},
            {"field": "health", "value": 0},
            {"field": "health", "actor": "x", "uuid": UUID, "value": 0},
            {"field": "alive", "actor": "x", "value": 0},
            {"field": "weather", "value": "rain", "compare": "lt"},
            {"field": "entityCount", "value": 0},
            {"field": "bad", "value": 7},
            {"field": "gameTime", "compare": [], "value": 0},
            {"field": "dayTime", "value": float("nan")},
            {"field": "block", "pos": [0, 0, 0.5], "value": "minecraft:stone"},
        ):
            with self.subTest(until=until), self.assertRaises(ValueError):
                check_fields("step", {"ticks": 200, "until": until})

    def test_speed_actions(self):
        check_fields("speed", {"action": "status"})
        check_fields("speed", {"action": "cancel", "jobId": JOB})
        for opts in [
            {"action": "set"},
            {"action": "cancel", "jobId": "../a"},
            {"action": "status", "jobId": 10**31},
            {},
        ]:
            with self.assertRaises(ValueError):
                check_fields("speed", opts)

    def test_python_cli_and_mcp(self):
        b = client.Bridge.__new__(client.Bridge)
        b.call = Mock()
        with patch.object(cli, "Bridge", return_value=b):
            cli.run(["step", "6500", "speed=max", "until=boss.spawn"])
            b.call.assert_called_with("step", ticks=6500, speed="max", until="boss.spawn")
            cli.run(["speed", "start", "ticks=24000"])
            b.call.assert_called_with("step", ticks=24000, speed="max", background=True)
            cli.run(["speed", "status", f"jobId={JOB}"])
            b.call.assert_called_with("speed", action="status", jobId=JOB)
            cli.run(["speed", "cancel"])
            b.call.assert_called_with("speed", action="cancel")
        b.step(ticks=6000, speed=10, until=["entity.death"], timeout=30)
        b.call.assert_called_with("step", ticks=6000, speed=10, until=["entity.death"], timeout=30)
        server = mcp.Server("speedtest")
        server.bridge = b
        server.invoke("lab_step", {"ticks": 40, "mode": "rate", "tps": 100})
        b.call.assert_called_with("step", ticks=40, mode="rate", tps=100)
        server.invoke("lab_speed", {"action": "cancel", "jobId": JOB})
        b.call.assert_called_with("speed", action="cancel", jobId=JOB)
        with self.assertRaises(ValueError):
            server.invoke("lab_step", {"ticks": 20, "inputs": []})

    def test_mcp_reports_incomplete_step(self):
        server = mcp.Server("speedtest")
        server.bridge = Mock()
        server.bridge.call.return_value = {"ok": False, "reason": "tick_limit", "executedTicks": 15}
        response = server.receive(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": "lab_step", "arguments": {"ticks": 15, "until": "boss.spawn"}},
            }
        )
        server.bridge.call.assert_called_once_with("step", ticks=15, mode="normal", until="boss.spawn")
        self.assertTrue(response["result"]["isError"])
        self.assertIn("tick_limit", response["result"]["content"][0]["text"])

    def test_experiment_does_not_implicitly_cancel_a_step(self):
        b = Mock()
        b.call.return_value = {"profile": "minimal", "level": "GB_clock", "activeStep": {"jobId": JOB}}
        exp = Experiment(b, {}, Path("."))
        with self.assertRaisesRegex(ValueError, "active step"):
            exp.session()
        b.call.assert_called_once_with("status")

    def test_experiment_does_not_consume_failures(self):
        example = load_plan(Path(__file__).parents[1] / "examples/sprint.yaml")
        self.assertEqual(step_options("accelerate", {"ticks": 2})["speed"], "max")
        for action in ("step", "accelerate"):
            with self.assertRaises(ValueError):
                validate(
                    {
                        "dimension": "minecraft:overworld",
                        "steps": [{action: {"ticks": 20, "background": True}}],
                    }
                )
        b = Mock()
        b.call.return_value = {"ok": False, "stopReason": "tick_limit", "executedTicks": 100}
        exp = Experiment(b, example, Path("."))
        exp.report["steps"].append({})
        with self.assertRaisesRegex(ValueError, "tick_limit"):
            exp.action("accelerate", {"ticks": 100, "until": "boss.spawn"})
        b.call.assert_called_once_with("step", speed="max", ticks=100, until=["boss.spawn"])
        self.assertEqual(exp.report["steps"][0]["result"], b.call.return_value)

    def test_interrupt_cancels_only_the_submitted_job(self):
        with tempfile.TemporaryDirectory() as name, patch.object(client, "alive", return_value=True):
            b = client.Bridge.__new__(client.Bridge)
            b.run = b.io = Path(name)
            b.meta = {"pid": 1, "session": "test"}
            b.timeout = 1
            client.write(b.run / "instance.json", b.meta)
            client.write(b.io / "ready.json", {})
            with self.assertRaisesRegex(client.BridgeError, "restart"):
                b.step(100, speed="max")
            client.write(b.io / "ready.json", {"capabilities": {"speed": {"installed": True}}})
            for err, expected in ((TimeoutError, client.BridgeError), (KeyboardInterrupt, KeyboardInterrupt)):
                b._wait_reply = Mock(side_effect=err)
                b.cancel_step = Mock()
                with self.assertRaises(expected):
                    b.step(100, speed="max")
                token = b._wait_reply.call_args.args[2]
                b.cancel_step.assert_called_once_with(token)
                self.assertFalse(list(b.io.glob("*.req")))
            b._recording = []
            with self.assertRaisesRegex(client.BridgeError, "synchronous"):
                b.start_step(500)

    def test_replay_stops_at_time_control_failure(self):
        with tempfile.TemporaryDirectory() as d, patch("gamebridge.experiment.signature", return_value={}):
            path = Path(d) / "inputs.json"
            doc = {
                "format": "gamebridge.inputs/1",
                "environment": {},
                "commands": [{"op": "step", "ticks": 30, "speed": "max"}, {"op": "step", "ticks": 1}],
            }
            client.write(path, doc)
            b = Mock()
            b.call.return_value = {"ok": False, "reason": "timeout"}
            result = replay(b, path)
            self.assertFalse(result["ok"])
            self.assertEqual(len(result["outputs"]), 1)
            b.call.assert_called_with("input", action="clear")
            doc["commands"][0]["background"] = True
            client.write(path, doc)
            with self.assertRaisesRegex(ValueError, "synchronous"):
                replay(b, path)
