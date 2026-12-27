"""Tiny synthetic levels that exercise every movement model without loading a game."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from blockstudio import MovementRule, PackedMap, Scene, StudioError, audit_journey, bridge_plan, request
from blockstudio.common import load
from blockstudio.mcp import Workspace
from examples.journey_lab import harbour, route

STONE = "minecraft:stone"
WATER = "minecraft:water"


def single(mode, start, goal, **cfg):
    return {
        "id": "lab",
        "from": list(start),
        "to": list(goal),
        "start_mode": mode,
        "goal_mode": mode,
        "modes": {mode: cfg},
    }


class Journey(unittest.TestCase):
    def test_harbour_through_three_modes_and_condition(self):
        scene = harbour().compile()
        spec = route(0)
        report = audit_journey(scene, spec)
        self.assertTrue(report["passed"])
        self.assertEqual(report["steps"], 41)
        self.assertEqual([leg["entry"] for leg in report["legs"]], ["start", "board", "dive"])
        self.assertEqual([n["index"] for n in bridge_plan(report)["nodes"] if n["transfer"]], [7, 23])
        spec["flags"].remove("ticket")
        failed = audit_journey(scene, spec)
        self.assertFalse(failed["reachable"])
        self.assertIn("requires:ticket", failed["rejected"])
        self.assertEqual(failed["reason"], "disconnected")

    def test_packed_negative_origin_region_and_directed_transfer(self):
        scene = PackedMap(
            (5, 4, 1),
            ["minecraft:air", STONE, WATER],
            bytes([1, 0, 0, 0] * 2 + [1, 2, 2, 0] * 3),
            origin=(-8, 62, 9),
        )
        spec = {
            "id": "edge",
            "from": [-8, 63, 9],
            "to": [-4, 63, 9],
            "start_mode": "walk",
            "goal_mode": "swim",
            "modes": {"walk": {}, "swim": {"cost": 3}},
            "transfers": [
                {
                    "id": "pier",
                    "from": "walk",
                    "to": "swim",
                    "region": [-8, 63, 9, -7, 63, 9],
                    "offset": [1, 0, 0],
                    "requires": ["key"],
                    "action": "dive",
                    "cost": 2,
                }
            ],
            "flags": ["key"],
        }
        result = audit_journey(scene, spec)
        self.assertEqual((result["steps"], result["cost"]), (4, 9))
        self.assertEqual(result["nodes"][2]["world"], [-6, 63, 9])
        self.assertEqual(bridge_plan(result)["nodes"][0]["feet"], [-7.5, 63, 9.5])
        reverse = dict(spec, start_mode="swim", goal_mode="walk", **{"from": spec["to"], "to": spec["from"]})
        self.assertFalse(audit_journey(scene, reverse)["reachable"])
        self.assertEqual(audit_journey(scene, dict(spec, limit=1))["reason"], "budget")
        self.assertEqual(audit_journey(scene, dict(spec, to=[-4, 63.5, 9]))["reason"], "invalid_goal")
        self.assertFalse(audit_journey(scene, dict(spec, itinerary=["walk", "walk", "swim"]))["reachable"])

    def test_swimming_depth_headroom_oxygen_refill_and_barrier(self):
        s = Scene("test:pool", (7, 6, 1))
        s.box((0, 0, 0), (6, 1, 0), WATER)
        spec = single("swim", (0, 0, 0), (6, 0, 0), air=3)
        self.assertIn("oxygen", audit_journey(s.compile(), spec)["rejected"])
        s.block((3, 1, 0), "minecraft:bubble_column")
        result = audit_journey(s.compile(), spec)
        self.assertEqual([n["air"] for n in result["nodes"]], [3, 2, 1, 3, 2, 1, 0])
        spec["modes"]["swim"].update(surface_y=3, max_depth=2)
        self.assertIn("pressure", audit_journey(s.compile(), spec)["rejected"])
        spec["modes"]["swim"].update(surface_y=2)
        self.assertTrue(audit_journey(s.compile(), spec)["passed"])
        s.block((2, 1, 0), STONE, uid="reef")
        self.assertFalse(audit_journey(s.compile(), spec)["reachable"])

    def test_boat_draft_steering_and_width(self):
        s = Scene("test:reef", (7, 5, 7))
        s.box((0, 0, 0), (6, 1, 6), WATER)
        spec = single("boat", (1, 2, 3), (5, 2, 3), draft=2, surface_y=2)
        self.assertEqual(audit_journey(s.compile(), spec)["steps"], 4)
        s.box((3, 0, 0), (3, 0, 6), STONE)
        self.assertIn("draft", audit_journey(s.compile(), spec)["rejected"])
        spec["modes"]["boat"]["draft"] = 1
        s.box((3, 2, 0), (3, 2, 2), STONE)
        s.box((3, 2, 4), (3, 2, 6), STONE)
        self.assertFalse(audit_journey(s.compile(), spec)["reachable"])
        spec["modes"]["boat"]["body"] = {"width": 1}
        self.assertTrue(audit_journey(s.compile(), spec)["passed"])
        spec["modes"]["boat"]["turn_steps"] = 3
        spec.update(to=[2, 2, 4], bounds=[1, 2, 3, 2, 2, 4])
        self.assertIn("turn", audit_journey(s.compile(), spec)["rejected"])

    def test_inverted_support_height_and_real_underside(self):
        s = Scene("test:roof", (5, 6, 1))
        s.box((0, 4, 0), (4, 4, 0), STONE)
        spec = single("inverted", (0, 4, 0), (4, 4, 0), support=[STONE])
        result = audit_journey(s.compile(), spec)
        self.assertEqual(bridge_plan(result)["nodes"][1]["feet"], [1.5, 2.2, 0.5])
        s.block((2, 4, 0), "minecraft:stone_slab[type=top]")
        spec["modes"]["inverted"] = {}
        self.assertIn("no_ceiling", audit_journey(s.compile(), spec)["rejected"])
        s.block((2, 4, 0), STONE)
        s.block((2, 2, 0), STONE)
        self.assertFalse(audit_journey(s.compile(), spec)["reachable"])

    def test_rails_need_reciprocal_curves_and_slopes(self):
        s = Scene("test:train", (5, 6, 4))
        path = [
            ((0, 1, 1), "east_west"),
            ((1, 1, 1), "ascending_east"),
            ((2, 2, 1), "east_west"),
            ((3, 2, 1), "south_west"),
            ((3, 2, 2), "north_south"),
        ]
        for (x, y, z), shape in path:
            s.block((x, y - 1, z), STONE)
            s.block((x, y, z), f"minecraft:rail[shape={shape}]")
        spec = single("rail", path[0][0], path[-1][0])
        self.assertEqual(audit_journey(s.compile(), spec)["steps"], 4)
        self.assertTrue(audit_journey(s.compile(), single("rail", spec["to"], spec["from"]))["passed"])
        s.block((3, 2, 1), "minecraft:rail[shape=north_west]")
        self.assertFalse(audit_journey(s.compile(), spec)["reachable"])

    def test_native_rail_does_not_bypass_track_permissions(self):
        s = Scene("test:express", (4, 5, 1))
        s.box((0, 1, 0), (3, 1, 0), "minecraft:rail[shape=east_west]")
        c = s.compile()
        spec = single("rail", (0, 1, 0), (2, 1, 0))
        spec["tracks"] = [
            {
                "id": "local",
                "mode": "rail",
                "requires": ["ticket"],
                "path": [spec["from"], spec["to"]],
                "bidirectional": False,
            }
        ]
        self.assertIn("requires:ticket", audit_journey(c, spec)["rejected"])
        spec["flags"] = ["ticket"]
        self.assertEqual(audit_journey(c, spec)["steps"], 2)
        self.assertIn("off_track", audit_journey(c, dict(spec, to=[3, 1, 0]))["rejected"])
        spec["from"], spec["to"] = spec["to"], spec["from"]
        self.assertFalse(audit_journey(c, spec)["reachable"])

    def test_airflow_swept_clearance_one_way_and_required_flag(self):
        s = Scene("test:wind", (6, 8, 4))
        s.block((5, 0, 3), STONE)
        spec = single("airflow", (0, 1, 0), (4, 4, 3))
        spec["tracks"] = [
            {"id": "lift", "mode": "airflow", "path": [spec["from"], spec["to"]], "requires": ["wind"]}
        ]
        self.assertIn("requires:wind", audit_journey(s.compile(), spec)["rejected"])
        spec["flags"] = ["wind"]
        self.assertEqual(audit_journey(s.compile(), spec)["steps"], 4)
        self.assertFalse(
            audit_journey(s.compile(), dict(spec, **{"from": spec["to"], "to": spec["from"]}))["passed"]
        )
        s.block((1, 1, 0), STONE, uid="arch")
        failed = audit_journey(s.compile(), spec)
        self.assertFalse(failed["reachable"])
        self.assertEqual(failed["examples"][0]["world"], [1, 1, 0])

    def test_rule_registration_and_shortcut_cost_selection(self):
        s = Scene("test:dash", (8, 5, 1))
        s.block((0, 0, 0), STONE)
        spec = single("dash", (0, 2, 0), (6, 2, 0), type="custom", rule="hop", cost=2)
        with self.assertRaises(StudioError):
            audit_journey(s.compile(), spec)
        rule = MovementRule(lambda scene, p: p[0] % 2 == 0, lambda scene, p: [(p[0] + 2, p[1], p[2])])
        spec["transfers"] = [
            {
                "id": "portal",
                "from": "dash",
                "to": "dash",
                "at": spec["from"],
                "exit": spec["to"],
                "action": "warp",
                "cost": 8,
            }
        ]

        def run():
            return audit_journey(s.compile(), spec, rules={"hop": rule})

        self.assertEqual(run()["cost"], 6)
        spec["transfers"][0].update(cost=1, via=[[3, 2, 0]])
        self.assertEqual(run()["steps"], 1)
        s.block((5, 2, 0), STONE)
        self.assertEqual(run()["cost"], 6)

    def test_request_mcp_output_pagination_and_invalid(self):
        with TemporaryDirectory() as d:
            base = Path(d)
            scene = Scene("test:road", (7, 5, 2))
            scene.box((0, 0, 0), (6, 0, 0), STONE)
            scene.marker("origin", "spawn", (0, 1, 0), uid="spawn")
            scene.save(base / "map.json")
            spec = single("walk", (0, 1, 0), (6, 1, 0))
            spec["from"] = "@spawn"
            cmd = {
                "command": "journey",
                "args": [str(base / "map.json"), "-"],
                "stdin": spec,
                "options": {"limit": 1, "offset": 2, "out": str(base / "new")},
            }
            page = request(cmd)
            self.assertEqual(page["nodes"][0]["index"], 2)
            self.assertEqual(len(page["nodes"]), 1)
            self.assertEqual(
                load(base / "new" / "gamebridge.json"), bridge_plan(base / "new" / "journey.json")
            )
            mcp = Workspace(base).call("audit_journey", {"file": "map.json", "request": spec})
            self.assertEqual(mcp["revision"], page["revision"])
            with self.assertRaises(StudioError):
                request(cmd)
            cmd["options"] = {"enforce": True, "out": str(base / "fail")}
            spec["to"] = [6, 1, 1]
            self.assertFalse(request(cmd)["ok"])
            self.assertFalse((base / "fail" / "gamebridge.json").exists())
            with self.assertRaises(StudioError):
                audit_journey(scene.compile(), dict(spec, misspelled=True))
