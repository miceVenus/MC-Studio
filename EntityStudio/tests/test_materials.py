"""Synthetic pixels and an intentionally unfavorable variant. No private models required."""

from __future__ import annotations

import base64
import gzip
import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

from PIL import Image

from entitystudio import appearance, distance_review, material_audit, materials, skins, surface
from entitystudio.compiler import png
from entitystudio.schema import read, revision

BASE = Path(__file__).resolve().parents[1]


def model():
    source = read(BASE / "entities/crystal_crab.json")
    source["skins"] = {"test": {"width": 4, "height": 4, "png": texture("#53728a")}}
    source["bones"][0]["boxes"][0]["mapping"] = {"skin": "test", "faces": {"north": [0, 0, 4, 4, 0, False]}}
    return source


def texture(color):
    return base64.b64encode(png(Image.new("RGBA", (4, 4), color))).decode("ascii")


class Materials(unittest.TestCase):
    def test_swatches_and_controls(self):
        with tempfile.TemporaryDirectory() as d:
            r = material_audit.samples(Path(d))
            controls = r["controls"]
            self.assertEqual(controls["solid"]["colors"], 1)
            self.assertEqual(controls["scatter"]["isolated"], 16)
            self.assertEqual(controls["cluster"]["isolated"], 0)
            self.assertGreater(controls["scatter"]["highFrequency"], controls["cluster"]["highFrequency"])
            self.assertEqual(controls["protected"]["samples"], 255)
            self.assertEqual(controls["protected"]["protected"], 1)
            self.assertEqual(controls["protected"]["risk"], 0)
            self.assertEqual(len(r["presets"]), 5)
            for k, entry in r["presets"].items():
                recipe = entry["parameters"]
                self.assertEqual(recipe["version"], materials.VERSION)
                with Image.open(Path(d) / (k + ".png")) as img:
                    self.assertEqual(img.tobytes(), materials.paint(img.size, recipe).tobytes())

    def test_no_noise_seed_and_independent_perturbation(self):
        flat = materials.parameters("metal", noise=0, perturb=0, clusters=0, seed=5)
        sample = materials.paint((24, 24), flat)
        self.assertEqual(len(sample.getcolors()), 1)
        for opts in (dict(noise=12), dict(perturb=20, clusters=8)):
            cfg = {**flat, **opts}
            img = materials.paint(sample.size, cfg)
            self.assertNotEqual(img.tobytes(), sample.tobytes())
            self.assertEqual(img.tobytes(), materials.paint(sample.size, cfg).tobytes())
            self.assertNotEqual(img.tobytes(), materials.paint(sample.size, {**cfg, "seed": 4}).tobytes())
        with self.assertRaises(ValueError):
            materials.parameters(version="future")

    def test_connected_cluster_and_mask(self):
        for links in (4, 8):
            points = materials.cluster(
                (20, 20), (10, 10), area=16, direction="horizontal", connectivity=links, seed=3
            )
            self.assertEqual(len(set(points)), 16)
            for i, (x, y) in enumerate(points[1:], 1):
                self.assertTrue(
                    any(
                        max(abs(x - a), abs(y - b)) == 1 and (links == 8 or x == a or y == b)
                        for a, b in points[:i]
                    )
                )
        self.assertEqual(materials.cluster((8, 8), (2, 1), area=1), [(2, 1)])
        base = Image.new("RGBA", (8, 8), (50, 60, 70, 100))
        base.putpixel((0, 0), (255, 255, 255, 255))
        base.putpixel((0, 2), (10, 20, 30, 0))
        mask = Image.new("L", base.size)
        mask.putpixel((0, 1), 255)
        result = materials.paint(base.size, materials.parameters(noise=64), base=base, protect=mask)
        self.assertEqual(result.getchannel("A").tobytes(), base.getchannel("A").tobytes())
        for y in range(3):
            self.assertEqual(result.getpixel((0, y)), base.getpixel((0, y)))

    def test_explicit_quantization(self):
        cfg = materials.parameters(noise=60, limit=3)
        image = materials.paint((12, 12), cfg)
        image.putpixel((0, 0), (255, 255, 255, 120))
        mask = Image.new("L", image.size)
        mask.putpixel((3, 2), 255)
        raw = image.tobytes()
        self.assertTrue(materials.diagnose(image, cfg, protect=mask)["overLimit"])
        result = materials.quantize(image, cfg, protect=mask)
        self.assertEqual(raw, image.tobytes())
        self.assertLessEqual(materials.diagnose(result, cfg)["colors"], 3)
        self.assertEqual(result.getpixel((0, 0)), (255, 255, 255, 120))
        self.assertEqual(result.getpixel((3, 2)), image.getpixel((3, 2)))
        with self.assertRaisesRegex(ValueError, "reserved"):
            materials.quantize(image, {**cfg, "limit": 1}, protect=mask)

    def test_uv_inverse_exact_nearest(self):
        source = Image.new("RGBA", (12, 10))
        for x in range(source.width):
            for y in range(source.height):
                source.putpixel((x, y), (x, y, 0, 255))
        for uv in ((5, 4, -4, -3), (1, 1, 4, 3), (1.25, 0.25, 3.5, 4.75)):
            for angle in (0, 90, 180, 270):
                for flip in [True, False]:
                    spec = [*uv, angle, flip]
                    face = {
                        "rect": [0, 0, 9, 11],
                        "draw": {
                            "mode": "mapped",
                            "transform": spec,
                            "sourceSize": source.size,
                            "editorSize": [6, 5],
                        },
                    }
                    target = Image.new("RGBA", (9, 11))
                    skins.paste_faces(
                        target,
                        [(0, 0, 9, 11)] * 6,
                        source,
                        {"width": 6, "height": 5},
                        {"faces": {"north": spec}},
                    )
                    for x in range(9):
                        for y in range(11):
                            self.assertEqual(surface.source_uv(face, x, y), list(target.getpixel((x, y))[:2]))
                    self.assertTrue(surface.locate(face, 9, 11)["seam"])

    def test_atlas_excludes_blank_shared_uv_and_custom_shader(self):
        data = model()
        before = revision(data)
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            report = material_audit.audit(data, root, protect={"skins": {"test": [[0, 0, 1, 1]]}})
            faces = read(root / "faces.json")["faces"]
            self.assertEqual(faces[4]["draw"]["mode"], "mapped")
            self.assertIn("pattern", faces[4]["draw"]["bypassed"])
            entry = next(row for row in report["islands"] if 4 in row["ids"])
            self.assertEqual((entry["samples"], entry["protected"]), (15, 1))
            self.assertEqual(entry["highFrequency"], 0)
            self.assertTrue(any(len(row["ids"]) > 1 for row in report["islands"]))
            self.assertEqual(next(row["samples"] for row in report["islands"] if 1 in row["ids"]), 0)
            with gzip.open(root / "windows.jsonl.gz") as f:
                self.assertEqual(sum(1 for line in f if json.loads(line)["samples"]), report["windowCount"])
            with self.assertRaises(ValueError):
                surface.Protection(data, {"materials": ["typo"]})
        self.assertEqual(before, revision(data))

    def test_rgb_only_guard(self):
        a = model()
        b = deepcopy(a)
        b["skins"]["test"]["png"] = texture("#498392")
        with tempfile.TemporaryDirectory() as folder:
            patch = Path(folder) / "B.png"
            patch.write_bytes(base64.b64decode(b["skins"]["test"]["png"]))
            self.assertEqual(distance_review.with_skin(a, patch), b)
            self.assertNotEqual(a, b)
        self.assertEqual(distance_review.freeze(a, b)["status"], "RGB_only")
        for what in ("alpha", "uv", "palette", "glow"):
            c = deepcopy(b)
            if what == "alpha":
                c["skins"]["test"]["png"] = texture("#498392aa")
            elif what == "uv":
                c["bones"][0]["boxes"][0]["mapping"]["faces"]["north"][4] = 90
            elif what == "glow":
                c["skins"]["test"]["glow"] = texture("#498392")
            else:
                c["palette"]["reef"]["color"] = "#7799aa"
            with self.assertRaises(ValueError):
                distance_review.freeze(a, c)
        self.assertEqual(
            distance_review.plan_for(a, {"clips": {"walk": "all"}})["clips"]["walk"], list(range(21))
        )
        for seq in ([2, 2], [2, 1], [4, 30], []):
            with self.assertRaises(ValueError):
                distance_review.plan_for(a, {"clips": {"walk": seq}})

    def test_motion_alignment_visibility_and_counterexample(self):
        face = {"rect": [0, 0, 8, 8], "material": "foil", "bone": "x", "draw": {"mode": "atlas.texel"}}
        faces = [None, face]
        a = {(1, 0, 0): [20, 1, 8, 5, 0, 1], (1, 1, 1): [250, 1, 0, 0, 5, 5]}
        b = {(1, 0, 0): [40, 2, 70, 58, 1, 1], (1, 1, 0): [20, 1, 0, 0, 5, 1]}
        delta = appearance.temporal((0, a), b, faces, 1)
        self.assertEqual(
            (delta["mean"], delta["matched"], delta["lostOrOccluded"], delta["newOrUnaligned"]), (0, 1, 1, 1)
        )
        self.assertEqual(appearance.temporal((0, a), b, faces, 10)["status"], "gap")
        b[1, 0, 0][0] = 80
        alt = appearance.temporal((0, a), b, faces, 1)
        one, two = {"temporal": delta}, {"temporal": alt}
        self.assertEqual(appearance.compare(one, two, 0)["status"], "B_higher")
        self.assertEqual(appearance.compare(two, one, 0)["status"], "B_lower")
        self.assertEqual(appearance.compare(two, one, 20)["status"], "within_noise")
        self.assertEqual(appearance.temporal((0, a), {}, faces, 1)["status"], "insufficient")
