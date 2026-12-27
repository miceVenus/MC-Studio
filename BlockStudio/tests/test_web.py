"""Regression fixtures for the opt-in WEB exchange. No local mods, browser or sibling studio is required."""

from __future__ import annotations

import copy
import math
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from blockstudio import (
    Scene,
    StudioError,
    assemble,
    compile_scene,
    export_markers,
    export_template,
    patch_scene,
    polyline,
    project_web,
    request,
    sample_path,
    validate_web,
    web_export,
    web_geometry,
    web_sample,
    web_verify,
)
from blockstudio.common import load, save
from blockstudio.markers import digest
from blockstudio.web_io import sha256
from blockstudio.web_markers import check_markers
from examples.web_handoff import NORTH, ORIGIN, core_scene, seam_scene


class Exchange(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.release = self.folder / "bundle"

    def test_original_formats_and_unknown_kind(self):
        s = Scene("lab:altar", (7, 3, 7))
        s.block((3, 0, 3), "minecraft:stone")
        s.marker("guardian", "spawn", (3, 1, 3), entity="entitystudio:crystal_crab")
        s.marker(
            "offering", "altar", (3, 0, 3), offer="minecraft:amethyst_shard", attributes={"modKey": [1, 2]}
        )
        normal = self.folder / "vanilla"
        s.build(normal, preview=False)
        web_export(s.compile(), self.release)
        for relative in (
            "manifest.json",
            "resources/data/lab/blockstudio/markers/altar.json",
            "resources/data/lab/structure/altar.nbt",
        ):
            self.assertEqual((normal / relative).read_bytes(), (self.release / relative).read_bytes())
        result = project_web(self.release, (-3, -1, -3), space="arena")
        self.assertEqual(result["status"], "planned")
        self.assertNotIn("instanceId", result)
        self.assertEqual(result["markers"]["guardian"]["at"], [0, 0, 0])
        self.assertEqual(result["markers"]["guardian"]["feet"], [0.5, 0, 0.5])
        self.assertEqual(result["markers"]["offering"]["at"], [0, -1, 0])
        self.assertEqual(result["markers"]["offering"]["data"]["attributes"]["modKey"], [1, 2])
        self.assertNotIn("feet", result["markers"]["offering"])

    def test_relocation_and_identity(self):
        scene = core_scene().compile()
        summary = web_export(scene, self.release)
        self.assertEqual(
            (summary["markers"], summary["counts"]["loot"], summary["paths"], summary["warnings"]),
            (32, 12, 3, 0),
        )
        expected = sha256(self.release / "markers.json")
        a = project_web(self.release, ORIGIN, instance_id="A")
        b = project_web(self.release, NORTH, instance_id="B")
        self.assertEqual(a["maxInclusive"], [79, 151, 63])
        self.assertEqual(b["markers"]["boss_center"]["at"], [0, 82, -54])
        self.assertEqual(b["markers"]["boss_center"]["feet"], [0.5, 82, -53.5])
        self.assertEqual(a["markers"]["court/entry_view"]["look"], [0.5, 82.5, -23.5])
        self.assertEqual(a["markers"]["court/entry_view"]["eye"], [0.5, 83.62, -15.5])
        self.assertEqual(
            [a["markers"][k]["uid"] for k in a["markers"]], [b["markers"][k]["uid"] for k in b["markers"]]
        )
        self.assertEqual(
            a["markers"]["court/side_bridge"]["facing"], b["markers"]["court/side_bridge"]["facing"]
        )
        for p, q in zip(a["paths"], b["paths"], strict=True):
            self.assertEqual(p["arcLength"], q["arcLength"])
            for j, k in zip(p["points"], q["points"], strict=True):
                self.assertAlmostEqual(k[2] - j[2], -30)
        self.assertEqual(a["surfaces"][0]["normals"], b["surfaces"][0]["normals"])
        self.assertEqual(a["entrances"][0]["to"], [1, 84, -17])
        self.assertEqual(b["entrances"][0]["to"], [1, 84, -47])
        self.assertEqual(expected, sha256(self.release / "markers.json"))
        self.assertEqual(load(self.release / "markers.json")["markers"]["boss_center"]["world"], [0, 82, -24])
        self.assertEqual(web_sample(self.release, "@arc_reference", 5, origin=NORTH)["point"], [-77, 56, -92])
        for options in (dict(rotation=90), dict(mirror="x"), dict(space="model")):
            with self.assertRaises(StudioError):
                project_web(self.release, NORTH, **options)

    def test_rename_move_and_invalidation(self):
        doc = Scene("demo:anchors", (20, 10, 24), origin=(-64, 20, 30))
        g = doc.group("old", (8, 1, 8), uid="frame", rotate=90, mirror="x")
        g.marker("npc", "spawn", (1, 0, 3), uid="anchor", role="shop", facing="east")
        g.marker("remove", "custom", (0, 0, 0), uid="gone")
        g.marker("kind", "quest", (1, 1, 4), uid="type")
        g.curve([(1, 1, 1), (4, 3, 3)], "minecraft:stone", uid="stalk")
        scene = doc.compile()
        self.assertEqual(scene.markers["old/npc"]["facing"], "north")
        self.assertEqual(scene.markers["old/npc"]["at"], (5, 1, 7))
        web_export(scene, self.release)
        old = sha256(self.release / "bundle.json")
        doc.nodes[0].update(name="renamed", at=(9, 3, 8))
        g.nodes[0]["name"] = "merchant"
        g.nodes[2]["kind"] = "other"
        g.nodes.pop(3)
        g.nodes.pop(1)
        new = doc.compile()
        report = validate_web(new, previous=self.release)
        self.assertEqual(report["renamed"][0]["uid"], "frame/@anchor")
        self.assertEqual(report["renamed"][0]["path"], "renamed/merchant")
        self.assertEqual(
            {row["uid"]: row["reason"] for row in report["invalidated"]},
            {"frame/@gone": "missing", "frame/@type": "kindChanged", "frame/@stalk": "missing"},
        )
        info = web_export(new, self.folder / "new", previous=self.release)
        self.assertEqual(info["invalidated"], 3)
        self.assertEqual(old, sha256(self.release / "bundle.json"))
        self.assertEqual(len(validate_web(new, previous=self.release / "markers.json")["invalidated"]), 2)
        with self.assertRaises(StudioError):
            validate_web(seam_scene().compile(), previous=self.release)

    def test_marker_in_repeated_groups_reference_copy_and_patch(self):
        s = Scene("lab:tile", (6, 4, 6))
        s.block((0, 0, 0), "minecraft:stone")
        s.marker("here", "spawn", (0, 1, 0), role="guide", uid="guide", facing="east")
        s.select((0, 0, 0), (1, 2, 1)).copy("dup", offset=(3, 0, 0), uid="another")
        c = s.compile()
        self.assertEqual(c.markers["dup/here"]["uid"], "another/@guide")
        edited = patch_scene(s.data, [{"target": "@guide", "set": {"name": "label"}}])
        self.assertEqual(compile_scene(edited).markers["dup/label"]["uid"], "another/@guide")
        save(self.folder / "tile.json", edited)
        parent = Scene("lab:camp", (40, 8, 40))
        parent.group("tiles", (11, 2, 10), count=2, uid="set", step=(10, 0, 0)).reference(
            "tile.json", "tile", uid="m", rotate=90
        )
        joined = parent.compile(base_dir=self.folder)
        self.assertEqual(4, len({m["uid"] for m in joined.markers.values()}))
        self.assertEqual(joined.markers["tiles[1]/tile/label"]["facing"], "south")
        web_export(joined, self.release)
        self.assertEqual(web_verify(self.release)["markers"], 4)

    def test_seams_air_omission_stairs_and_block_entity(self):
        s = seam_scene().compile()
        summary = web_export(s, self.release)
        self.assertEqual(summary["chunks"], 8)
        scene = assemble(self.release)
        self.assertEqual(len(scene.markers), 1)
        self.assertEqual(len(scene.markers["crossing"]["world_path"]), 4)
        self.assertNotIn((2, 1, 1), scene.grid)
        self.assertTrue(scene.grid[1, 1, 1].state.air)
        self.assertEqual(dict(scene.grid[2, 2, 1].state.properties)["facing"], "east")
        self.assertEqual(scene.grid[1, 2, 2].nbt["probe"]["value"], 2**55 + 1)
        self.assertEqual(export_template(s), export_template(scene))
        path = load(self.release / "layout.json")["chunks"][0]["path"]
        save(self.release / path, b"wrong")
        with self.assertRaises(StudioError) as ctx:
            web_verify(self.release)
        self.assertEqual(ctx.exception.details["file"], "layout.json")
        self.assertEqual(ctx.exception.at, "chunks[0].sha256")

    def test_marker_only_and_sparse_scene(self):
        s = Scene("test:empty", (256, 256, 256), origin=(-120, -60, -130))
        s.marker("view", "custom", (3, 4, 5), facing="up")
        web_export(s.compile(), self.release)
        self.assertEqual(web_verify(self.release)["chunks"], 0)
        t = Scene("test:bare", (256, 256, 256))
        t.block((0, 0, 0), "minecraft:stone")
        t.block((255, 255, 255), "minecraft:air")
        r = web_export(t.compile(), self.folder / "bare")
        self.assertEqual((r["markers"], r["chunks"]), (0, 2))

    def test_reject_mixed_files_and_preserve_prior_publication(self):
        s = seam_scene()
        web_export(s.compile(), self.release)
        original = sha256(self.release / "bundle.json")
        with self.assertRaises(StudioError):
            web_export(s.compile(), self.release)
        self.assertEqual(sha256(self.release / "bundle.json"), original)
        s.marker("no", "region", (3, 3, 2), to=(3, 3, 2), purpose="foundation", role="bearing")
        with self.assertRaises(StudioError):
            web_export(s.compile(), self.folder / "bad")
        self.assertFalse((self.folder / "bad").exists())
        self.assertTrue(web_verify(self.release)["verified"])
        bundle = self.release / "bundle.json"
        data = load(bundle)
        for k, v in (("format", "web-structure/9"), ("revision", "0" * 64), ("marker_sha256", "0" * 64)):
            save(bundle, {**data, k: v})
            with self.assertRaises(StudioError) as ctx:
                web_verify(self.release)
            self.assertTrue({"file", "at", "expected", "actual", "hint"} <= set(ctx.exception.as_dict()))
        for k, v in (
            ("path", "../other.nbt"),
            ("path", "C:/x.nbt"),
            ("path", "a\\b"),
            ("path", "./t"),
            ("sha256", "bad"),
            ("id", "fake:other"),
            ("revision", "stale"),
        ):
            doc = copy.deepcopy(data)
            doc["dependencies"][0][k] = v
            save(bundle, doc)
            with self.assertRaises(StudioError) as ctx:
                web_verify(self.release)
            self.assertTrue({"file", "at", "expected", "actual", "hint"} <= set(ctx.exception.as_dict()))
        save(bundle, data)
        (self.release / "markers.json").unlink()
        with self.assertRaises(StudioError) as ctx:
            web_verify(self.release)
        self.assertEqual(ctx.exception.code, "missing_dependency")

    def test_malformed_markers_and_block_checks(self):
        s = Scene("test:bad", (12, 10, 10))
        s.block((0, 0, 0), "minecraft:stone")
        s.block((1, 0, 0), "minecraft:chest")
        s.block((1, 1, 0), "minecraft:stone")
        s.marker("loot", "loot", (1, 0, 0), purpose="pick", lootId="one")
        s.marker("other", "loot", (1, 0, 0), purpose="pick", lootId="one")
        s.marker("cam", "camera", (0, 0, 0), eyeOffset=[0.5, 0.5, 0.5], target="@loot", fov=200)
        s.marker("npc", "spawn", (1, 1, 1), entity="missing_id")
        s.marker("route", "path", (2, 2, 2), path=[(2, 2, 2), (2, 2, 2)])
        s.marker("trigger", "trigger", (0, 0, 0))
        s.marker("sock", "socket", (1, 2, 3))
        s.marker("badFx", "vfx", (0, 0, 0), pathUid="@nothing", effect="no", range=-1)
        r = validate_web(s.compile())
        self.assertFalse(r["valid"])
        issues = {a["at"] for a in r["issues"]}
        for field in (
            "loot].at",
            "other].data.lootId",
            "cam].data.eyeOffset",
            "cam].data.fov",
            "npc].data.entity",
            "trigger].to",
            "sock].facing",
            "route].path",
            "badFx].data.pathUid",
        ):
            self.assertIn("markers[" + field, issues)
        with self.assertRaises(StudioError):
            web_export(s.compile(), self.release)
        self.assertFalse(self.release.exists())
        native = export_markers(s.compile())
        native["markers"]["loot"]["world"] = (3, 4, 5)
        native["sha256"] = digest(native["markers"])
        with self.assertRaises(StudioError) as ctx:
            check_markers(native)
        self.assertIn("loot", ctx.exception.at)

    def test_geometry_path_only_binding_and_stale_reference(self):
        s = Scene("test:bindings", (20, 8, 20))
        g = s.group("tile", (9, 2, 9), uid="frame", rotate=90)
        g.marker("fx", "vfx", pathUid="./@rail", effect="demo:flow", range=1)
        g.curve([(1, 1, 2), (3, 2, 1), (4, 2, 5)], "minecraft:stone", kind="bezier", uid="rail")
        g.surface([[(0, 0, 0), (0, 0, 3)], [(2, 0, 0), (2, 1, 3)]], "minecraft:stone", uid="patch")
        scene = s.compile()
        self.assertEqual(scene.markers["tile/fx"]["at"], (7, 3, 10))
        self.assertEqual(validate_web(scene)["references"][0]["pathUid"], "frame/@rail")
        geo = web_geometry(scene, resolution=4)
        self.assertEqual(geo["paths"][0]["points"][0], [7.5, 3.5, 10.5])
        self.assertTrue(all(math.isclose(math.hypot(*n), 1) for n in geo["surfaces"][0]["normals"]))
        self.assertEqual(len(geo["surfaces"][0]["triangles"]), 32)
        g.nodes[0]["data"]["pathUid"] = "frame/@missing"
        with self.assertRaises(StudioError) as e:
            s.compile()
        self.assertEqual(e.exception.code, "missing_reference")

    def test_worldstudio_expands_relative_uids_on_a_copy(self):
        s = Scene("lab:bind", (12, 10, 12))
        g = s.group("panel", (2, 1, 2), uid="unit")
        g.block((0, 0, 0), "minecraft:stone")
        g.marker("walk", "path", (1, 1, 1), uid="route", purpose="trail", path=[(1, 1, 1), (2, 2, 2)])
        g.marker("fx", "vfx", pathUid="./@route", effect="demo:glow", range=1)
        g.marker("view", "camera", (4, 1, 4), target="./@route", fov=70, eyeOffset=[0.5, 1.62, 0.5])
        g.marker("legacy", "custom", (2, 0, 0), target="./@route", text="private")
        scene = s.compile()
        before = copy.deepcopy(export_markers(scene))
        raw = self.folder / "raw"
        self.assertEqual(web_export(scene, raw)["warnings"], 2)
        with self.assertRaises(StudioError):
            web_verify(raw, worldstudio=True)
        self.assertTrue(web_verify(raw)["verified"])
        compatible = validate_web(scene, worldstudio=True)
        self.assertTrue(compatible["valid"])
        self.assertFalse(compatible["warnings"])
        web_export(scene, self.release, worldstudio=True)
        self.assertEqual(export_markers(scene), before)
        self.assertEqual((raw / "structure.nbt").read_bytes(), (self.release / "structure.nbt").read_bytes())
        markers = load(self.release / "markers.json")["markers"]
        self.assertEqual(markers["panel/fx"]["data"]["pathUid"], "unit/@route")
        self.assertEqual(markers["panel/view"]["data"]["target"], "unit/@route")
        self.assertEqual(markers["panel/legacy"]["data"], {"target": "./@route", "text": "private"})
        self.assertTrue(request({"argv": ["web", "verify", str(self.release), "--worldstudio"]})["verified"])
        plan = project_web(self.release, (11, 20, 30))
        self.assertEqual(plan["markers"]["panel/view"]["look"], [14.5, 22.5, 33.5])

    def test_worldstudio_reports_recipient_limits_before_publish(self):
        doc = Scene("lab:site", (128, 100, 128))
        doc.marker("camera", "camera", (1, 1, 1), to=(5, 1, 5), fov=65, eyeOffset=[0.5, 1.62, 0.5])
        doc.marker("door", "region", (0, 0, 0), to=(127, 16, 127), purpose="entrance", maxStep=65)
        doc.marker("note", "custom", (2, 1, 2), pathUid="local string")
        scene = doc.compile()
        self.assertTrue(validate_web(scene)["valid"])
        result = request(
            {"command": "web validate", "args": ["-"], "stdin": doc.data, "options": {"worldstudio": True}}
        )
        self.assertFalse(result["valid"])
        self.assertEqual(
            {row["at"] for row in result["issues"]},
            {
                "markers[camera].data.target",
                "markers[door].to",
                "markers[door].data.maxStep",
                "markers[note].data.pathUid",
            },
        )
        with self.assertRaises(StudioError):
            request(
                {"argv": ["web", "export", "-", "--worldstudio", "-o", str(self.release)], "stdin": doc.data}
            )
        self.assertFalse(self.release.exists())
        self.assertTrue(web_export(scene, self.release)["verified"])

    def test_arclength_clamping_closure_and_corruption(self):
        coords = [[0, 0, 0], [0, 0, 0], [3, 0, 0], [3, 0, 4]]
        p = polyline("@line", coords)
        self.assertEqual(p["arcLength"], [0, 3, 7])
        self.assertEqual(sample_path(p, 5), [3, 0, 2])
        self.assertEqual(sample_path(p, -3), coords[0])
        self.assertEqual(sample_path(p, 30), coords[-1])
        loop = polyline("@arc", coords, closed=True)
        self.assertEqual(loop["arcLength"], [0, 3, 7, 12])
        self.assertEqual(sample_path(loop, 17), sample_path(loop, 5))
        self.assertEqual(sample_path(loop, -5), coords[-1])
        with self.assertRaises(StudioError):
            polyline("@empty", coords[:2])
        for arc in ([0, 3, 8], [0, 3], [-1, 3, 7], [0, 3, math.nan]):
            with self.assertRaises(StudioError):
                sample_path({**p, "arcLength": arc}, 2)

    def test_json_batch_cli_and_bounds(self):
        s = core_scene()
        root = str(self.release)
        invalid = copy.deepcopy(s.data)
        invalid["nodes"][0]["at"] = [80, 28, 144]
        r = request(
            [
                {"command": "web export", "args": ["-"], "stdin": s.data, "options": {"out": root}},
                {
                    "command": "web project",
                    "args": [root],
                    "options": {"origin": NORTH, "uid": "@boss_center"},
                },
                {"command": "web validate", "args": ["-"], "stdin": invalid},
                {"command": "web sample", "args": [root, "@arc_reference", 5]},
                {"argv": ["web", "verify", root]},
            ]
        )["results"]
        self.assertEqual([item["ok"] for item in r], [True, True, False, True, True])
        self.assertEqual(r[1]["markers"]["boss_center"]["at"], [0, 82, -54])
        self.assertEqual(tuple(r[2]["error"]["world"]), (0, 84, 80))
        self.assertEqual(r[3]["point"], [3, 0, 2])
        output = self.folder / "plan.json"
        request({"argv": ["web", "project", root, "--origin", *NORTH, "--out", str(output)]})
        self.assertEqual(load(output)["dependencies"][0]["path"], "bundle/bundle.json")
        outside = self.folder / "separate" / "plan.json"
        with self.assertRaises(StudioError) as denied:
            request({"argv": ["web", "project", root, "--origin", *NORTH, "--out", str(outside)]})
        self.assertEqual(denied.exception.code, "web_path")
        self.assertFalse(outside.exists())

    def test_mcp_release_query_and_guards(self):
        from blockstudio.mcp import Workspace
        from examples.web_handoff import DIMENSION, reference_grid

        workspace = Workspace(self.folder)
        scene = core_scene()
        rid = {"id": scene.data["id"]}
        workspace.call("write_scene", {"scene": scene.data})
        report = workspace.call("validate_web", {**rid, "limit": 2, "worldstudio": True})
        self.assertTrue(report["valid"])
        self.assertEqual(len(report["references"]), 2)
        exported = workspace.call("export_web", {**rid, "tag": "v1", "worldstudio": True})
        source = {"bundle": exported["bundle"]}
        self.assertTrue(workspace.call("verify_web", {**source, "worldstudio": True})["verified"])
        marker = workspace.call("project_marker", {**source, "uid": "@boss_center", "origin": list(NORTH)})
        self.assertEqual(marker["marker"]["feet"], [0.5, 82, -53.5])
        sample = workspace.call("sample_web_path", {**source, "uid": "@arc_reference", "distance": 5.5})
        self.assertEqual(sample["point"], [3, 0, 2.5])
        save(self.folder / "terrain.json", reference_grid(wall=True))
        grid = workspace.call("inspect_grid", {"grid": "terrain.json", "at": [0, 82, -17]})
        self.assertEqual(grid["probe"]["block"], "minecraft:stone")
        result = workspace.call(
            "screen_site", {**source, "grid": "terrain.json", "origin": list(ORIGIN), "dimension": DIMENSION}
        )
        self.assertEqual(result["counts"], {"blocked_entrance": 1})
        for tool, opts in [
            ("export_web", {**rid, "tag": "v1"}),
            ("export_web", {**rid, "tag": "../bad"}),
            ("validate_web", {**rid, "previous": "../project.json"}),
            ("verify_web", {"bundle": "../bundle.json"}),
            ("inspect_grid", {"grid": "../grid.json", "at": [0, 0, 0]}),
            ("sample_web_path", {**source, "uid": "@arc_reference", "distance": True}),
        ]:
            with self.assertRaises(StudioError):
                workspace.call(tool, opts)

    def test_cache_state_never_changes_delivery_bytes(self):
        from blockstudio import CompileCache

        doc = core_scene().data
        cache = CompileCache()
        trees = []
        for key in ("cold", "warm", "uncached"):
            scene = compile_scene(doc, cache=None if key == "uncached" else cache)
            output = self.folder / key
            web_export(scene, output)
            if key == "warm":
                self.assertGreater(scene.incremental["reused"], 0)
            trees.append({p.relative_to(output): sha256(p) for p in output.rglob("*") if p.is_file()})
        self.assertEqual(trees[0], trees[1])
        self.assertEqual(trees[0], trees[2])
        projected = project_web(self.folder / "warm", (28_000_000, 80, -28_000_000))
        arc = next(p for p in projected["paths"] if p["uid"] == "court/@vine")
        self.assertEqual(sample_path(arc, 0), arc["points"][0])
