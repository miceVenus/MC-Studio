"""Static pack visibility tests, independent of a game installation or a registry dump."""

import json
import struct
import tempfile
import unittest
import zipfile
import zlib
from pathlib import Path

from blockstudio import Catalog, PickMap, Scene, StudioError, render
from blockstudio.assets import DIRS
from blockstudio.common import save
from blockstudio.preview import payload
from blockstudio.render import browser_binary


def texture(hole=False):
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    row = bytes((55, 90, 25, 255)) * 4
    middle = row[:4] + bytes(8) + row[-4:] if hole else row
    pixels = b"".join(b"\0" + r for r in (row, middle, middle, row))
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">2I5B", 4, 4, 8, 6, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(pixels))
        + chunk(b"IEND", b"")
    )


def pack(path):
    def part(lo, hi, sides=DIRS):
        return {"from": lo, "to": hi, "faces": {s: {"texture": "#all", "cullface": s} for s in sides}}

    cube = part([0, 0, 0], [16, 16, 16])
    models = {
        "cube": {"elements": [cube]},
        "button": {"elements": [part([5, 0, 6], [11, 2, 10])]},
        "cross": {
            "elements": [
                {
                    "from": [0, 0, 8],
                    "to": [16, 16, 8],
                    "rotation": {"axis": "y", "angle": a, "rescale": True},
                    "faces": {s: {"texture": "#all"} for s in ("north", "south")},
                }
                for a in (-45, 45)
            ]
        },
        # Full bounds, all eight corners and every cull direction, but an open middle.
        "frame": {"elements": [part([x, 0, 0], [x + 2, 16, 16]) for x in (0, 14)]},
        "missing": {"elements": [part([0, 0, 0], [16, 16, 16], DIRS[1:])]},
        "cutout": {"parent": "qa:block/cube", "textures": {"all": "qa:block/holes"}},
        "overlay": {"elements": [cube, part([0, 0, 0], [16, 16, 16], ["up"])]},
        "clear": {"parent": "qa:block/cube", "render_type": "minecraft:translucent"},
        "clear_post": {"parent": "qa:block/button", "render_type": "minecraft:translucent"},
    }
    variants = {"form=" + k: {"model": "qa:block/" + k} for k in models}
    variants["form=rotated"] = {"model": "qa:block/cube", "x": 90, "y": 270, "uvlock": True}
    with zipfile.ZipFile(path, "w") as jar:
        jar.writestr("assets/qa/blockstates/object.json", json.dumps({"variants": variants}))
        for name, doc in models.items():
            if "parent" not in doc:
                doc["textures"] = {"all": "qa:block/solid"}
            jar.writestr(f"assets/qa/models/block/{name}.json", json.dumps(doc))
        jar.writestr("assets/qa/textures/block/solid.png", texture())
        jar.writestr("assets/qa/textures/block/holes.png", texture(True))
    return path


def sample(*forms):
    s = Scene("qa:sample", (len(forms), 3, 1))
    s.box((0, 0, 0), (len(forms) - 1, 0, 0), "minecraft:stone", uid="soil")
    for x, form in enumerate(forms):
        s.block((x, 1, 0), f"qa:object[form={form}]")
    return s


class Occlusion(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.jar = pack(self.root / "shapes.jar")

    def test_resolved_variants_and_real_coverage(self):
        forms = (
            "button",
            "cross",
            "missing",
            "frame",
            "cutout",
            "clear",
            "clear_post",
            "cube",
            "rotated",
            "overlay",
        )
        scene = sample(*forms).compile()
        data, stats = payload(scene, [self.jar])
        self.assertEqual(stats["model_states"], len(forms))
        by_state = {m["id"]: m for m in data["palette"]}
        self.assertTrue(by_state["minecraft:stone"]["full"])
        for form in forms:
            with self.subTest(form=form):
                mat = by_state[f"qa:object[form={form}]"]
                self.assertEqual(mat["full"], form in ("cube", "rotated", "overlay"))
                self.assertEqual(mat["merge"], form == "clear")

    def test_texture_override_and_explicit_non_solid_remain_effective(self):
        scene = sample("cube")

        def full(*assets, catalog=None):
            data, _ = payload(scene.compile(catalog=catalog), assets)
            return next(m["full"] for m in data["palette"] if m["id"].startswith("qa:"))

        overlay = self.root / "pack"
        save(overlay / "assets/qa/textures/block/solid.png", texture(True))
        self.assertFalse(full(self.jar, overlay))
        self.assertTrue(full(overlay, self.jar))
        catalog = Catalog({"blocks": {"minecraft:stone": {}, "qa:object": {"solid": False}}})
        self.assertFalse(full(self.jar, catalog=catalog))
        scene.data["appearance"] = {"qa:object": {"boxes": [[5, 0, 5, 11, 8, 11]]}}
        self.assertFalse(full(self.jar))
        scene.data["appearance"] = {"qa:object": {"texture": "qa:block/holes"}}
        self.assertFalse(full(self.jar))

    def test_top_view_picks_soil_around_partial_blocks_and_through_holes(self):
        try:
            browser_binary()
        except StudioError:
            self.skipTest("No WebGL2 renderer installed")
        scene = sample("button", "frame", "cutout", "cube").compile()
        render(
            scene,
            self.root,
            assets=[self.jar],
            width=512,
            height=128,
            eye=(2, 6, 0.5),
            target=(2, 0, 0.5),
            ortho_height=1,
        )
        with PickMap(self.root / "hero.png") as image:
            for col, x in enumerate((105, 192, 320)):
                hit = image.pick(x, 64)
                self.assertTrue(hit["hit"], (col, x))
                self.assertEqual(hit["pos"], (col, 0, 0))
                self.assertEqual(hit["node"]["uid"], "@soil")
                self.assertEqual(hit["normal"], [0, 1, 0])
            self.assertEqual(image.pick(64, 64)["pos"], (0, 1, 0))
            self.assertEqual(image.pick(448, 64)["pos"], (3, 1, 0))
