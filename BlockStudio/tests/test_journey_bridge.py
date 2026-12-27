"""Strict GameBridge fixture, deliberately without game commands, placement, or teleport methods."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from blockstudio import Scene, StudioError, audit_journey, bridge_plan, follow_route, request, verify_run
from blockstudio.mcp import Workspace


class Lab:
    def __init__(self):
        self.log = []
        self.tick = 100
        self.pos = [11.5, 71, -0.5]
        self.riding = False
        self.stuck = False
        self.lag = False
        self.held = []
        self.hit = {}
        self.dimension = "minecraft:overworld"

    def call(self, method, **args):
        self.log.append((method, args))
        if method == "status":
            return {
                "session": "lab",
                "level": "new",
                "dimension": self.dimension,
                "observer": "sample",
                "blockOrigin": [-30, 60, -30],
                "tick": self.tick,
                "frozen": True,
                "observerWorld": [11.5, 71, -0.5] if self.lag else list(self.pos),
            }
        if method == "observe":
            return {
                "dimension": self.dimension,
                "player": {
                    "uuid": "sample",
                    "hp": 20,
                    "onGround": True,
                    "passenger": self.riding,
                    "worldPos": list(self.pos),
                    "held": self.held,
                    "yaw": -90,
                    "pitch": 0,
                    "crosshair": self.hit,
                },
            }
        if method == "input":
            self.tick += 1
            if args["action"] == "hold":
                if args["key"] == "sneak":
                    self.riding = False
                elif args["key"] == "forward" and not self.stuck:
                    self.pos[0] += 1
            if args["action"] == "click":
                self.riding = True
                self.pos[0] += 2
        elif method == "photo":
            return {"file": "frame.png"}
        elif method not in ("camera", "resume", "freeze"):
            raise AssertionError(method)
        return {}


def road():
    s = Scene("test:road", (3, 5, 1), origin=(1, 1, -1))
    s.box((0, 0, 0), (2, 0, 0), "minecraft:stone")
    return audit_journey(
        s.compile(),
        {
            "id": "road",
            "dimension": "minecraft:overworld",
            "space": "local",
            "from": [0, 1, 0],
            "to": [2, 1, 0],
            "start_mode": "walk",
            "goal_mode": "walk",
            "modes": {"walk": {}},
        },
    )


def crossing():
    s = Scene("test:ship", (6, 5, 3), origin=(1, 1, -2))
    s.box((0, 0, 0), (5, 0, 2), "minecraft:water")
    s.block((0, 0, 1), "minecraft:stone")
    s.block((5, 0, 1), "minecraft:stone")
    return bridge_plan(
        audit_journey(
            s.compile(),
            {
                "id": "channel",
                "space": "local",
                "from": [0, 1, 1],
                "to": [5, 1, 1],
                "modes": {"walk": {}, "boat": {}},
                "start_mode": "walk",
                "goal_mode": "walk",
                "itinerary": ["walk", "boat", "walk"],
                "transfers": [
                    {
                        "id": "on",
                        "from": "walk",
                        "to": "boat",
                        "at": [0, 1, 1],
                        "exit": [2, 1, 1],
                        "action": "board",
                    },
                    {
                        "id": "off",
                        "from": "boat",
                        "to": "walk",
                        "at": [3, 1, 1],
                        "exit": [5, 1, 1],
                        "action": "leave",
                    },
                ],
            },
        )
    )


OFFSET = (10, 69, 0)


class JourneyBridge(unittest.TestCase):
    def test_preflight_does_not_touch_input_or_shift_implicitly(self):
        b = Lab()
        plan = bridge_plan(road())
        self.assertFalse(follow_route(b, plan)["ready"])
        self.assertTrue(follow_route(b, plan, offset=OFFSET)["ready"])
        with self.assertRaises(StudioError):
            follow_route(b, plan, execute=True)
        b.held = ["key.jump"]
        with self.assertRaises(StudioError):
            follow_route(b, plan, offset=OFFSET, execute=True)
        b.dimension = "minecraft:the_end"
        with self.assertRaises(StudioError):
            follow_route(b, plan, offset=OFFSET, execute=True)
        self.assertEqual(set(m for m, _ in b.log), {"observe", "status"})

    def test_follow_actual_offsets_photos_and_signed_receipt(self):
        b = Lab()
        with TemporaryDirectory() as tmp:
            base = Path(tmp)
            plan = bridge_plan(road(), base / "plan.json")
            receipt = follow_route(b, plan, offset=OFFSET, execute=True, photos=[1], output=base / "run.json")
            self.assertTrue(receipt["passed"])
            self.assertEqual(receipt["checkpoints"][1]["photo"], "frame.png")
            self.assertEqual([p["action"] for p in receipt["pulses"]], ["forward", "forward"])
            self.assertEqual(b.log[-2:], [("input", {"action": "clear"}), ("freeze", {})])
            self.assertTrue(verify_run(plan, receipt)["passed"])
            self.assertEqual(
                request(
                    {"command": "journey-check", "args": [str(base / "plan.json"), str(base / "run.json")]}
                )["nodes"],
                3,
            )
            self.assertTrue(
                Workspace(base).call("verify_journey_run", {"plan": "plan.json", "receipt": "run.json"})[
                    "passed"
                ]
            )
            receipt["checkpoints"].pop()
            with self.assertRaises(StudioError):
                verify_run(plan, receipt)
            plan["nodes"][0]["feet"][0] += 1
            with self.assertRaises(StudioError):
                follow_route(b, plan)
            report = road()
            report["nodes"][1]["world"][0] = 900
            with self.assertRaises(StudioError):
                bridge_plan(report)

    def test_vehicle_checks_crosshair_rider_and_dismount(self):
        b = Lab()
        plan = crossing()
        b.hit = {"kind": "block", "type": "test:boat_sign"}
        r = follow_route(b, plan, offset=OFFSET, execute=True)
        self.assertEqual(r["failure"]["code"], "board")
        self.assertFalse(any(a.get("action") == "click" for _, a in b.log))
        b.hit = {"kind": "entity", "type": "minecraft:boat"}
        r = follow_route(b, plan, offset=OFFSET, execute=True)
        self.assertTrue(verify_run(plan, r)["passed"])
        self.assertEqual([c["passenger"] for c in r["checkpoints"]], [False, True, True, False])

    def test_disconnect_preserves_original_error_and_attempts_cleanup(self):
        class Lost(Lab):
            def call(self, method, **args):
                if method == "input":
                    raise OSError("test connection lost")
                return super().call(method, **args)

        b = Lost()
        with TemporaryDirectory() as tmp:
            out = Path(tmp) / "run.json"
            r = follow_route(b, bridge_plan(road()), offset=OFFSET, execute=True, output=out)
            self.assertTrue(out.is_file())
            self.assertFalse(r["passed"])
            self.assertEqual(r["failure"]["code"], "bridge")
            self.assertEqual(r["failure"]["cleanup"][0]["method"], "input")
            self.assertEqual(b.log[-1][0], "freeze")

    def test_stop_on_stall_server_drift_and_session_change(self):
        plan = bridge_plan(road())
        for reason in ("stalled", "server_position", "context_changed"):
            with self.subTest(reason=reason):
                b = Lab()
                b.stuck = reason == "stalled"
                b.lag = reason == "server_position"

                def change(bridge, node, actual, target):
                    bridge.dimension = "minecraft:the_end"

                controls = {"walk": change} if reason == "context_changed" else {}
                receipt = follow_route(b, plan, offset=OFFSET, execute=True, max_inputs=2, controls=controls)
                self.assertFalse(receipt["passed"])
                self.assertEqual(receipt["failure"]["code"], reason)
                self.assertEqual(b.log[-2:], [("input", {"action": "clear"}), ("freeze", {})])
                with self.assertRaises(StudioError):
                    verify_run(plan, receipt)
