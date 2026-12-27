import os
import unittest

from entitystudio.benchmark import comparison
from entitystudio.combat_view import camera, cast, inspect, link, mesh, visibility
from entitystudio.pose import matrices
from entitystudio.workspace import source


def block(name, z):
    return {
        "name": name,
        "parent": None,
        "rotate": [0, 20, 0],
        "pivot": [0, 16, z],
        "boxes": [{"center": [0, 0, 0], "size": [12, 20, 10]}],
    }


class CombatView(unittest.TestCase):
    def test_occlusion(self):
        data = {"body": {"width": 2}, "bones": [block("shield", 16), block("weak", 0)]}
        node, _ = mesh(data, matrices(data))
        view, cam = camera(data, "front", 4, 90, 1, [0, 1, 0])
        self.assertEqual(visibility([([0, 1, 0], "weak")], cam, node), "occluded")
        self.assertEqual(visibility([([0, 1, 1], "shield")], cam, node), "visible")
        self.assertEqual(visibility([([0, 1, 6], "shield")], cam, node), "outside")
        self.assertEqual(visibility([], cam, node), "unknown")
        self.assertEqual(cast(node, [0, 1, 1], cam[1], 1)[0], 0)
        self.assertAlmostEqual(view["camera"]["zoom"], 1 / 64)

    def test_stage(self):
        r = inspect(
            source("crystal_crab"),
            "slam",
            stage=2,
            directions=["front", "below"],
            distances=[2],
            fovs=[90],
            step=5,
        )
        self.assertEqual(r["hit"], 12)
        self.assertEqual(len(r["views"]), 2)
        self.assertEqual(
            next(row for row in r["views"][0]["frames"] if row["tick"] == 12)[
                "poseTick"
            ],
            16,
        )
        self.assertIn("stage=2", link(r, r["views"][0], 12))
        with self.assertRaises(ValueError):
            inspect(source("crystal_crab"), "slam", cue=["bad_bone"])

    def test_metric_pairs(self):
        sample = {
            "variant": "baseline",
            "valid": True,
            "repeat": 1,
            "count": 10,
            "tiers": {"2": 100},
            "meanMs": 4,
            "animationMsPerFrame": 1,
            "meshSubmitMsPerFrame": 1,
            "gpuMs": None,
            "mspt": 3,
        }
        alt = {**sample, "variant": "no_lod", "meanMs": 6, "tiers": {"0": 100}}
        pair = comparison([sample, alt])[0]
        self.assertTrue(pair["reduced"])
        self.assertEqual(pair["meanMsSaved"], 2)
        self.assertIsNone(pair["gpuMsSaved"])
        alt["valid"] = False
        self.assertIsNone(comparison([sample, alt])[0]["meanMsSaved"])

    @unittest.skipUnless(os.getenv("STUDIO_TEST_BROWSER"), "Enable local Chromium")
    def test_eye_preview(self):
        from entitystudio import feedback

        data = source("crystal_crab")
        r = inspect(
            data, "slam", directions=["front"], distances=[2], fovs=[70], step=6
        )
        v = r["views"][0]
        with feedback.scenes(data) as pages:
            page = next(iter(pages.values()))
            page.evaluate("link=>location.hash=link", link(r, v, 4).split("#", 1)[1])
            page.wait_for_function("window.EntityStudio.state().tick===4")
            state = page.evaluate("window.EntityStudio.state()")
            self.assertAlmostEqual(state["camera"]["dist"], v["camera"]["dist"])
            self.assertAlmostEqual(state["camera"]["pitch"], v["camera"]["pitch"])
