"""No-interpolation and no-write guarantees for read-only studio-grid/1 terrain."""

import unittest
from dataclasses import FrozenInstanceError
from pathlib import Path
from tempfile import TemporaryDirectory

from blockstudio import (
    Scene,
    StudioError,
    TerrainGrid,
    assess_site,
    export_template,
    project_web,
    request,
    web_export,
)
from blockstudio.common import load, save
from blockstudio.web_io import dependency, sha256
from examples.web_handoff import BRIDGE, DIMENSION, HOLE, ORIGIN, WALL, core_scene, reference_grid


class Terrain(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.file = self.root / "grid.json"
        self.bundle = self.root / "core"

    def test_worldstudio_x_fast_inclusive_y_caves(self):
        raw = reference_grid(step=2)
        raw["blocks"].append("minecraft:grass_block")
        raw["columns"][12] = [72, 1, 75, 0, 79, 2, 95, 0]
        raw["layerY"] = {"sample": 75}
        raw["noise"] = {"sample": list(range(64))}
        g = TerrainGrid.from_dict(raw)
        self.assertEqual(g.position(0), [-8, -30])
        self.assertEqual(g.position(12), [0, -28])
        self.assertEqual(g.position(63), [6, -16])
        a = g.column(0, -28, expand=True)
        self.assertEqual(a["runs"], [[72, 72, 1], [73, 75, 0], [76, 79, 2], [80, 95, 0]])
        self.assertEqual(
            a["blocks"],
            ["minecraft:stone"]
            + ["minecraft:air"] * 3
            + ["minecraft:grass_block"] * 4
            + ["minecraft:air"] * 16,
        )
        for i, block in enumerate(a["blocks"]):
            self.assertEqual(g.block((0, i + 72, -28)), block)
        self.assertEqual(g.probe((0, 79, -28))["noise"], {"sample": 12})
        self.assertEqual(g.block((0, 95, -28)), "minecraft:air")
        self.assertEqual(g.probe((0, 96, -28))["reason"], "outside_y")
        self.assertIsNone(g.block((0, 71, -28)))
        self.assertEqual(g.probe((-7, 80, -28))["reason"], "gap")
        self.assertEqual(g.probe((-9, 80, -28))["reason"], "outside")
        self.assertIsNone(g.block((0, 72, -27)))
        self.assertFalse(g.column(0, -27)["known"])

    def test_seed_identity_and_missing_columns(self):
        for seed in ("9007199254740993", str(2**63 - 1), str(-(2**63)), 771):
            g = TerrainGrid.from_dict(reference_grid(seed=seed), seed=str(seed))
            self.assertEqual(g.summary()["seed"], str(seed))
        for seed in (
            9007199254740993,
            True,
            "+11",
            " 77",
            "1.0",
            "0x31",
            "01",
            str(2**63),
            str(-(2**63) - 1),
        ):
            with self.subTest(seed=seed), self.assertRaises(StudioError):
                TerrainGrid.from_dict(reference_grid(seed=seed))
        source = reference_grid()
        for key, invalid in (
            ("format", "studio-grid/2"),
            ("columns", source["columns"][:-1]),
            ("step", 0),
            ("layerY", {"absent": 78}),
            ("noise", {"constructor": []}),
            ("blocks", ["air", "x:y"]),
            ("biome", [-1] * 256),
            ("extra", True),
            ("source", "unknown"),
        ):
            with self.subTest(field=key), self.assertRaises(StudioError) as ctx:
                TerrainGrid.from_dict({**source, key: invalid})
            self.assertTrue({"file", "at", "expected", "actual", "hint"} <= set(ctx.exception.as_dict()))
        for invalid in (
            None,
            [],
            [74, 0, 94, 0],
            [74, 0, 74, 1, 95, 0],
            [95, 3],
            [95],
            [True, 0, 95, 0],
            [72, 0, 95, False],
        ):
            with self.subTest(column=invalid), self.assertRaises(StudioError) as ctx:
                TerrainGrid.from_dict({**source, "columns": [invalid, *source["columns"][1:]]})
            self.assertTrue(ctx.exception.at.startswith("columns[0]"))
        for option in (dict(dimension="minecraft:the_nether"), dict(seed="772")):
            with self.assertRaises(StudioError):
                TerrainGrid.from_dict(source, **option)

    def test_grid_is_immutable_and_never_written_to_nbt(self):
        s = core_scene().compile()
        before = export_template(s)
        src = reference_grid()
        g = TerrainGrid.from_dict(src)
        src["columns"][0][1] = 0
        src["blocks"][1] = "minecraft:lava"
        self.assertEqual(g.block((-8, 72, -30)), "minecraft:stone")
        with self.assertRaises(FrozenInstanceError):
            g.sha256 = "overwritten"
        with self.assertRaises(TypeError):
            g._data["columns"][0][1] = 2
        web_export(s, self.bundle)
        self.assertEqual((self.bundle / "structure.nbt").read_bytes(), before)
        gridhash = g.sha256
        assess_site(self.bundle, g, ORIGIN, dimension=DIMENSION)
        self.assertEqual((self.bundle / "structure.nbt").read_bytes(), before)
        self.assertEqual(g.sha256, gridhash)

    def test_exact_support_entrance_and_coarse_unknown(self):
        web_export(core_scene().compile(), self.bundle)
        for wall, hole, issues in (
            (False, False, []),
            (True, False, [WALL]),
            (False, True, [HOLE]),
            (True, True, [HOLE, WALL]),
        ):
            g = TerrainGrid.from_dict(reference_grid(wall=wall, hole=hole))
            out = assess_site(self.bundle, g, ORIGIN, dimension=DIMENSION, seed="771")
            self.assertEqual(out["status"], "conflict" if issues else "clear")
            self.assertEqual([tuple(v["world"]) for v in out["issues"]], issues)
            self.assertEqual(out["skippedColumns"], 15)
            self.assertEqual(out["checkedColumns"], 31)
            self.assertNotIn(BRIDGE, issues)
        for g in (
            None,
            TerrainGrid.from_dict(reference_grid(step=2)),
            TerrainGrid.from_dict(reference_grid(step=4)),
        ):
            self.assertEqual(assess_site(self.bundle, g, ORIGIN, dimension=DIMENSION)["status"], "unknown")
        g = TerrainGrid.from_dict(reference_grid())
        self.assertEqual(
            assess_site(self.bundle, g, (-80, 56, -94), dimension=DIMENSION)["status"], "unknown"
        )
        with self.assertRaises(StudioError):
            assess_site(self.bundle, g, ORIGIN, dimension="minecraft:overworld")
        with self.assertRaises(StudioError):
            assess_site(self.bundle, g, ORIGIN, dimension=DIMENSION, seed=772)

    def test_explicit_air_overrides_sample_omission_preserves_wall(self):
        g = TerrainGrid.from_dict(reference_grid(wall=True, hole=True))
        doc = core_scene()
        doc.block((80, 26, 47), "minecraft:air")
        doc.block((80, 24, 40), "minecraft:stone")
        web_export(doc.compile(), self.bundle)
        report = assess_site(self.bundle, g, ORIGIN, dimension=DIMENSION)
        self.assertEqual(report["status"], "clear")
        self.assertEqual(g.block(WALL), "minecraft:stone")
        self.assertEqual(g.block(HOLE), "minecraft:air")

    def test_source_hash_revision_seed_and_failed_sample(self):
        raw = reference_grid(seed="9007199254740993")
        raw["source"] = "external"
        save(self.file, raw)
        doc = {
            "format": "web-grid-source/1",
            "id": "gb:sample/1",
            "revision": "source-a",
            "dependencies": [dependency(self.root, "grid.json", "gb:sample/grid")],
            "gridSha256": sha256(self.file),
            "dimension": DIMENSION,
            "seed": raw["seed"],
            "complete": True,
            "order": "x-fast",
            "columns": 256,
            "remaining": 0,
            "missingColumns": 0,
        }
        side = save(self.root / "source.json", doc)
        first = TerrainGrid.read(self.root, seed=raw["seed"])
        self.assertEqual(first.provenance, "source-a")
        for key, bad in (
            ("order", "z-fast"),
            ("gridSha256", "wrong"),
            ("dimension", "test:unknown"),
            ("complete", False),
            ("seed", "-1"),
            ("x0", -4),
            ("dependencies", []),
            ("columns", 55),
        ):
            save(side, {**doc, key: bad})
            with self.subTest(field=key), self.assertRaises(StudioError):
                TerrainGrid.read(self.file)
        self.assertEqual(first.summary()["seed"], raw["seed"])
        self.file.unlink()
        save(
            side, {**doc, "dependencies": [], "complete": False, "state": "incomplete", "missingColumns": 63}
        )
        with self.assertRaises(StudioError) as e:
            TerrainGrid.read(self.root)
        self.assertEqual(e.exception.code, "grid_incomplete")
        self.assertEqual(e.exception.details["actual"]["missingColumns"], 63)

    def test_detail_template_checks_only_written_cells(self):
        s = Scene("test:probe", (4, 4, 4))
        s.block((0, 0, 0), "minecraft:stone")
        s.block((0, 2, 0), "minecraft:air")
        dest = save(self.root / "detail.nbt", export_template(s.compile()))
        grid = TerrainGrid.from_dict(reference_grid())
        report = grid.compare_nbt(dest, (-8, 80, -30), expected_sha256=sha256(dest))
        self.assertTrue(report["verified"])
        self.assertEqual(report["matched"], 2)
        self.assertEqual(grid.compare_nbt(dest, (-8, 77, -30))["mismatched"], 1)
        self.assertEqual(grid.compare_nbt(dest, (20, 77, -30))["unknown"], 2)
        with self.assertRaises(StudioError):
            grid.compare_nbt(dest, (-8, 80, -30), expected_sha256="0" * 64)

    def test_site_cli_maps_and_bounded_queries(self):
        web_export(core_scene().compile(), self.bundle)
        save(self.file, reference_grid(wall=True, hole=True))
        doc = {
            "command": "web site",
            "args": [str(self.bundle), str(self.file)],
            "options": {
                "origin": ORIGIN,
                "dimension": DIMENSION,
                "seed": "771",
                "limit": 1,
                "map": str(self.root / "report.png"),
                "out": str(self.root / "report.json"),
            },
        }
        r = request(doc)
        self.assertEqual(r["total"], 2)
        self.assertEqual(len(r["issues"]), 1)
        self.assertTrue(r["truncated"])
        self.assertEqual(len(load(self.root / "report.json")["issues"]), 2)
        self.assertTrue((self.root / "report.png").read_bytes().startswith(b"\x89PNG"))
        self.assertFalse(request([doc])["ok"])
        grid = TerrainGrid.from_dict(reference_grid(step=2))
        info = grid.map(self.root / "gaps.png", projection=project_web(self.bundle, ORIGIN))
        self.assertGreater(info["samplePitchPx"], info["sampleSizePx"])
        r = request(
            {
                "command": "web grid",
                "args": [str(self.file)],
                "options": {"at": [WALL, HOLE], "column": [-8, -30]},
            }
        )
        self.assertEqual([m["block"] for m in r["probes"]], ["minecraft:stone", "minecraft:air"])
