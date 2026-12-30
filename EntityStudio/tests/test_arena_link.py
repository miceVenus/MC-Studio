"""Portable WorldStudio wires, including a cast with a delayed fire marker."""

from __future__ import annotations

import math
import runpy
import unittest
from copy import deepcopy
from pathlib import Path

from entitystudio import distance_review
from entitystudio.arena_link import digest, material_sampler, prepare, validate_pair
from entitystudio.arena_readback import observations
from entitystudio.schema import read

BASE = Path(__file__).resolve().parents[1]


def signed(scene):
    scene["anchorRevision"] = digest([scene["anchors"], scene["cameras"], scene["rays"]])
    scene["revision"] = digest({k: v for k, v in scene.items() if k != "revision"})
    return {
        "format": "world-arena-review/1",
        "placementRevision": scene["revision"],
        "scope": "fixture",
        "status": "pass",
        **{k: scene[k] for k in ("id", "case", "group", "sourceRevision", "anchorRevision")},
    }


def fixture():
    anchors = {
        "boss": [128.5, 80, -159.5],
        "focus": [128.5, 83.52, -159.5],
        "beamOrigin": [128.5, 83.52, -156.36],
        "player": [128.5, 80, -139.5],
        "aim": [128.5, 81.02, -139.5],
    }
    cameras = []
    rays = {"beam": {"start": anchors["beamOrigin"], "end": anchors["aim"]}}
    for d in (5, 15, 30, 60):
        key = f"camera.{d}"
        p = [128.5, 81.62, -159.5 + d]
        rays[key] = {"start": p, "end": anchors["focus"]}
        cameras.append(
            {
                "id": key,
                "distance": d,
                "eye": p,
                "target": anchors["focus"],
                "camera": {
                    "mode": "free",
                    "hud": False,
                    "fov": 65,
                    "yaw": -180,
                    "pitch": -math.degrees(math.atan2(1.9, d)),
                    "worldPos": p,
                },
                "observer": {"pos": [p[0], 80, p[2]], "anchor": False},
            }
        )
    scene = {
        "format": "world-arena-placement/1",
        "dimension": "minecraft:overworld",
        "case": "flat",
        "group": "control",
        "id": "demo:range",
        "anchors": anchors,
        "cameras": cameras,
        "rays": rays,
        "seed": "771",
        "dayTime": 6000,
        "weather": "clear",
        "bossYaw": 0,
        "transform": {"space": "world", "units": "block"},
        "sourceRevision": "source",
    }
    clock = {
        "format": "mcstudio.schedule/1",
        "skill": "demo:attack",
        "revision": "clock",
        "unit": "tick",
        "interval": "[start,end)",
        "seed": 771,
        "events": {
            "row0": 16,
            "lock": 13,
            "focus": 74,
            "fire": 96,
            "reset": 109,
            "end": 119,
            "fadeEnd": 127,
            "transition": 138,
            "pearl_open": 150,
            "battleStop": 152,
        },
        "instance": {
            "actor": "fixture",
            "cast": "cast-A",
            "dimension": scene["dimension"],
            "startGameTime": 1000,
        },
    }
    return scene, signed(scene), clock, read(BASE / "examples/arena_refraction.json")


