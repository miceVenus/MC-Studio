"""Small deterministic input records for positive and negative evidence checks."""

from __future__ import annotations

import sys
import unittest
from copy import deepcopy
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from battlestudio import evidence, overlay, runner, spec


class Joint(unittest.TestCase):
    def setUp(self):
        scope = {
            "session": "alpha",
            "world": "lab",
            "dimension": "minecraft:overworld",
            "traceId": "sample1",
        }
        cue = {
            "id": "one",
            "track": "fx",
            "tick": 4,
            "action": "signal",
            "socket": "tip",
        }
        key = {"entityUUID": "subject", "cast": 2, "clip": "jump"}
        self.point = [4.0, 8.0, 12.0]
        subject = {
            **key,
            "entity": "test:actor",
            "revision": "a",
            "stage": 1,
            "frame": 4,
            "space": "world",
            "cue": cue,
            "position": self.point,
        }
        self.rows = [
            {
                **scope,
                "event": "begin",
                "data": {},
                "tick": 0,
                "gameTime": 101,
                "seq": 1,
            },
            {
                **scope,
                "event": "timeline",
                "actor": "crab",
                "data": subject,
                "tick": 4,
                "gameTime": 105,
                "seq": 2,
                "monotonicNs": "1000000",
            },
        ]
        plan = {"clip": "jump", "events": [deepcopy(cue)]}
        binding = {
            "clip": "jump",
            "cueId": "one",
            "mode": "snapshot",
            "socket": "tip",
            "effect": "web:test",
        }
        self.resources = {
            "entities": {},
            "timelines": {"test:actor": {"revision": "a", "clips": {"jump": plan}}},
            "effects": {"test:actor": {"revision": "v", "bindings": [binding]}},
        }
        base = {
            **scope,
            **key,
            "signal": "signal",
            "source": "combat",
            "effect": "web:test",
            "entityRevision": "a",
            "revision": "v",
            "cueId": "one",
            "socket": "tip",
            "sourceTick": 4,
            "tick": 4,
            "gameTime": 105,
            "observedGameTime": 105,
            "observer": "local",
            "space": "world",
            "position": self.point,
            "instanceId": "instance",
        }
        self.fx = [
            {
                **base,
                "event": "vfx." + stage,
                "seq": seq,
                "bridgeFrame": seq + 10,
                "renderFrame": seq + 5,
                "clientNs": str((seq + 1) * 1000000),
            }
            for seq, stage in enumerate(
                ("sent", "received", "created", "rendered", "stopped"), 1
            )
        ]
        self.log = {
            "installed": True,
            "observer": "local",
            "events": self.fx,
            "frames": [
                {
                    "file": "first.png",
                    "observer": "local",
                    "bridgeFrame": 14,
                    "matches": [deepcopy(self.fx[3])],
                }
            ],
            "end": {"active": 0},
        }
        self.policy = {
            "positionToleranceBlocks": 0.001,
            "serverToleranceTicks": 0,
            "requireStop": True,
            "fullCast": True,
        }

    def analyse(self):
        return evidence.analyse(self.rows, self.log, self.resources, self.policy)

    def test_complete(self):
        d = self.analyse()
        self.assertEqual(d["summary"]["state"], "observed")
        self.assertEqual(d["entries"][0]["screenshot"], "first.png")
        v = d["entries"][0]["client"]
        self.assertEqual(
            [v["receiveDelayMs"], v["drawDelayMs"], v["distanceBlocks"]], [2, 4, 0]
        )

    def test_only_signal(self):
        self.log.update(installed=False, events=[], frames=[], end={})
        d = self.analyse()
        self.assertEqual(d["summary"]["reason"], "not_installed")
        self.assertEqual(d["summary"]["drawn"], 0)
        case = {"ok": True, "combatOK": True, "presentation": d["summary"]}
        case["verdict"] = runner.verdict(case)
        run = {"cases": [case], "expected": 1}
        runner.summarize(run)
        self.assertTrue(run["ok"])
        self.assertEqual(
            (run["verdict"], run["passed"], run["combatPassed"], run["allVerified"]),
            ("partial", 0, 1, False),
        )

    def test_wrong_observer_or_frame_or_instance(self):
        snapshot = deepcopy(self.log)
        for where in ("observer", "frame", "instance", "cue", "subject", "match"):
            with self.subTest(where=where):
                self.log = deepcopy(snapshot)
                f = self.log["frames"][0]
                if where == "observer":
                    f["observer"] = "other"
                if where == "frame":
                    f["bridgeFrame"] += 1
                if where == "instance":
                    f["matches"][0]["instanceId"] = "other"
                if where == "cue":
                    f["matches"][0]["cueId"] = "other"
                if where == "subject":
                    f["matches"][0]["entityUUID"] = "other"
                if where == "match":
                    f["matches"] = []
                d = self.analyse()
                self.assertEqual(d["summary"]["screenshots"], 0)
                self.assertEqual(d["summary"]["state"], "unverified")

    def test_duplicate_and_scopes(self):
        foreign = deepcopy(self.fx[2])
        for field in ("observer", "session", "traceId", "dimension", "world"):
            self.fx.append({**foreign, field: "other"})
        self.assertEqual(self.analyse()["summary"]["state"], "observed")
        self.fx.append(foreign)
        self.assertEqual(self.analyse()["failures"][0]["field"], "client.created")

    def test_dropped_or_culled_or_timeout(self):
        self.fx[3].update(event="vfx.culled", reason="frustum")
        self.assertEqual(self.analyse()["summary"]["reason"], "culled:frustum")
        self.log["errors"] = [{"reason": "timeout"}]
        self.assertEqual(self.analyse()["summary"]["reason"], "timeout")

    def test_order_server_and_client(self):
        self.fx[2]["seq"] = 7
        self.assertIn("client.order", [e["field"] for e in self.analyse()["failures"]])
        self.fx[2]["seq"] = 3
        self.rows[1]["data"]["frame"] = 5
        self.assertIn("server.tick", [e["field"] for e in self.analyse()["failures"]])

    def test_tolerance_and_position(self):
        self.fx[3].update(position=[4, 8, 13], observedGameTime=112)
        self.assertEqual(self.analyse()["failures"][0]["field"], "position.world")
        del self.policy["positionToleranceBlocks"]
        self.assertEqual(self.analyse()["summary"]["state"], "observed")
        self.policy["clientToleranceTicks"] = 2
        self.assertEqual(
            self.analyse()["failures"][0]["field"], "client.drawDelayTicks"
        )

    def test_no_stale_follow_and_no_lingering(self):
        self.resources["effects"]["test:actor"]["bindings"][0]["mode"] = "follow"
        self.assertEqual(self.analyse()["summary"]["reason"], "missing_same_frame_pose")
        self.log["end"] = {"active": 1}
        self.fx.pop()
        self.assertEqual(
            {v["field"] for v in self.analyse()["failures"]}, {"active", "stop"}
        )

    def test_missing_sweep_data(self):
        c = {"path": [[1, 2, 3], [2, 1, 3]], "radius": 0.75}
        self.assertEqual(evidence.compare_sweep(c, c)["maxDeltaBlocks"], 0)
        for data in (
            {},
            {**c, "radius": None},
            {**c, "path": [[1, 2, 3]]},
            {**c, "path": [[1, None, 3], [2, 1, 3]]},
        ):
            self.assertIsNone(evidence.compare_sweep(c, data))
        self.assertEqual(
            evidence.compare_sweep(c, {**c, "radius": 1})["radiusDeltaBlocks"], 0.25
        )

    def test_projection_and_centre_distance(self):
        camera = {
            "width": 800,
            "height": 600,
            "worldEye": [1, 2, 3],
            "yaw": 0,
            "pitch": 0,
            "fov": 90,
        }
        pixel = overlay.project(camera)
        self.assertEqual(pixel([1, 2, 4]), [400, 300])
        self.assertEqual(pixel([2, 2, 4]), [100, 300])
        self.assertIsNone(pixel([1, 2, 2]))
        self.assertEqual(overlay.project({**camera, "yaw": 90})([0, 2, 3]), [400, 300])
        self.assertEqual(overlay.distance([1, 0, 1], [0, 0, 0], [2, 0, 0]), 1)
        self.assertEqual(overlay.distance([4, 0, 0], [0, 0, 0], [2, 0, 0]), 2)

    def test_failure_tick(self):
        c = spec.assess({"event": "timeline", "count": 0}, {}, self.rows)
        self.assertEqual(c["differenceTick"], 4)
        self.assertEqual(
            spec.assess({"path": "frames.23.server.mob.hp", "eq": 20}, {}, [])[
                "differenceTick"
            ],
            23,
        )
        self.assertEqual(
            spec.assess({"sync": "actor", "ticks": [8, 15]}, {"frames": {}}, [])[
                "differenceTick"
            ],
            8,
        )


if __name__ == "__main__":
    unittest.main()
