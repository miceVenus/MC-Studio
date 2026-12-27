"""Layer composition, whole-map NBT and reversible ground fitting."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from blockstudio import (
    Level,
    PackedMap,
    Scene,
    StudioError,
    export_markers,
    export_template,
    nbt,
    open_map,
    request,
)
from blockstudio.common import load
from blockstudio.mcp import Workspace
from blockstudio.volume import CROWN
from blockstudio.web_markers import check_markers

AIR = "minecraft:air"
STONE = "minecraft:stone"
DIRT = "minecraft:dirt"
WOOD = "minecraft:oak_planks"


def slope(**fit):
    s = Scene("test:hills", (16, 12, 15))
    s.box((0, 0, 0), (15, 1, 14), DIRT)
    s.box((5, 2, 0), (15, 3, 14), "minecraft:grass_block")
    s.box((8, 4, 0), (15, 5, 14), STONE)
    piece = Scene("test:step", (7, 4, 3))
    piece.box((0, 0, 0), (6, 0, 2), WOOD, uid="deck")
    piece.marker("start", "point", (0, 1, 1), uid="start").marker("finish", "point", (6, 1, 1), uid="finish")
    level = Level("test:level", s.data["size"], origin=(-21, 64, 3))
    level.layer("terrain", "terrain", s)
    level.layer(
        "deck", "structure", piece, (3, 2, 4), fit={"blend": 2, "fill": "minecraft:cobblestone", **fit}
    )
    level.route("walk", "deck/@start", "deck/@finish", engine="tiles")
    return level


class Volumes(unittest.TestCase):
    def test_binary_arrays_legacy_and_large(self):
        buf = bytes([0, 127, 128, 254, 255])
        data = nbt.encode({"bytes": nbt.typed("byte_array", buf)})
        self.assertEqual(nbt.decode(data)["bytes"]["value"], [0, 127, -128, -2, -1])
        self.assertEqual(nbt.decode(data, raw_bytes=True)["bytes"]["value"], buf)
        # More than the standard 8M Python-list element limit. Keep one contiguous buffer.
        raw = nbt.encode({"x": nbt.typed("byte_array", bytes(8388609))})
        with self.assertRaises(StudioError):
            nbt.decode(raw)
        self.assertEqual(len(nbt.decode(raw, raw_bytes=True)["x"]["value"]), 8388609)

    def test_packed_order_origin_and_legacy_roundtrip(self):
        buf = bytearray(4 * 3 * 6)
        buf[(4 * 4 + 2) * 3 + 1] = 1
        s = PackedMap(
            (4, 3, 6),
            [AIR, STONE],
            buf,
            origin=(-2, 0, -3),
            format=CROWN,
            markers={"format": CROWN, "points": {"landing": [0, 1, 1]}},
        )
        self.assertEqual(s.markers["landing"]["at"], (2, 1, 4))
        self.assertEqual(str(s.grid.get((2, 1, 4)).state), STONE)
        self.assertIsNone(s.grid.get((-1, 1, 0)))
        buf[31] = 1
        self.assertEqual(s.voxels[31], 0)
        with TemporaryDirectory() as tmp:
            p = s.save(Path(tmp) / "map.nbt")
            doc = open_map(p, markers=s.plan)
            self.assertEqual(doc.voxels, s.voxels)
            self.assertEqual(doc.origin, s.origin)
            self.assertEqual(doc.encode(), s.encode())
            with self.assertRaises(StudioError):
                s.save(p)
            with self.assertRaises(StudioError):
                open_map(p, strict=True)
            p2 = Path(tmp) / "full.nbt"
            table = [f"test:state_{i}" for i in range(256)]
            full = PackedMap([16, 8, 2], table, bytes(range(256)), origin=[-40, -2, 5])
            full.save(p2)
            again = open_map(p2)
            self.assertEqual(again.voxels, full.voxels)
            self.assertEqual(str(again.grid.get((15, 7, 1)).state), table[-1])

    def test_invalid_palette_size_and_markers(self):
        for size, palette, buf, extra, code in (
            ((2, 3, 3), [AIR], bytes(10), {}, "map_size"),
            ((2, 2, 2), [AIR], bytes(7) + b"\x01", {}, "map_palette"),
            ((2, 2, 2), [AIR], bytes(8), {"format": CROWN}, "map_origin"),
            ((2, 2, 2), [AIR], bytes(8), {"markers": {"points": {"o": [2, 0, 0]}}}, "out_of_bounds"),
            (
                (2, 2, 2),
                [AIR],
                bytes(8),
                {"markers": {"points": {"o": [0, 0, 0]}, "chests": {"o": [1, 0, 0]}}},
                "map_markers",
            ),
        ):
            with self.assertRaises(StudioError) as e:
                PackedMap(size, palette, buf, **extra)
            self.assertEqual(e.exception.code, code)
            if code == "map_palette":
                self.assertEqual(e.exception.details["world"], (1, 1, 1))

    def test_dense_base_sparse_overlay_reversal_and_cropping(self):
        size = (256, 256, 256)
        base = PackedMap(size, [STONE], bytes(256**3), origin=(-128, -64, -128))
        tunnel = Scene("test:tunnel", [2, 3, 2])
        tunnel.clear((0, 0, 0), (1, 1, 1)).block((1, 2, 1), WOOD, uid="lintel")
        level = Level("test:map", base=base).layer("vault", "structure", tunnel, (-1, 20, 3), space="world")
        v = level.compile()
        self.assertEqual(len(v.grid.cells), 9)
        self.assertEqual(len(v.terrain.cells), 0)
        cell = v.inspect((-1, 20, 3), world=True)
        self.assertTrue(cell["result"]["air"])
        self.assertEqual(cell["stack"][0]["block"], STONE)
        self.assertEqual(v.inspect((0, 22, 4), world=True)["result"]["node"], "vault/@lintel")
        with self.assertRaisesRegex(StudioError, "region"):
            v.crop()
        c = v.crop([-1, 20, 3, 0, 22, 4], world=True).compile()
        self.assertEqual(c.origin, (-1, 20, 3))
        self.assertEqual(len(c.grid), 12)
        self.assertEqual(sum(c.state.air for c in c.grid.values()), 8)
        old = v.project_revision
        clean = level.edit("vault", enabled=False).compile()
        self.assertNotEqual(clean.project_revision, old)
        self.assertIs(v.source["layers"][0]["enabled"] if "enabled" in v.source["layers"][0] else True, True)
        self.assertEqual(clean.packed().voxels, base.voxels)
        self.assertEqual(v.inspect((-1, 20, 3), world=True)["stack"][1]["layer"], "vault")
        with self.assertRaises(StudioError):
            level.save("unused.json")

    def test_omission_and_nbt_require_explicit_resolution(self):
        part = Scene("demo:part", (3, 2, 2))
        part.block((0, 0, 0), STONE).clear((1, 0, 0), (1, 0, 0))
        v = Level("test:map", (3, 2, 2)).layer("house", "structure", part).compile()
        self.assertIsNone(v.inspect((2, 0, 0))["result"])
        self.assertTrue(v.inspect((1, 0, 0))["result"]["air"])
        self.assertEqual(len(v.crop().compile().grid), 2)
        with self.assertRaises(StudioError) as e:
            v.packed()
        self.assertEqual(e.exception.code, "map_omits")
        self.assertEqual(e.exception.details["omitted"], 10)
        self.assertTrue(v.packed(fill_air=True).grid.get((2, 0, 0)).state.air)
        part.block((2, 0, 0), "minecraft:barrel", nbt={"id": "minecraft:barrel"})
        v = Level("test:map", (3, 2, 2)).layer("house", "structure", part).compile()
        with self.assertRaises(StudioError) as e:
            v.packed(fill_air=True)
        self.assertEqual(e.exception.code, "map_nbt")
        self.assertEqual(v.crop().compile().grid[(2, 0, 0)].nbt, {"id": "minecraft:barrel"})


class Fitting(unittest.TestCase):
    def test_median_graded_skirt_markers_and_undo(self):
        level = slope()
        v = level.compile()
        fit = v.layers[1]["fit"]
        self.assertEqual(
            (fit["shift"], fit["columns"], fit["fill"], fit["cut"], fit["blend_columns"]), (2, 21, 28, 28, 32)
        )
        self.assertEqual(v.layers[1]["world"], (-18, 68, 7))
        for x in range(3, 10):
            for z in range(4, 7):
                self.assertFalse(v.grid.get((x, 3, z)).state.air)
                self.assertEqual(str(v.grid.get((x, 4, z)).state), WOOD)
        self.assertEqual(v.inspect((3, 2, 4))["result"]["node"], "deck/@ground")
        self.assertEqual(v.inspect((3, 4, 4))["result"]["node"], "deck/@deck")
        self.assertEqual(v.markers["deck/start"]["world"], (-18, 69, 8))
        check_markers(export_markers(v))
        r = v.audit()
        self.assertEqual(r["routes"][0]["steps"], 6)
        flat = v.crop().compile()
        self.assertEqual(flat.markers, v.markers)
        self.assertEqual({k: c.state for k, c in flat.grid.items()}, {k: c.state for k, c in v._effective()})
        p = v.packed(fill_air=True)
        self.assertEqual(p.markers, v.markers)
        original = level.edit("deck", enabled=False).compile()
        self.assertIsNone(original.inspect((3, 2, 4))["result"])
        self.assertEqual(str(original.grid.get((8, 5, 4)).state), STONE)
        self.assertEqual(level.edit("deck", enabled=True).compile().layers[1]["fit"], fit)

    def test_budget_boundaries_avoid_water_and_protect(self):
        for opts, code in [
            ({"max_shift": 1}, "fit_shift"),
            ({"max_cut": 1}, "fit_conflict"),
            ({"max_fill": 0}, "fit_conflict"),
            ({"protect": [[3, 2, 4, 3, 2, 4]]}, "fit_conflict"),
            ({"ground": [STONE]}, "fit_ground"),
        ]:
            with self.assertRaises(StudioError) as e:
                slope(**opts).compile()
            self.assertEqual(e.exception.code, code)
            self.assertEqual(e.exception.details["layer"], "deck")
        v = slope(protect=[[2, 2, 4, 2, 2, 4]]).compile()
        self.assertIsNone(v.grid.get((2, 2, 4)))
        self.assertGreater(v.layers[1]["fit"]["skipped"]["protected"], 0)
        self.assertEqual(slope(method="highest").compile().layers[1]["fit"]["shift"], 4)
        self.assertEqual(slope(method="lowest").compile().layers[1]["fit"]["shift"], 0)
        small = Scene("test:step", [1, 1, 1]).block((0, 0, 0), STONE)
        for fluid in ("minecraft:water", "minecraft:lava"):
            s = Scene("test:river", [1, 5, 1]).block((0, 0, 0), DIRT).block((0, 1, 0), fluid)
            with self.assertRaises(StudioError) as error:
                Level("demo:map", [1, 5, 1]).layer("river", "terrain", s).layer(
                    "obj", "structure", small, (0, 2, 0), fit={}
                ).compile()
            self.assertEqual(error.exception.code, "fit_ground")

    def test_bridge_above_underpass_stays_open_and_tunnel_is_protected(self):
        # Span is above the underground footpath. Only the two end columns support it.
        s = Scene("test:river", (11, 9, 9)).box((0, 0, 0), (10, 0, 8), DIRT)
        for x in (1, 9):
            s.box((x, 1, 4), (x, 3, 4), STONE)
        bridge = Scene("test:span", (9, 3, 1)).box((0, 0, 0), (8, 0, 0), WOOD)
        for i, (x, X, role) in enumerate(
            [(0, 0, "bearing"), (8, 8, "bearing"), (1, 6, "bridge"), (7, 7, "overhang")]
        ):
            bridge.marker(
                "zone" + str(i),
                "region",
                (x, 0, 0),
                to=(X, 0, 0),
                purpose="foundation",
                role=role,
                uid="z" + str(i),
            )
        level = Level("test:level", (11, 9, 9)).layer("banks", "terrain", s)
        level.layer("deck", "structure", bridge, (1, 2, 4), fit={"blend": 2, "protect": [(4, 1, 0, 6, 3, 8)]})
        level.route("tunnel", (5, 1, 0), (5, 1, 8), engine="tiles", policy={"max_steps": 8})
        view = level.compile()
        self.assertEqual(view.layers[1]["fit"]["columns"], 2)
        self.assertEqual(view.layers[1]["fit"]["support"], "declared")
        self.assertTrue(view.audit()["passed"])
        for x in range(2, 9):
            self.assertIsNone(view.grid.get((x, 2, 4)))
        cutter = Scene("test:dig", (1, 1, 1)).clear((0, 0, 0), (0, 0, 0))
        level.layer("tunnel", "structure", cutter, (1, 3, 4)).order(["banks", "tunnel", "deck"])
        with self.assertRaises(StudioError) as error:
            level.compile()
        self.assertEqual(error.exception.details["reason"], "support_changed")

    def test_layer_validation_and_overlap_behavior(self):
        a = Scene("test:a", [1, 2, 1]).block((0, 0, 0), STONE)
        b = Scene("test:b", [1, 2, 1]).block((0, 0, 0), WOOD)
        d = Level("test:l", [2, 4, 1])
        d.layer("lower", "terrain", a).layer("upper", "structure", b)
        self.assertEqual(d.compile().summary()["overwrites"], 1)
        self.assertEqual(
            d.edit("upper", mode="keep").compile().inspect((0, 0, 0))["result"]["layer"], "lower"
        )
        with self.assertRaises(StudioError):
            d.edit("upper", mode="error").compile()
        with self.assertRaises(StudioError):
            d.layer("lower", "terrain", b)
        with self.assertRaises(StudioError):
            d.edit("upper", mode="replace", kind="mechanism").compile()
        with self.assertRaises(StudioError):
            d.edit("upper", kind="structure", at=(2, 0, 0)).compile()
        with self.assertRaises(StudioError):
            d.order(["lower"])
        with self.assertRaises(StudioError):
            d.edit("upper", at=(1, 0, 0)).order(["upper", "lower"]).compile()

    def test_relative_components_and_version_pinning(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            piece = Scene("test:panel", [1, 5, 1], params={"height": 3})
            piece.box((0, 0, 0), (0, {"$expr": "height-1"}, 0), STONE, uid="face")
            piece.save(folder / "piece.json")
            data = Level("test:demo", (8, 8, 8))
            data.layer("north", "structure", "piece.json", params={"height": 5})
            data.layer("south", "structure", "piece.json", (5, 0, 0))
            p = data.save(folder / "level.json")
            scene = open_map(p)
            self.assertEqual(len(scene.grid.cells), 8)
            self.assertEqual(scene.inspect((0, 4, 0))["result"]["node"], "north/@face")
            self.assertIsNone(scene.inspect((5, 4, 0))["result"])
            data.edit("south", revision=scene.layers[1]["revision"]).save(p)
            piece.block((0, 4, 0), WOOD).save(folder / "piece.json")
            with self.assertRaises(StudioError) as e:
                open_map(p)
            self.assertEqual(e.exception.code, "stale_revision")
            data.edit("south", revision=None).save(p)
            self.assertNotEqual(open_map(p).project_revision, scene.project_revision)
            data.layer("outside", "decoration", "../blockstudio-other.json").save(p)
            with self.assertRaises(StudioError) as e:
                open_map(p)
            self.assertEqual(e.exception.code, "reference")

    def test_marker_projection_layer_uid_prefix_and_native_import(self):
        hooks = Scene("test:hooks", (5, 5, 5), origin=(5, 10, 10))
        hooks.marker("way", "path", (0, 1, 1), path=[(0, 1, 1), (1, 2, 1)], uid="line")
        hooks.marker("room", "region", (2, 1, 0), to=(4, 3, 3), uid="room")
        hooks.marker("fx", "vfx", (1, 2, 1), uid="fx", pathUid="@line")
        level = Level("test:level", (32, 32, 32), origin=(-18, 20, 45))
        level.layer("logic", "mechanism", hooks, (-16, 25, 50), space="world")
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            base = Scene("test:block", [2, 1, 2]).block((0, 0, 0), STONE).compile()
            (folder / "stone.nbt").write_bytes(export_template(base))
            level.layer("house", "structure", "stone.nbt")
            v = Level.read(level.save(folder / "l.json")).compile()
            self.assertEqual(len(v.grid.cells), 1)
            self.assertEqual(v.markers["logic/way"]["world_path"], [(-16, 26, 51), (-15, 27, 51)])
            self.assertEqual(v.markers["logic/room"]["world_to"], (-12, 28, 53))
            self.assertEqual(v.markers["logic/fx"]["data"]["pathUid"], "logic/@line")
            c = v.crop((2, 5, 5, 3, 7, 7)).compile()
            self.assertNotIn("logic/room", c.markers)
            self.assertEqual(c.markers["logic/way"]["path"], [(0, 1, 1), (1, 2, 1)])
            self.assertEqual(c.markers["logic/way"]["world_path"], v.markers["logic/way"]["world_path"])
            check_markers(export_markers(c))


class LevelFlow(unittest.TestCase):
    def test_level_editor_history_gates_and_preview(self):
        with TemporaryDirectory() as tmp:
            folder = Path(tmp)
            lev = slope()
            wall = Scene("test:wall", [1, 3, 1]).box((0, 0, 0), (0, 2, 0), STONE, uid="stone")
            lev.layer("gate", "structure", wall, (6, 5, 5), enabled=False)
            lev.data["routes"]["routes"][0]["policy"] = {"max_steps": 6}
            p = lev.save(folder / "l.json")
            old = load(p)
            info = request({"command": "level inspect", "args": [str(p)], "options": {"limit": 1}})
            self.assertEqual(info["layer_count"], 3)
            self.assertTrue(info["more"])
            patch = {"layers": [{"uid": "gate", "enabled": True}]}
            base = {"command": "level edit", "args": [str(p), "-"], "stdin": patch}
            dry = request({**base, "options": {"dry_run": True}})
            self.assertEqual(dry["routes"]["changes"], {"longer": 1})
            self.assertEqual(dry["routes"]["routes"][0]["change"]["first_break"]["node"], "gate/@stone")
            self.assertEqual(load(p), old)
            trial = request({**base, "options": {"enforce": True}})
            self.assertFalse(trial["ok"])
            self.assertEqual(load(p), old)
            self.assertFalse((folder / ".blockstudio").exists())
            w = Workspace(folder)
            out = w.call("build_level", {"file": p.name, "tag": "before"})
            self.assertTrue(Path(out["files"]["viewer"]).is_file())
            commit = {"file": p.name, "expect": info["revision"], "patch": patch}
            self.assertTrue(w.call("edit_level", commit)["written"])
            with self.assertRaises(StudioError):
                w.call("edit_level", commit)
            report = w.call(
                "audit_routes", {"file": p.name, "baseline": "out/levels/before", "tag": "review"}
            )
            self.assertFalse(report["passed"])
            self.assertEqual(report["changes"], {"longer": 1})
            current = w.call("inspect_level", {"file": p.name, "at": [-15, 69, 8], "world": True})
            self.assertEqual(current["cell"]["result"]["node"], "gate/@stone")
            request({"command": "undo", "args": [str(p)]})
            self.assertEqual(load(p), old)
            request({"command": "redo", "args": [str(p)]})
            self.assertEqual(open_map(p).project_revision, current["project_revision"])
            self.assertFalse(
                w.call("build_level", {"file": p.name, "tag": "after", "baseline": "out/levels/before"})[
                    "routes"
                ]["passed"]
            )

    def test_volume_release_immutable_and_base_dependencies(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            p = slope().save(root / "level.json")
            args = {
                "command": "level build",
                "args": [str(p)],
                "options": {"out": str(root / "a"), "packed": True},
            }
            with self.assertRaises(StudioError):
                request(args)
            self.assertFalse((root / "a").exists())
            args["options"]["fill_air"] = True
            r = request(args)
            self.assertEqual(r["packed"]["cells"], 2880)
            with self.assertRaises(StudioError):
                request(args)
            packed = open_map(root / "a" / "map.nbt", markers=root / "a" / "markers.json")
            base = {"file": "a/map.nbt", "markers": "a/markers.json", "revision": packed.project_revision}
            d = Level("test:baked", base=base).route("cross", "deck/@start", "deck/@finish", engine="tiles")
            d.save(root / "b.json")
            level = open_map(root / "b.json")
            self.assertEqual(level.audit()["routes"][0]["steps"], 6)
            self.assertEqual(level.packed().voxels, packed.voxels)
            d.data["base"]["revision"] = "0" * 64
            d.save(root / "c.json")
            with self.assertRaises(StudioError):
                open_map(root / "c.json")

    def test_preserve_custom_map_schema_and_opaque_plan_fields(self):
        plan = {
            "format": CROWN,
            "points": {"gate": [0, 1, 1]},
            "seeds": [[0, 1, 1]],
            "groups": {"alpha": [{"anything": 33}]},
        }
        fixed = PackedMap(
            (4, 5, 4),
            [AIR, STONE],
            bytes([1, 0, 0, 0, 0]) * 16,
            origin=(-2, 0, -2),
            format=CROWN,
            markers=plan,
        )
        layer = Scene("test:spawns", (2, 2, 2)).marker("gate", "spawn", (0, 1, 0), uid="inside")
        level = Level("test:world", base=fixed).layer("logic", "mechanism", layer)
        with TemporaryDirectory() as folder:
            result = level.compile().build(Path(folder) / "fixed", packed=True, keep_format=True)
            files = result["files"]
            self.assertEqual(load(files["source_plan"]), plan)
            self.assertEqual(result["source_plan"]["uninterpreted_fields"], ["groups", "seeds"])
            legacy = open_map(files["map"], markers=files["source_plan"])
            self.assertEqual(legacy.project_revision, fixed.project_revision)
            studio = open_map(files["map"], markers=files["markers"])
            self.assertEqual(studio.id, "test:world")
            self.assertEqual(studio.format, CROWN)
            self.assertEqual(studio.markers["logic/gate"]["world"], [-2, 1, -2])
        with self.assertRaisesRegex(StudioError, "index zero"):
            PackedMap((4, 5, 4), [STONE, AIR], fixed.voxels, origin=(-2, 0, -2), format=CROWN)

    def test_level_guide_and_level_lab(self):
        from blockstudio.interface import guide_topic
        from examples.level_lab import fixture

        plan = Level(guide_topic("level")["example"])
        self.assertTrue(plan.compile().audit()["passed"])
        self.assertIn("Scene.petal", guide_topic("python"))
        lab = fixture()
        active = lab.compile()
        a = active.audit()
        disabled = lab.edit("crossing", enabled=False).compile()
        changed = disabled.audit(baseline=a)
        by_key = {r["id"]: r for r in changed["routes"]}
        self.assertEqual((by_key["access"]["steps"], by_key["access"]["change"]["delta"]), (54, 38))
        self.assertEqual(by_key["north"]["change"]["state"], "same")
        self.assertFalse(changed["passed"])
        self.assertEqual(a["revision"], lab.edit("crossing", enabled=None).compile().audit()["revision"])
        with TemporaryDirectory() as folder:
            result = active.build(Path(folder) / "lab", baseline=changed, preview=True)
            self.assertTrue(Path(result["files"]["preview"]).is_file())
            self.assertIn('href="preview.html"', Path(result["files"]["viewer"]).read_text(encoding="utf8"))
