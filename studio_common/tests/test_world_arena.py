"""Regression for WorldStudio arena placement, line clipping, evidence and optional adapters."""

import base64
import json
import math
import tempfile
import unittest
from importlib.util import find_spec
from pathlib import Path

from studio_common import mcp
from studio_common.project import StudioError, read, save
from WorldStudio import Project
from WorldStudio.arena import blocks, compile_arena
from WorldStudio.arena_lab import fixture
from WorldStudio.arena_review import build, capture, measure, review
from WorldStudio.arena_shapes import rotate_state, trace

ROOT = Path(__file__).resolve().parents[2]
COVER = ROOT / "BlockStudio/examples/refraction_arena.json"


class Range(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.source = self.root / "arena.json"
        self.doc = read(ROOT / "examples/arena.json")
        save(self.source, self.doc)
        self.flat = compile_arena(self.doc)

    def tool(self, **params):
        response = mcp.call(Project, self.root, "world_arena", {"source": "arena.json", **params})
        return json.loads(response["content"][0]["text"])

    def sample(self, name="flat", **kw):
        plan = compile_arena(self.doc, name)
        return fixture(self.root / name, plan, blocks(plan), **kw)

    def test_repeat_and_units(self):
        one = self.tool(output="first")
        self.assertEqual(one["status"], "planned")
        self.assertFalse(one["serverClipVerified"])
        self.assertEqual(one["columns"], 988)
        second = self.tool(output="second")
        self.assertEqual(one["placementRevision"], second["placementRevision"])
        self.assertEqual(read(self.root / "first/placement.json"), self.flat)
        self.assertEqual(self.flat["anchors"]["eye"], [128.5, 81.62, -139.5])
        self.assertEqual(self.flat["anchors"]["aim"], [128.5, 81.02, -139.5])
        for camera in self.flat["cameras"]:
            boss = self.flat["anchors"]["boss"]
            distance = math.dist(boss[::2], camera["eye"][::2])
            self.assertAlmostEqual(distance, camera["distance"])
            self.assertEqual(camera["camera"]["worldPos"], camera["eye"])
        with self.assertRaises(FileExistsError):
            self.tool(output="first")

    def test_rotated_negative_projection(self):
        for angle, vec in zip((0, 90, 180, 270), ((0, 1), (-1, 0), (0, -1), (1, 0))):
            doc = {**self.doc, "rotation": angle, "origin": [-16, 21, -31]}
            plan = compile_arena(doc, "steps")
            a = plan["anchors"]
            self.assertEqual(a["boss"], [-15.5, 21, -30.5])
            self.assertEqual(a["player"], [-15.5 + 20 * vec[0], 21, -30.5 + 20 * vec[1]])
            beam = measure(plan, blocks(plan))["beam"]
            self.assertEqual(beam["at"], [-16 + 8 * vec[0], 23, -31 + 8 * vec[1]])
            self.assertAlmostEqual(math.dist(beam["end"][::2], a["boss"][::2]), 8)
            self.assertTrue(beam["beforeAim"])

    def test_partial_blocks_and_floor_after_player(self):
        slab = compile_arena(self.doc, "slab")
        actual = measure(slab, blocks(slab))
        flat = measure(self.flat, blocks(self.flat))
        self.assertEqual(actual["beam"], flat["beam"])
        self.assertFalse(actual["beam"]["beforeAim"])
        self.assertEqual(actual["beam"]["at"][1], 79)
        self.assertEqual(actual["camera.15"]["status"], "blocked")
        self.assertEqual(actual["camera.60"]["status"], "clear")
        ridge = compile_arena(self.doc, "ridge")
        self.assertEqual(measure(ridge, blocks(ridge))["camera.60"]["status"], "blocked")

    def test_clip_fence_water_and_unknown(self):
        state = "minecraft:oak_fence[north=false,east=true,south=false,west=false,waterlogged=false]"
        self.assertIn("south=true", rotate_state(state, 1))

        def cast(s, y):
            return trace(lambda p: s if p == (0, 0, 0) else "minecraft:air", [0.5, y, -2], [0.5, y, 2])

        self.assertEqual(cast(state, 0.6)["end"], [0.5, 0.6, 0.375])
        self.assertEqual(cast(state, 1.25)["status"], "clear")
        self.assertEqual(cast("minecraft:water", 0.6)["status"], "clear")
        self.assertEqual(cast("mod:unidentified", 0.6)["status"], "unknown")
        self.assertEqual(cast(None, 0.6)["reason"], "unread")

    def test_readback_vs_control(self):
        self.sample()
        self.sample("steps")
        result = self.tool(
            output="review",
            readback="steps/index.json",
            baseline="flat/index.json",
            options={"case": "steps"},
        )
        self.assertEqual(result["status"], "pass")
        self.assertFalse(result["serverClipVerified"])
        self.assertEqual(result["scope"], "fixture")
        beam = next(row for row in result["changesFromBaseline"] if row["ray"] == "beam")
        self.assertEqual(beam["column"], [128, -152])
        self.assertEqual(result["changesFromFlat"], result["changesFromBaseline"])
        plan = read(self.root / "review/placement.json")
        self.assertEqual(plan["anchorRevision"], self.flat["anchorRevision"])
        self.assertEqual(plan["group"], "terrain")

    def test_wrong_and_unread(self):
        cells = blocks(self.flat)
        cells[128, 82, -152] = "minecraft:stone"
        bad = fixture(self.root / "wrong", self.flat, cells)
        report, _, wrong = review(self.flat, self.flat, {"readback": bad})
        self.assertEqual(report["status"], "failed")
        self.assertEqual(report["firstFailure"]["at"], [128, 82, -152])
        self.assertEqual(len(wrong), 1)
        self.assertEqual(report["differences"][0]["column"], [128, -152])
        lost = self.sample(missing=[[8, -7]])
        report, _, _ = review(self.flat, self.flat, {"readback": lost})
        self.assertEqual(report["status"], "incomplete")
        self.assertEqual(report["missingChunks"], [[8, -7]])
        self.assertEqual(report["fromColumns"]["camera.60"]["status"], "unknown")
        self.assertEqual(len(report["fromColumns"]["beam"]["unloaded"]), 1)

    def test_mismatched_clock_environment_and_evidence(self):
        path = self.sample()

        def test(doc):
            save(path.parent / "copy.json", doc)
            return review(self.flat, self.flat, {"readback": path.parent / "copy.json"})[0]

        for field, val in (("weather", "rain"), ("dayTime", 7000), ("rays", {})):
            doc = read(path)
            doc["arena"][field] = val
            self.assertEqual(test(doc)["status"], "incomplete" if field == "rays" else "failed")
            (path.parent / "copy.json").unlink()
        for key in ("clock", "revision", "seed"):
            doc = read(path)
            if key == "clock":
                doc["tiles"][0]["gameTime"] += 1
            elif key == "revision":
                doc["arena"]["placementRevision"] = "stale"
            else:
                doc["seed"] = "99"
            with self.assertRaises(StudioError):
                test(doc)
            (path.parent / "copy.json").unlink()
        doc = read(path)
        doc["arena"]["rays"]["beam"]["end"][0] += 0.01
        self.assertEqual(test(doc)["status"], "failed")

    def test_invalid_inputs_and_escape(self):
        for args in (
            {"rotation": -90},
            {"floor": [-6, -3, 6, 9]},
            {"height": 1},
            {"seed": "01"},
            {"variants": {"..": []}},
            {"variants": {"box": [{"box": [0, 0, 1, 0, 0, 1], "state": "minecraft:stone_slab"}]}},
        ):
            with self.subTest(args=args), self.assertRaises(StudioError) as err:
                compile_arena({**self.doc, **args})
            self.assertIn("code", err.exception.details)
        with self.assertRaises(StudioError):
            self.tool(output="bad", readback="../out.json")
        with self.assertRaises(StudioError):
            self.tool(output="bad", baseline="arena.json")
        self.assertFalse((self.root / "bad").exists())

    def test_blocked_stand_not_exported(self):
        self.doc["variants"]["unsafe"] = [{"box": [0, 0, 20, 0, 1, 20], "state": "minecraft:stone"}]
        save(self.root / "unsafe.json", self.doc)
        with self.assertRaises(StudioError):
            build(self.root / "unsafe.json", self.root / "bad", {}, case="unsafe", layout=True)
        self.assertFalse((self.root / "bad").exists())

    def test_probe_protocol_without_game(self):
        path = self.sample()
        index = read(path)

        class Stub:
            meta = {"seed": index["seed"], "mods": [], "profile": "minimal"}
            drift = False

            def call(self, verb, **params):
                assert verb == "plugin" and params["plugin"] == "worldprobe"
                dim = params["dimension"]
                ret = {**index["dimensions"][dim], "gameTime": 1085, "dimension": dim, "seed": params["seed"]}
                if params["action"] == "arena":
                    return {**ret, "weather": "clear", "dayTime": 6000, "rays": index["arena"]["rays"]}
                assert params["action"] == "chunk" and not params["generate"] and not params["base"]
                x, z = params["cx"], params["cz"]
                row = next(r for r in index["tiles"] if (r["cx"], r["cz"]) == (x, z))
                content = (path.parent / "tiles" / (row["sha256"] + ".json.gz")).read_bytes()
                return {
                    **ret,
                    "cx": x,
                    "cz": z,
                    "tile": base64.b64encode(content),
                    "fetchNanos": 20,
                    "gameTime": 1085 + int(self.drift),
                }

        fake = Stub()
        who = {"dimension": self.doc["dimension"], "actor": "test", "cast": "test-a", "startGameTime": 1000}
        snap = capture(fake, self.source, self.root / "stub", instance=who)
        self.assertEqual(read(snap)["arena"]["skillTick"], 85)
        fake.drift = True
        with self.assertRaises(StudioError):
            capture(fake, self.source, self.root / "drift")
        self.assertFalse((self.root / "drift").exists())

    @unittest.skipUnless(find_spec("blockstudio") and COVER.is_file(), "optional BlockStudio fixture")
    def test_cover_handoff_and_dynamic_base(self):
        cover = read(COVER)
        for rot in (0, 90, 180, 270):
            for case in ("flat", "wall", "slit", "dynamic"):
                scene = compile_arena({**self.doc, "rotation": rot}, case, cover={**cover, "rotation": rot})
                packet = scene["cover"]
                self.assertEqual(packet["templateRotation"], 0)
                ray = measure(scene, blocks(scene))["beam"]
                self.assertLess(math.dist(ray["end"], packet["expected"]["endpoint"]), 1e-5)
                self.assertEqual(ray["beforeAim"], case == "wall")
                if case == "dynamic":
                    self.assertEqual(packet["base"], "empty")
                    self.assertEqual(packet["schedule"]["operations"][0]["tick"], 85)
        for key, value in (("seed", 50), ("distance", 17), ("rotation", 90)):
            with self.assertRaises(StudioError):
                compile_arena(self.doc, cover={**cover, key: value})

    @unittest.skipUnless(find_spec("blockstudio") and find_spec("gamebridge"), "optional layout dependencies")
    def test_layout_roundtrip_with_air(self):
        from blockstudio.chunks import assemble
        from gamebridge.layout import read_layout

        result = self.tool(output="export", options={"layout": True, "case": "steps"})
        folder = self.root / "export/layout"
        self.assertEqual(result["layout"]["revision"], read_layout(folder)["revision"])
        layout = assemble(folder / "layout.json")
        expected = blocks(compile_arena(self.doc, "steps"))
        self.assertEqual(len(layout.grid), len(expected))
        for offset, cell in layout.grid.items():
            p = tuple(x + y for x, y in zip(offset, layout.origin))
            self.assertEqual(str(cell.state), expected[p])
