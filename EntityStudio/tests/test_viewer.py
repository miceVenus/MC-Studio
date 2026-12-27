"""Functional tests against the generated file, offline and without a game session."""

from __future__ import annotations

import json
import math
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from entitystudio import feedback, geometry
from entitystudio.compiler import contract
from entitystudio.schema import read

BASE = Path(__file__).resolve().parents[1]


@unittest.skipUnless(os.getenv("STUDIO_TEST_BROWSER"), "Enable the installed headless browser")
class Viewer(unittest.TestCase):
    def test_controls_and_poses(self):
        source = read(BASE / "entities/crystal_crab.json")
        errors = []
        with feedback.scenes(source) as pages:
            page = next(iter(pages.values()))
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.set_default_timeout(7000)
            page.set_viewport_size({"width": 1440, "height": 900})
            page.wait_for_function("document.getElementById('gl').width>1100")
            self.assertEqual(page.locator(".combat button").count(), 6)
            for tick in [0, 8, 16, 24, 28, 40]:
                page.locator(f'.combat [data-tick="{tick}"]').click()
                page.wait_for_function("t=>window.EntityStudio.state().tick===t", arg=tick)
                pose = page.evaluate("window.EntityStudio.state()")
                self.assertEqual(pose["events"], geometry.sample(source, "tidal_crush", tick)["events"])
            page.click("#jump")
            page.wait_for_function("window.EntityStudio.state().tick===24")
            pt = page.evaluate("window.EntityStudio.state().sockets.right_palm.screen")
            page.locator("#gl").click(position={"x": pt[0], "y": pt[1]})
            page.wait_for_function(
                "document.getElementById('picked').textContent.includes('bones.23.boxes.')"
            )
            self.assertEqual(page.locator("#select").input_value(), "claw_right")
            page.click('[data-clip="slam"]')
            page.select_option("#stage", "2")
            page.click("#jump")
            page.wait_for_function("window.EntityStudio.state().tick===12")
            self.assertEqual(page.evaluate("window.EntityStudio.state().poseTick"), 16)
            with page.expect_download() as download:
                page.click("#exportPlan")
            self.assertEqual(json.loads(download.value.path().read_bytes()), contract(source))
            for width, height in [(390, 844), (1280, 720), (960, 720)]:
                page.set_viewport_size({"width": width, "height": height})
                self.assertTrue(page.evaluate("document.documentElement.scrollWidth<=innerWidth"))
            for clip, tick, stage in [
                ("idle", 7.25, 1),
                ("walk", 9, 1),
                ("slam", 12.5, 2),
                ("tidal_crush", 23.75, 1),
            ]:
                opts = feedback._options(
                    source,
                    clip,
                    tick,
                    "angle",
                    "384x320",
                    stage=stage,
                    layers=["anchors", "regions", "trail"],
                )
                js = page.evaluate("o=>window.EntityStudio.render(o).pose", opts)
                py = geometry.sample(source, clip, tick, stage=stage)
                for key, item in js["sockets"].items():
                    self.assertLess(math.dist(item["p"], py["sockets"][key]["modelPx"]), 1e-6)
                    self.assertLess(math.dist(item["m"][6:], py["sockets"][key]["forward"]), 1e-6)
            self.assertFalse(errors)
