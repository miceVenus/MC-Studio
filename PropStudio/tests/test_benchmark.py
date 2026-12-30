"""The idle budget is a paired scene measurement, independent of an entity renderer."""

import unittest

from propstudio.benchmark import aggregate, model_check, observe, schedule
from propstudio.examples import drawers


def snapshot(t, count=1000, active=0):
    return {
        "wall": t,
        "server": {
            "queue": active,
            "packets": t * active,
            "bytes": t * 80 * active,
            "actions": t * active,
            "denied": 0,
            "gameTime": t * 20,
        },
        "client": {
            "roots": count,
            "cells": count,
            "renderers": 0,
            "frame": {"stationary": count - active, "animated": active},
            "totals": {
                "frames": 125 * t,
                "draws": 20 * 125 * t,
                "evaluations": active * 125 * t,
                "uploads": active * t,
            },
        },
    }


def sample():
    return {
        "variant": "scene",
        "expected": 0,
        "supported": True,
        "framesMs": [8] * 1000,
        "seen": [0] * 1000,
        "gpuMs": [7] * 1000,
        "serverMspt": [2] * 160,
        "jvm": {},
        "elapsedMs": 8000,
        "requestedMs": 8000,
    }


class Measurement(unittest.TestCase):
    def test_geometry_guard(self):
        p = drawers()

        def run():
            return model_check(p.compile(), "static_drawer", "walnut_drawer", "main")

        self.assertEqual(run(), {"faces": 70, "cubes": 12, "movingFaces": 40})
        static = p.document["blocks"]["static_drawer"]
        static["layer"] = "cutout"
        with self.assertRaisesRegex(ValueError, "exact same"):
            run()
        del static["layer"]
        static["model"][-1]["box"][-2] = 9
        with self.assertRaisesRegex(ValueError, "exact same"):
            run()

    def test_control_schedule(self):
        rows = schedule(6, [1, 3, 100])
        self.assertEqual(len(rows), 17)
        self.assertEqual([k for _, _, k, _ in rows[2:6]], ["static", "idle", "idle", "static"])
        self.assertEqual(rows[-1], ("stress", 0, "active_100", 100))
        for pairs in (0, -1, 1.5):
            with self.assertRaises(ValueError):
                schedule(pairs, [])

    def test_probe_coverage(self):
        tag = ("pair", 1, "idle", 0)
        row = observe(sample(), tag, snapshot(0), snapshot(8), 1000)
        self.assertTrue(row["valid"])
        self.assertEqual(row["warnings"], [])
        self.assertEqual(row["submissionsPerFrame"], 20)
        self.assertEqual(row["evaluationsPerFrame"], 0)
        self.assertEqual(row["fps"], 125)
        for group, key, unexpected in [
            ("client", "cells", 995),
            ("client", "roots", 0),
            ("client", "renderers", 1),
            ("server", "queue", 10),
            ("server", "packets", 15),
            ("server", "gameTime", 0),
            ("server", "denied", 1),
        ]:
            after = snapshot(8)
            after[group][key] = unexpected
            self.assertFalse(observe(sample(), tag, snapshot(0), after, 1000)["valid"], (group, key))
        tag = ("stress", 0, "active_100", 100)
        row = observe(sample(), tag, snapshot(0, active=100), snapshot(8, active=100), 1000)
        self.assertTrue(row["valid"])
        self.assertEqual(row["syncBytesPerSec"], 8000)
        self.assertFalse(observe(sample(), tag, snapshot(0), snapshot(8, active=3), 1000)["valid"])

    def test_target_is_conditional(self):
        def results(pairs, delta):
            return [
                {
                    "kind": k,
                    "pair": i,
                    "case": s,
                    "valid": True,
                    "sampleMs": 15000,
                    "meanMs": 10 + (delta if s == "idle" else 0),
                }
                for k, i, s, _ in schedule(pairs, [])
            ]

        rows = results(6, 0.25)
        self.assertTrue(aggregate(rows, 1000)["upperWithinTarget"])
        self.assertFalse(aggregate(results(6, 0.75), 1000)["upperWithinTarget"])
        self.assertIsNone(aggregate(rows, 128)["withinTarget"])
        self.assertIsNone(aggregate(results(1, 0.2), 1000)["withinTarget"])
        rows[0]["meanMs"] = 7
        self.assertIsNone(aggregate(rows, 1000)["withinTarget"])
        rows[0]["meanMs"] = 10
        rows[2]["valid"] = False
        self.assertFalse(aggregate(rows, 1000)["valid"])
        self.assertIsNone(aggregate(rows, 1000)["upperWithinTarget"])