class ArenaLink(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        models, _ = runpy.run_path(str(BASE / "examples/material_trial.py"))["pair"]()
        cls.source = models["A"]

    def test_clock_world_and_replay(self):
        scene, review, clock, cfg = fixture()
        r, plan, _ = prepare(self.source, scene, review, clock, cfg)
        self.assertEqual(len(r["frames"]), 152)
        self.assertEqual(r["frames"][138]["clipTick"], 0)
        self.assertEqual(r["frames"][150]["clipTick"], 12)
        self.assertEqual(r["frames"][96]["gameTime"], 1096)
        self.assertEqual(r["views"]["camera.60"]["horizontal"], 60)
        self.assertTrue(math.isclose(r["views"]["camera.60"]["distance"], math.hypot(60, 1.62)))
        self.assertNotEqual(r["frames"][96]["mouth"]["world"], r["lock"]["origin"])
        self.assertEqual(r["lock"]["origin"], scene["anchors"]["beamOrigin"])
        a = r["frames"][96]["mouth"]["world"]
        clock = deepcopy(clock)
        clock["events"].update(fire=100, reset=113, end=123, fadeEnd=131)
        clock["revision"] = "later"
        delayed, plan, _ = prepare(self.source, scene, review, clock, cfg)
        self.assertEqual(delayed["frames"][100]["mouth"]["world"], a)
        self.assertEqual(delayed["frames"][100]["poseTick"], 96)
        self.assertEqual(delayed["frames"][100]["clipTick"], 100)
        self.assertIn(101, plan["clips"]["prism"])
        self.assertEqual(delayed["frames"][119]["active"], ["laser"])
        self.assertEqual(delayed["frames"][123]["active"], ["fade"])
        params = distance_review.plan_for(self.source, plan)
        sampler = material_sampler(self.source, params)
        self.assertEqual(sampler.sample(100)["sockets"]["throat"]["pos"], a)
        self.assertEqual(distance_review.cameras(plan, None, None)[60], r["views"]["camera.60"]["camera"])

    def test_wrong_version_moved_camera_and_terrain(self):
        scene, review, clock, cfg = fixture()
        with self.assertRaisesRegex(ValueError, "Unpaired"):
            validate_pair(scene, {**review, "placementRevision": "old"}, material=True)
        with self.assertRaisesRegex(ValueError, "Stale placement"):
            validate_pair({**scene, "dayTime": 7000}, review, material=True)
        with self.assertRaisesRegex(ValueError, "incomplete"):
            validate_pair(scene, {**review, "status": "incomplete"}, material=True)
        moved = deepcopy(scene)
        moved["cameras"][0]["camera"]["pitch"] = 0
        with self.assertRaisesRegex(ValueError, "pitch"):
            validate_pair(moved, signed(moved), material=True)
        for entry in (dict(case="ridge", group="terrain"), dict(cover={})):
            alt = {**scene, **entry}
            with self.assertRaisesRegex(ValueError, "terrain/flat"):
                prepare(self.source, alt, signed(alt), clock, cfg)
            non_material, _, _ = prepare(self.source, alt, signed(alt), clock, cfg, poses_only=True)
            self.assertIsNone(non_material["materialReview"])
        with self.assertRaisesRegex(ValueError, "seed"):
            prepare(self.source, scene, review, {**clock, "seed": 999}, cfg)

    def test_host_draw_not_predicted_from_distance(self):
        scene, review, clock, cfg = fixture()
        r, _, _ = prepare(self.source, scene, review, clock, cfg)
        camera = scene["cameras"][-1]
        visual = {
            "frame": 24,
            "renderedFrame": 24,
            "bridgeFrame": 301,
            "cast": "cast-A",
            "skillTick": 96,
            "clip": "prism",
            "localTick": 96,
            "partialTick": 0,
            "lod": 0,
            "poseTick": 95,
            "packedLight": 100,
        }
        shot = {
            "context": {"dimension": scene["dimension"], "caseTick": 96, "gameTime": 1096},
            "dimension": scene["dimension"],
            "frame": 301,
            "dayTime": 30000,
            "rain": False,
            "thunder": False,
            "renderFrame": 301,
            "cameraMode": "free",
            "worldEye": camera["eye"],
            "yaw": 180,
            "pitch": camera["camera"]["pitch"],
            "fov": 65,
            "worldFov": 65,
            "width": 960,
            "height": 540,
            "entities": {
                "subject": {
                    "uuid": "fixture",
                    "visual": visual,
                    "draw": {"uuid": "fixture", "frame": 301, "bodyYaw": 0, "feet": scene["anchors"]["boss"]},
                }
            },
        }
        doc = {
            "format": "entitystudio.arena-draws/1",
            "instance": clock["instance"],
            **{k: r[k] for k in ("placementRevision", "clockRevision", "sourceRevision")},
            "frames": [{"tick": 96, "distance": 60, "shot": shot}],
        }
        record = observations(r, doc)[0]
        self.assertEqual(record["level"], 0)
        self.assertEqual(record["poseDelta"], -1)
        for field, value in (
            ("cast", "other"),
            ("lod", None),
            ("renderedFrame", 23),
            ("partialTick", 0.5),
            ("localTick", 95),
        ):
            bad = deepcopy(doc)
            bad["frames"][0]["shot"]["entities"]["subject"]["visual"][field] = value
            with self.assertRaises(ValueError, msg=field):
                observations(r, bad)
        with self.assertRaisesRegex(ValueError, "Synthetic"):
            observations(r, {**doc, "synthetic": True})
        with self.assertRaisesRegex(ValueError, "clockRevision"):
            observations(r, {**doc, "clockRevision": "old"})
        with self.assertRaisesRegex(ValueError, "camera pitch"):
            observations(r, {**doc, "frames": [{"tick": 96, "distance": 60, "shot": {**shot, "pitch": 0}}]})
