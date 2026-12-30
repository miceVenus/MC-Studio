"""Standalone sampling, runtime parity and the optional MC Studio combat-clock adapter."""

import copy
import json
import math
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from studio_common import mcp
from studio_common.jdk import find_jdk21
from studio_common.project import StudioError, read, save, sha
from VFXStudio import Project, player
from VFXStudio.beam import COMPONENT, Beam, declaration
from VFXStudio.beam_evidence import compare
from VFXStudio.beam_preview import dispatch

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = ROOT / "examples/vfx/helix.json"


class Beams(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.doc = read(EXAMPLE)
        self.beam = Beam(self.doc)

    def test_intervals_and_clipping(self):
        ticks = [15, 16, 73, 74, 95, 96, 109, 118, 119, 126, 127]
        phases = [
            "off",
            "charge",
            "charge",
            "warning",
            "warning",
            "beam",
            "beam",
            "beam",
            "afterglow",
            "afterglow",
            "off",
        ]
        frames = [self.beam.sample(t, detail=True) for t in ticks]
        self.assertEqual([f["phase"] for f in frames], phases)
        self.assertGreater(self.beam.sample(84.99)["length"], self.beam.sample(85)["length"])
        self.assertEqual(self.beam.sample(96)["endpoint"], (0, 2.8419, 12))
        self.assertEqual(set(frames[8]["layers"]), {"afterglow"})
        self.assertFalse(frames[-1]["lines"])
        for t in (119, 13, 109, 96, 109):
            self.assertEqual(
                self.beam.sample(t, detail=True),
                frames[ticks.index(t)] if t in ticks else Beam(self.doc).sample(t, detail=True),
            )

    def test_two_opposite_helices_and_integral(self):
        self.doc["params"].update(phase=0, halo=False, radius=1)
        self.doc["curves"]["speed"] = [[0, 0], [2, math.pi / 2]]
        beam = Beam(self.doc)
        frame = beam.sample(98, {"origin": [0, 0, 0], "endpoint": [0, 0, 4]}, detail=True)
        lines = [x for x in frame["lines"] if x[0] == "decoration"]
        self.assertEqual(len(lines), 2 * frame["segments"])
        self.assertAlmostEqual(lines[0][1][1], 1)
        for i, center in enumerate(frame["centerline"][:-1]):
            a = lines[2 * i][1]
            b = lines[2 * i + 1][1]
            self.assertLess(math.dist([(x + y) / 2 for x, y in zip(a, b)], center), 1e-9)
        self.assertFalse(beam.sample(96, {"endpoint": [0, 3.52, 3.14]})["layers"])
        vertical = beam.sample(96, {"endpoint": [0, 16, 3.14]}, detail=True)
        self.assertTrue(all(math.isfinite(k) for line in vertical["lines"] for k in line[1]))

    def test_individual_geometry_and_schema(self):
        self.doc["inputs"]["feeders"] = []
        self.doc["anchors"] = {k: self.doc["anchors"][k] for k in ("origin", "endpoint")}
        self.doc["params"].update(geometry="Beam", halo=False)
        plain = Beam(self.doc).sample(96)
        self.assertEqual(plain["layers"], {"core": 2})
        self.assertEqual(plain["outerRadius"], plain["coreRadius"])
        self.doc["params"]["geometry"] = "Helix"
        spiral = Beam(self.doc).sample(96)
        self.assertEqual(spiral["layers"], {"decoration": spiral["segments"]})
        self.assertEqual(spiral["coreRadius"], 0)
        self.assertEqual(Beam(self.doc).sample(95)["layers"], {"warning": 2})
        shared = read(ROOT / "examples/vfx/combat.json")
        self.assertEqual(shared["components"][0], declaration(shared["tracks"][-1]["data"]["inputs"]))

    def test_reject_bad_data(self):
        for patch in [
            dict(params={"geometry": "unknown"}),
            dict(component="project:Missing@9.0.0"),
            dict(params={"width": 0}),
            dict(curves={"speed": [[0, 1], [0, 2]]}),
            dict(params={"color": "red"}),
            dict(timing=dict(self.doc["timing"], fire=74)),
            dict(inputs={"origin": "../a", "target": "b"}),
        ]:
            with self.subTest(patch=patch), self.assertRaises(StudioError) as err:
                Beam(self.doc | patch)
            self.assertIn("path", err.exception.details)
        no_anchors = Beam(self.doc | {"anchors": {}})
        with self.assertRaises(StudioError) as err:
            no_anchors.sample(96)
        self.assertEqual(err.exception.details["code"], "missing_socket")

    def test_cli_and_mcp(self):
        save(self.root / "source.json", self.doc)

        def call(**args):
            result = mcp.call(Project, self.root, "vfx_beam", args)
            return json.loads(result["content"][0]["text"])

        self.assertEqual(call(options={"describe": True})["declaration"], declaration())
        sampled = call(source="source.json", options={"ticks": [95, 96.5]})
        native = subprocess.run(
            [sys.executable, "-m", "VFXStudio", "beam", EXAMPLE, "--ticks", "95", "96.5"],
            capture_output=True,
            check=True,
            env={**os.environ, "PYTHONUTF8": "1"},
            timeout=30,
        )
        self.assertEqual(json.loads(native.stdout)["result"], sampled)

    def test_mixed_catalog(self):
        out = self.root / "pack"
        player.build_many({"portal": Project.example(preset="portal"), "line": self.doc}, out, substeps=1)
        data = read(out / "player.json")
        self.assertEqual(len(list(out.rglob("VfxPlayer.java"))), 1)
        self.assertNotIn("beam", data["clips"][0])
        entry = data["clips"][1]["beam"]
        self.assertEqual(entry["component"], COMPONENT)
        self.assertEqual(entry["events"]["stop"], 127)
        asset = out / ("src/main/resources" + entry["asset"])
        self.assertEqual(sha(asset.read_bytes()), entry["sha256"])
        self.assertEqual(asset.read_bytes(), self.beam.encode())

    def test_reuse_catalog(self):
        pack = self.root / "catalog"
        player.build(EXAMPLE.with_name("catalog.json"), pack)
        entries = read(pack / "player.json")["clips"]
        self.assertEqual([e["key"] for e in entries], ["prism", "soul", "tether"])
        self.assertTrue(all(e["beam"]["component"] == COMPONENT for e in entries))
        self.assertEqual(len(list(pack.rglob("HelixBeam.java"))), 1)
        moving = Beam(read(EXAMPLE.with_name("tether.json")))
        for endpoint in ("origin", "endpoint"):
            self.assertNotEqual(moving.sample(96)[endpoint], moving.sample(112)[endpoint])

    def test_camera_mismatch_and_stale_capture(self):
        capture = self.root / "bad.json"
        obs = dict(
            camera=dict(eye=[0, 0, 0], yaw=0, pitch=0, fov=65, view="player", particles="MINIMAL"),
            muted=False,
            gameTime=196,
            cast=2,
        )
        frame = dict(tick=96, on=obs, off=dict(obs, muted=True), repeat=obs)
        doc = dict(
            format="vfx-beam-capture/1",
            revision=self.beam.revision,
            instance=dict(cast=1, startGameTime=100, dimension="demo:test", actor=1),
            frames=[frame],
        )
        save(capture, doc)
        self.assertEqual(compare(self.beam, capture)["status"], "insufficient")
        old = self.root / "old.json"
        save(old, dict(doc, runtimeHash="0" * 64))
        self.assertEqual(compare(self.beam, old)["status"], "stale")
        self.doc["timing"]["fire"] = 100
        self.assertEqual(compare(Beam(self.doc), capture)["status"], "stale")

    @unittest.skipUnless(find_jdk21(), "optional JDK 21 unavailable")
    def test_client_capture_rejects_stale_ray_and_missing_warning(self):
        from PIL import Image

        camera = dict(eye=[0, 0, 0], yaw=0, pitch=0, fov=65, view="player", particles="MINIMAL")
        frames = []
        for t in (84, 85, 95):
            sample = self.beam.sample(t, detail=True)
            draw = dict(
                id=self.doc["id"],
                tick=t,
                gameTime=100 + t,
                cast=1,
                origin=sample["origin"],
                target=self.beam.sample(84 if t == 85 else t)["endpoint"],
                sockets=dict(zip(self.beam.inputs, sample["inputs"], strict=True)),
                vertices=len(sample["lines"]) * 72,
                warnings=0 if t == 95 else 144,
                budget=False,
            )
            row = dict(tick=t, draw=draw)
            for key in ("on", "off", "repeat"):
                file = self.root / f"{t}-{key}.png"
                Image.new("RGB", (4, 4), "black" if key == "off" else "white").save(file)
                row[key] = dict(
                    camera=camera,
                    muted=key == "off",
                    gameTime=100 + t,
                    cast=1,
                    file=file.name,
                    sha256=sha(file.read_bytes()),
                )
            frames.append(row)
        capture = self.root / "sample.json"
        save(
            capture,
            dict(
                format="vfx-beam-capture/1",
                revision=self.beam.revision,
                frames=frames,
                instance=dict(actor=1, dimension="demo:test", cast=1, startGameTime=100),
            ),
        )
        report = compare(self.beam, capture)
        self.assertEqual(report["firstFailedTick"], 85)
        self.assertEqual(report["frames"][0]["status"], "passed")
        self.assertEqual(report["frames"][1]["problems"], ["endpoint"])
        self.assertEqual(report["frames"][2]["problems"], ["warning vertices"])

    @unittest.skipUnless(find_jdk21(), "optional JDK 21 unavailable")
    def test_java_primitive_modes(self):
        for mode in ("Helix", "Beam"):
            with self.subTest(geometry=mode):
                self.doc["params"].update(geometry=mode, halo=False)
                src = self.root / (mode + ".json")
                save(src, self.doc)
                result = dispatch("beam_preview", src, self.root / mode, ticks=[95, 96, 119], verify=True)
                self.assertEqual(result["geometryComparison"], "passed")

    @unittest.skipUnless(find_jdk21(), "optional JDK 21 unavailable")
    def test_java_agrees_with_moving_curved_beam(self):
        self.doc["anchors"]["endpoint"] = [[0, [0, 6, 4]], [119, [9, 7, 14]]]
        self.doc["curves"].update(
            color=[[-1, "#010203"], [7, "#feeabc"]],
            speed=[[0, -0.5], [16, 0.32]],
            curvature=[[-1, 0], [14, 2]],
        )
        src = self.root / "moving.json"
        save(src, self.doc)
        result = dispatch("beam_preview", src, self.root / "proof", ticks=[119, 96.25, 95, 127], verify=True)
        self.assertEqual(result["geometryComparison"], "passed")
        self.assertEqual(result["clientVisibility"], "unobserved")
        self.assertIsNone(result["firstFailedTick"])

    def test_shared_retime_and_upstream(self):
        try:
            from mcstudio.combat import run
        except ModuleNotFoundError:
            self.skipTest("independent VFX install")
        from VFXStudio.beam_combat import adapters

        source = read(ROOT / "examples/vfx/combat.json")
        save(self.root / "skill.json", source)
        args = {"source": "skill.json"}
        missing = run(self.root, "combat_validate", args)
        self.assertEqual(missing["error"]["code"], "missing_implementation")
        moved = run(self.root, "combat_retime", dict(args, event="fire", tick=100), adapters=adapters())
        self.assertTrue(moved["ok"], moved.get("error"))
        self.assertEqual(moved["events"]["reset"], 113)
        self.assertEqual(moved["events"]["stunned"], 138)
        save(self.root / "moved.json", moved["source"])
        new = {"source": "moved.json"}
        schedule = run(self.root, "combat_export", new, adapters=adapters())
        self.assertTrue(schedule["ok"], schedule.get("error"))
        kit = player.build(schedule, self.root / "kit", substeps=1)
        self.assertEqual(
            read(kit["manifest"])["clips"][0]["beam"]["events"],
            dict(start=16, focus=74, fire=100, end=123, stop=131),
        )
        samples = run(
            self.root, "combat_sample", dict(new, ticks=[123, 99, 100, 113, 131]), adapters=adapters()
        )
        self.assertTrue(samples["ok"], samples.get("error"))
        phases = [
            next((x["sample"]["phase"] for x in row["tracks"] if x["id"] == "helix"), "off")
            for row in samples["frames"]
        ]
        self.assertEqual(phases, ["afterglow", "warning", "beam", "beam", "off"])
        track = copy.deepcopy(schedule["tracks"][-1])
        track["data"]["rayTrack"] = "ray"
        context = dict(
            track=track,
            tick=100,
            sockets=source["anchors"],
            upstream={"ray": dict(ray=dict(origin=[1, 1, 1]), laser=dict(endpoint=[1, 1, 3]))},
        )
        self.assertEqual(adapters()[COMPONENT].sample(context, None)["length"], 2)
