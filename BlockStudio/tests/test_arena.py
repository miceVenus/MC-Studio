"""Offline arena contracts. No game, external package, sibling Studio or user data required."""

import copy
import importlib.util
import math
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from blockstudio import (
    Arena,
    StudioError,
    check_arena_timing,
    compare_arena,
    compile_scene,
    export_arena,
    import_template,
    project_web,
    request,
    sample_arena,
    verify_arena,
)
from blockstudio.common import load, save
from blockstudio.interface import guide_topic
from blockstudio.markers import digest
from blockstudio.mcp import Workspace
from blockstudio.web_io import sha256

CASE = {"id": "test:cover", "origin": [-5, 63, -2], "ticks": [0, 13, 84, 85, 96], "ray_ticks": [84, 85, 96]}


def readback():
    # Analytic reference. The sloped ray from (0.5,67.52,3.64) drops 2.5 over a 16.86 run.
    rows = []
    for t in CASE["ticks"]:
        wall = t >= 85
        row = {
            "tick": t,
            "gameTime": 900 + t,
            "slot": [
                {"cell": [x, y, 10], "state": "minecraft:stone" if wall else "minecraft:air"}
                for y in range(64, 68)
                for x in (-1, 0, 1)
            ],
        }
        if t in CASE["ray_ticks"]:
            row["first"] = [0, 66, 10] if wall else [0, 63, 27]
            row["endpoint"] = (
                [0.5, 67.52 - 6.36 * 2.5 / 16.86, 10] if wall else [0.5, 64, 3.64 + 3.52 * 16.86 / 2.5]
            )
            row["center_clear"] = not wall
        rows.append(row)
    return {
        "format": "blockstudio.arena-readback/1",
        "source": "synthetic",
        "revision": Arena(CASE).revision,
        "id": CASE["id"],
        "dimension": "minecraft:overworld",
        "instance": "lab",
        "actor": "a",
        "cast": "cast-1",
        "startGameTime": 900,
        "variant": "dynamic",
        "frames": rows,
    }


class GeometryTests(unittest.TestCase):
    def test_two_rays_and_exact_first_collision(self):
        result = sample_arena(CASE, ticks=[85, 0, 84, 85, 13])
        self.assertEqual([f["tick"] for f in result["frames"]], [85, 0, 84, 85, 13])
        wall, pre, open_, again, lock = result["frames"]
        self.assertEqual(again, wall)
        self.assertIsNone(pre["ray"])
        self.assertEqual(lock["ray"], open_["ray"])
        a = result["anchors"]
        self.assertEqual(a["boss"]["feet"], [0.5, 64, 0.5])
        self.assertEqual(a["player"]["center"], [0.5, 64.9, 20.5])
        self.assertEqual(a["axis"]["aim"], [0.5, 65.02, 20.5])
        self.assertEqual(a["axis"]["origin"], [0.5, 67.52, 3.64])
        self.assertEqual(a["slot"]["bounds"], [-1, 64, 10, 2, 68, 11])
        self.assertEqual(wall["ray"]["first"]["cell"], [0, 66, 10])
        self.assertEqual(wall["ray"]["first"]["node"], "@cover_007")
        self.assertAlmostEqual(wall["ray"]["endpoint"][1], 67.52 - 6.36 * 2.5 / 16.86, places=8)
        self.assertNotEqual(wall["ray"]["endpoint"], wall["center_sight"]["endpoint"])
        self.assertFalse(wall["center_clear"])
        self.assertTrue(open_["center_clear"])
        self.assertTrue(open_["ray"]["reaches_player_plane"])
        self.assertEqual(open_["ray"]["first"]["cell"], [0, 63, 27])

    def test_four_rotations_at_negative_world_origin(self):
        for angle, forward, lateral in (
            (0, (0, 1), (1, 0)),
            (90, (-1, 0), (0, 1)),
            (180, (0, -1), (-1, 0)),
            (270, (1, 0), (0, -1)),
        ):
            spec = {**CASE, "origin": [-300, -16, 24], "rotation": angle}
            arena = Arena(spec)
            a = arena.anchors
            for i, j in enumerate((0, 2)):
                self.assertEqual(a["player"]["feet"][j] - a["boss"]["feet"][j], forward[i] * 20)
                self.assertEqual(a["side"]["feet"][j] - a["player"]["feet"][j], lateral[i] * 4)
                self.assertAlmostEqual(a["axis"]["origin"][j] - a["boss"]["feet"][j], forward[i] * 3.14)
            self.assertEqual(a["slot"]["min"][1], -15)
            for key, expected in (("empty", False), ("wall", True), ("slit", False)):
                r = arena.frame(key, 96)
                self.assertEqual(r["ray"]["wall_hit"], expected)
                self.assertNotEqual(r["center_clear"], expected)
                if expected:
                    self.assertEqual(r["ray"]["first"]["node"], "@cover_007")
                    self.assertEqual(r["ray"]["first"]["cell"], arena.world(arena.slot[7][0]))
                    self.assertAlmostEqual(
                        r["ray"]["distance"], math.hypot(6.36, 6.36 * 2.5 / 16.86), places=8
                    )

    def test_no_floor_and_custom_frame(self):
        spec = {
            "id": "other:sentinel",
            "floor": "preserve",
            "rotation": 270,
            "distance": 15,
            "width": 7,
            "height": 5,
            "gap": 3,
            "sidestep": -3,
            "wall_distance": 9,
            "wall_tick": 30,
            "remove_tick": 43,
            "ray_forward": 1.0,
            "ray_height": 2.0,
            "aim_height": 1.0,
            "range": 41,
        }
        arena = Arena(spec)
        self.assertEqual(sum(not c.state.air for c in arena.scenes["slit"].grid.values()), 20)
        self.assertEqual(
            [arena.state("dynamic", k) for k in [29, 30, 42, 43]], ["empty", "wall", "wall", "empty"]
        )
        ray = arena.predictions["slit"]["ray"]
        self.assertIsNone(ray["first"])
        self.assertEqual(ray["distance"], 41)
        self.assertTrue(arena.predictions["wall"]["ray"]["wall_hit"])
        self.assertEqual(len(arena.scenes["empty"].grid), 35)

    def test_invalid_fields_are_located(self):
        for key, value in (
            ("gap", 3),
            ("width", 2),
            ("height", True),
            ("rotation", 45),
            ("wall_tick", 10),
            ("wall_distance", 2),
            ("remove_tick", 85),
            ("ray_ticks", [1]),
            ("origin", [1, 2]),
        ):
            with self.subTest(key=key), self.assertRaises(StudioError) as caught:
                sample_arena({**CASE, key: value})
            self.assertEqual(caught.exception.at, key)
            self.assertIn("hint", caught.exception.details)
        with self.assertRaises(StudioError):
            sample_arena(CASE, variant="missing")

    def test_api_and_request(self):
        self.assertEqual(guide_topic("arena")["schema"]["properties"]["width"]["default"], 3)
        self.assertIn("sample_arena", guide_topic("python"))
        answer = request(
            {
                "command": "arena sample",
                "args": ["-"],
                "stdin": CASE,
                "options": {"variant": "slit", "ticks": [96, 85]},
            }
        )
        self.assertTrue(answer["ok"])
        self.assertFalse(answer["frames"][0]["ray"]["wall_hit"])
        self.assertEqual(answer["evidence"], "prediction")


class EvidenceTests(unittest.TestCase):
    def test_match_early_missing_and_partial(self):
        data = readback()
        data["frames"].reverse()
        valid = compare_arena(CASE, data)
        self.assertEqual(valid["confirmed_insert_tick"], 85)
        self.assertEqual(valid["outcome"], "passed")
        self.assertEqual(valid["live_status"], "not_tested")
        self.assertEqual(valid["ray_samples"], 3)
        early = copy.deepcopy(data)
        early["frames"][2].update(early["frames"][1], tick=84, gameTime=984)
        bad = compare_arena(CASE, early)
        self.assertEqual(bad["first_failure"]["tick"], 84)
        self.assertEqual(bad["first_observed_full_tick"], 84)
        self.assertIsNone(bad["confirmed_insert_tick"])
        self.assertEqual(bad["outcome"], "failed")
        data["frames"][1]["slot"].pop()
        lost = compare_arena(CASE, data)
        self.assertEqual(lost["outcome"], "unverified")
        self.assertIsNone(lost["confirmed_insert_tick"])
        data["frames"].pop(1)
        self.assertEqual(compare_arena(CASE, data)["issues"][0]["tick"], 85)

    def test_wrong_cast_binding_and_time(self):
        for key in ("id", "dimension", "revision"):
            with self.assertRaises(StudioError):
                compare_arena(CASE, {**readback(), key: "wrong:id"})
        d = readback()
        d["frames"][3]["gameTime"] += 1
        result = compare_arena(CASE, d)
        self.assertEqual(result["first_failure"]["field"], "gameTime")
        self.assertIsNone(result["confirmed_insert_tick"])
        d["frames"].append(d["frames"][0])
        with self.assertRaises(StudioError):
            compare_arena(CASE, d)

    def test_wrong_first_cell_endpoint_or_line_of_sight(self):
        d = readback()
        row = d["frames"][3]
        row["endpoint"][1] += 0.001
        self.assertTrue(compare_arena(CASE, d, tolerance=0.002)["passed"])
        self.assertEqual(compare_arena(CASE, d)["first_failure"]["field"], "endpoint")
        row["first"] = [0, 65, 10]
        row["center_clear"] = True
        result = compare_arena(CASE, d)
        self.assertEqual([r["field"] for r in result["issues"]], ["first", "endpoint", "center_clear"])
        self.assertEqual(result["first_failure"]["node"], "@cover_007")

    def test_unknown_first_cell_and_slot_contamination(self):
        d = readback()
        d["frames"][3].pop("first")
        self.assertEqual(compare_arena(CASE, d)["outcome"], "unverified")
        d["frames"][0]["slot"][0]["cell"] = [0, 64, 0]
        with self.assertRaises(StudioError):
            compare_arena(CASE, d)

    def test_site_report_cannot_establish_dynamic_cover(self):
        a = Arena(CASE)
        r = {
            "format": "world-arena-review/1",
            "case": "dynamic",
            "status": "pass",
            "scope": "vanilla-offline",
            "cover": {"base": "empty", "revision": a.revision},
            "placementRevision": "sample",
            "observed": {
                "scope": "vanilla-offline",
                "placementRevision": "sample",
                "rays": {"beam": {"status": "blocked", "end": [0.5, 64, 27.37888], "at": [0, 63, 27]}},
            },
        }
        preview = compare_arena(CASE, r)
        self.assertTrue(preview["initial_matches"])
        self.assertTrue(preview["initial_verified"])
        self.assertFalse(preview["passed"])
        self.assertFalse(compare_arena(CASE, {**r, "status": "incomplete"})["initial_verified"])
        self.assertFalse(compare_arena(CASE, {**r, "status": "failed"})["initial_verified"])
        self.assertEqual(preview["outcome"], "unverified")
        self.assertEqual(compare_arena(CASE, {**r, "case": "flat"})["outcome"], "passed")
        r["observed"]["rays"]["beam"]["at"] = [0, 66, 10]
        self.assertEqual(compare_arena(CASE, r)["outcome"], "failed")
        r.pop("observed")
        self.assertEqual(compare_arena(CASE, {**r, "case": "flat"})["outcome"], "unverified")


class TimingTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.data = readback()
        before, wall = self.data["frames"][2:4]
        self.data["frames"] = [before, wall, dict(copy.deepcopy(wall), tick=86, gameTime=986)]
        self.before, self.wall, self.after = self.data["frames"]

    def test_window_does_not_certify_cast(self):
        self.data["frames"].reverse()
        result = check_arena_timing(CASE, self.data)
        self.assertTrue(result["passed"])
        self.assertEqual(result["scope"], "wall_timing")
        self.assertEqual(result["confirmed_insert_tick"], 85)
        self.assertEqual(result["confirmed_insert_game_time"], 985)
        self.assertEqual(result["insert_delta_ticks"], 0)
        self.assertEqual(result["first_observed_slot_hit_tick"], 85)
        self.assertEqual([row["stone"] for row in result["window"]], [0, 12, 12])
        self.assertEqual(result["live_status"], "not_tested")
        self.assertEqual(compare_arena(CASE, self.data)["outcome"], "unverified")

    def test_delayed_wall_and_lagging_ray_are_different(self):
        self.wall.update(first=self.before["first"], endpoint=self.before["endpoint"], center_clear=True)
        lag = check_arena_timing(CASE, self.data)
        self.assertEqual(lag["first_failure"]["field"], "first")
        self.assertEqual(lag["confirmed_insert_tick"], 85)
        self.assertEqual(lag["first_observed_slot_hit_tick"], 86)
        self.wall["slot"] = self.before["slot"]
        late = check_arena_timing(CASE, self.data)
        self.assertEqual(late["outcome"], "failed")
        self.assertEqual(late["confirmed_insert_tick"], 86)
        self.assertEqual(late["insert_delta_ticks"], 1)
        self.assertEqual(late["first_failure"]["node"], "@cover_000")

    def test_offline_records_cannot_confirm_server_timing(self):
        gated = check_arena_timing(CASE, self.data, require_server=True)
        self.assertEqual(gated["first_observed_full_tick"], 85)
        self.assertIsNone(gated["confirmed_insert_tick"])
        self.assertEqual(gated["outcome"], "unverified")
        self.assertEqual(gated["issues"][0]["field"], "source")
        declared = check_arena_timing(CASE, {**self.data, "source": "server"}, require_server=True)
        self.assertEqual(declared["confirmed_insert_tick"], 85)
        self.assertEqual(declared["live_status"], "passed")

    def test_prebuilt_partial_unknown_and_clock_drift(self):
        for kind, outcome in (
            ("prebuilt", "failed"),
            ("partial", "failed"),
            ("lost", "unverified"),
            ("clock", "failed"),
        ):
            data = copy.deepcopy(self.data)
            before, wall, _ = data["frames"]
            if kind == "prebuilt":
                before["slot"] = wall["slot"]
            elif kind == "partial":
                wall["slot"][0]["state"] = "minecraft:air"
            elif kind == "lost":
                before["slot"].pop()
            else:
                wall["gameTime"] -= 1
            with self.subTest(kind=kind):
                r = check_arena_timing(CASE, data)
                self.assertEqual(r["outcome"], outcome)
                self.assertIsNone(r["confirmed_insert_tick"])
                self.assertIsNone(r["confirmed_insert_game_time"])

    def test_requires_following_ray_even_outside_cast_ray_list(self):
        del self.after["endpoint"]
        result = check_arena_timing(CASE, self.data)
        self.assertEqual(result["confirmed_insert_tick"], 85)
        self.assertEqual(result["outcome"], "unverified")
        self.assertEqual(result["issues"][0]["tick"], 86)
        self.data["frames"].pop()
        self.assertEqual(check_arena_timing(CASE, self.data)["window"][-1]["slot"], "unknown")
        with self.assertRaises(StudioError):
            check_arena_timing(CASE, {**self.data, "variant": "wall"})

    def test_custom_wall_tick_request_and_mcp(self):
        spec = {"id": "lab:later", "origin": CASE["origin"], "wall_tick": 29}
        self.data.update(id=spec["id"], revision=Arena(spec).revision)
        for row in self.data["frames"]:
            row["tick"] -= 56
            row["gameTime"] -= 56
        obs = save(self.root / "obs.json", self.data)
        result = request(
            {
                "command": "arena timing",
                "args": ["-"],
                "stdin": spec,
                "options": {"readback": str(obs), "enforce": True},
            }
        )
        self.assertTrue(result["ok"])
        self.assertEqual(result["confirmed_insert_game_time"], 929)
        workspace = Workspace(self.root)
        data = workspace.call("check_arena_timing", {"case": spec, "readback": "obs.json"})
        self.assertEqual(data["required_ticks"], [28, 29, 30])
        for args in ({"snapshots": ["../other.json"]}, {"readback": "obs.json", "snapshots": []}, {}):
            with self.assertRaises(StudioError):
                workspace.call("check_arena_timing", {"case": spec, **args})

    def _scene(self, variant):
        from WorldStudio.arena import compile_arena

        return compile_arena(
            {
                "format": "world-arena/1",
                "id": "test:time",
                "seed": "0",
                "dimension": "minecraft:overworld",
                "origin": [0, 64, 0],
                "rotation": 0,
                "floor": [-6, -5, 6, 70],
                "height": 10,
                "weather": "clear",
                "dayTime": 6000,
                "anchors": {
                    "boss": [0.5, 0, 0.5],
                    "player": [0.5, 0, 20.5],
                    "sidestep": [4.5, 0, 20.5],
                    "focus": [0.5, 3.52, 0.5],
                    "beamOrigin": [0.5, 3.52, 3.64],
                    "aim": [0.5, 1.02, 20.5],
                },
                "eyeHeight": 1.62,
                "range": 65,
                "cameras": {"distances": [5, 15, 30, 60], "height": 1.62, "fov": 65},
                "variants": {},
            },
            variant,
            cover=Arena(CASE).spec,
        )

    @unittest.skipUnless(importlib.util.find_spec("WorldStudio"), "optional WorldStudio snapshot reader")
    def test_world_tiles_bind_placement_and_cast(self):
        from WorldStudio.arena import blocks
        from WorldStudio.arena_lab import fixture

        scene = self._scene("dynamic")
        plan = save(self.root / "place.json", scene)
        snapshots = []
        for frame in self.data["frames"]:
            t = frame["tick"]
            volume = blocks(scene)
            volume.update({tuple(p["cell"]): p["state"] for p in frame["slot"]})
            path = fixture(self.root / str(t), scene, volume)
            doc = load(path)
            doc["arena"].update(
                gameTime=900 + t,
                skillTick=t,
                instance={k: self.data[k] for k in ("dimension", "actor", "cast", "startGameTime")},
            )
            for tile in doc["tiles"]:
                tile["gameTime"] = 900 + t
            save(path, doc)
            snapshots.append(path)

        def run():
            return check_arena_timing(CASE, placement=plan, snapshots=snapshots)

        self.assertTrue(run()["passed"])
        self.assertEqual(run()["live_status"], "not_tested")
        original = load(snapshots[1])
        doc = copy.deepcopy(original)
        doc["arena"]["instance"]["cast"] = "other"
        save(snapshots[1], doc)
        with self.assertRaises(StudioError):
            run()
        doc = copy.deepcopy(original)
        next(r for r in doc["tiles"] if (r["cx"], r["cz"]) == (0, 0)).pop("sha256")
        save(snapshots[1], doc)
        lost = run()
        self.assertEqual(lost["outcome"], "unverified")
        self.assertIsNone(lost["confirmed_insert_tick"])
        doc = copy.deepcopy(original)
        doc["arena"]["rays"]["beam"] = {"status": "unknown"}
        save(snapshots[1], doc)
        self.assertEqual(run()["outcome"], "unverified")
        doc["arena"]["placementRevision"] = "other"
        save(snapshots[1], doc)
        with self.assertRaises(StudioError):
            run()

    @unittest.skipUnless(importlib.util.find_spec("WorldStudio"), "optional WorldStudio snapshot reader")
    def test_bound_static_wall_snapshots_need_dynamic_identity_and_independent_cells(self):
        from WorldStudio.arena import blocks
        from WorldStudio.arena_lab import fixture

        scene = self._scene("dynamic")
        wall = self._scene("wall")
        plan = save(self.root / "place.json", scene)
        who = {k: self.data[k] for k in ("dimension", "actor", "cast", "startGameTime")}
        links = []
        for frame in self.data["frames"]:
            tick = frame["tick"]
            folder = self.root / str(tick)
            compare = scene if tick == 84 else wall
            save(folder / "observed/placement.json", compare)
            index = fixture(folder / "capture/readback", compare, blocks(compare))
            doc = load(index)
            doc["arena"].update(gameTime=900 + tick, skillTick=tick, instance=who)
            for tile in doc["tiles"]:
                tile["gameTime"] = 900 + tick
            save(index, doc)
            probe = {**doc["arena"], "dimension": scene["dimension"], "seed": scene["seed"]}
            link = {
                "instance": who,
                "layout": {"session": "lab", "instanceId": "t4", "layoutSha256": "layout", "revision": "v1"},
                "original": scene["revision"],
                "comparison": compare["case"],
                "comparisonRevision": compare["revision"],
                "sample": {**frame, "probe": probe},
            }
            links.append(save(folder / "binding.json", link))

        def run():
            return check_arena_timing(CASE, placement=plan, snapshots=links)

        good = run()
        self.assertTrue(good["passed"])
        self.assertEqual(good["binding"]["instance"], "t4")
        self.assertEqual(good["comparison_revisions"]["85"], wall["revision"])
        self.assertEqual(good["placement_revision"], scene["revision"])
        saved = load(links[1])
        for key in ("original", "slot", "layout", "time", "ray"):
            changed = copy.deepcopy(saved)
            if key == "original":
                changed["original"] = wall["revision"]
            if key == "slot":
                changed["sample"]["slot"][3]["state"] = "minecraft:air"
            if key == "layout":
                changed["layout"]["session"] = "other"
            if key == "time":
                changed["sample"]["gameTime"] -= 1
            if key == "ray":
                changed["sample"]["probe"]["rays"]["beam"]["end"][0] += 1
            save(links[1], changed)
            with self.subTest(key=key), self.assertRaises(StudioError):
                run()


class ExchangeTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.folder = self.root / "pack"

    def test_bundles_patch_roundtrip_changed_evidence_and_output_conflict(self):
        spec = {**CASE, "rotation": 90, "remove_tick": 111}
        report = export_arena(spec, self.folder)
        self.assertTrue(report["verified"] and report["passed"] and report["patch_roundtrip"])
        self.assertEqual(report["structures"]["slit"]["air"], 4)
        for name, solid in (("insert", True), ("clear", False)):
            patch = compile_scene(
                import_template((self.folder / f"patches/{name}.nbt").read_bytes(), "test:patch")
            )
            self.assertEqual(patch.size, (1, 4, 3))
            self.assertEqual(len(patch.grid), 12)
            self.assertTrue(all(c.state.air != solid for c in patch.grid.values()))
        geom = load(self.folder / "geometry.json")
        schedule = load(self.folder / "dynamic.json")
        self.assertEqual(schedule["base"], "empty")
        self.assertEqual([r["tick"] for r in schedule["operations"]], [85, 111])
        self.assertEqual(schedule["operations"][0]["origin"], geom["anchors"]["slot"]["min"])
        markers = project_web(self.folder / "structures/wall", origin=CASE["origin"])["markers"]
        self.assertEqual(list(markers["side"]["feet"]), geom["anchors"]["side"]["feet"])
        self.assertEqual(list(markers["slot"]["at"]), geom["anchors"]["slot"]["min"])
        self.assertTrue((self.folder / "views/slit.html").is_file())
        with self.assertRaises(StudioError):
            export_arena(spec, self.folder)
        target = self.folder / "dynamic.json"
        save(target, {**schedule, "base": "wall"})
        with self.assertRaises(StudioError):
            verify_arena(self.folder)
        index = load(self.folder / "arena.json")
        index["files"]["dynamic.json"] = sha256(target)
        save(self.folder / "arena.json", index)
        with self.assertRaises(StudioError):
            verify_arena(self.folder)

    def test_case_geometry_can_fail_with_intact_files(self):
        result = request(
            {
                "command": "arena export",
                "args": ["-"],
                "stdin": dict(CASE, height=1),
                "options": {"out": str(self.folder), "enforce": True},
            }
        )
        self.assertTrue(result["verified"])
        self.assertFalse(result["ok"] or result["passed"])
        self.assertEqual(result["issues"][0]["variant"], "wall")

    def test_world_arena_single_translation_and_wrong_revision(self):
        moved = Arena({**CASE, "origin": [-900, 70, 88]})
        cover = {
            "base": "empty",
            "templateRotation": 0,
            "placedRevision": moved.revision,
            "placedOrigin": moved.origin,
            "placedCase": moved.spec,
            "anchors": moved.anchors,
            "schedule": {
                "origin": moved.world(moved.low),
                "clock": "cast_tick",
                "operations": [{"tick": 85, "patch": "insert"}],
            },
        }
        plan = {
            "format": "world-arena-placement/1",
            "case": "dynamic",
            "id": "test:place",
            "seed": "0",
            "dimension": "minecraft:overworld",
            "transform": {"rotation": 0},
            "cover": cover,
            "anchors": {
                "boss": moved.anchors["boss"]["feet"],
                "player": moved.anchors["player"]["feet"],
                "sidestep": moved.anchors["side"]["feet"],
                "beamOrigin": moved.anchors["axis"]["origin"],
                "aim": moved.anchors["axis"]["aim"],
            },
            "anchorRevision": "lab",
        }
        path = save(self.root / "placement.json", {**plan, "revision": digest(plan)})
        data = sample_arena(CASE, ticks=[85], placement=path)
        self.assertEqual(data["placement"]["status"], "planned")
        self.assertEqual(data["anchors"], moved.anchors)
        self.assertEqual(data["frames"][0]["ray"]["first"]["cell"], [-895, 73, 100])
        with self.assertRaises(StudioError):
            sample_arena(dict(CASE, distance=21), placement=path)
        with self.assertRaises(StudioError):
            sample_arena(CASE, variant="wall", placement=path)
        plan["anchors"]["boss"] = [-895, 71, 90]
        save(path, {**plan, "revision": digest(plan)})
        with self.assertRaises(StudioError) as caught:
            sample_arena(CASE, placement=path)
        self.assertEqual(caught.exception.code, "arena_anchor")

    def test_mcp_paths_and_comparison(self):
        ws = Workspace(self.root)
        save(self.root / "input.json", CASE)
        save(self.root / "obs.json", readback())
        result = ws.call("sample_arena", {"file": "input.json", "ticks": [84, 85]})
        self.assertEqual(result["frames"][1]["structure"], "wall")
        self.assertTrue(ws.call("compare_arena", {"case": CASE, "readback": "obs.json"})["passed"])
        exported = ws.call("export_arena", {"case": CASE, "tag": "v1"})
        self.assertTrue(exported["passed"])
        self.assertTrue(ws.call("verify_arena", {"folder": "out/arena/v1"})["passed"])
        for tool, args in (
            ("export_arena", {"case": CASE, "tag": "../a"}),
            ("sample_arena", {"file": "../a"}),
            ("compare_arena", {"case": CASE, "readback": "../x.json"}),
            ("verify_arena", {"folder": "../a"}),
        ):
            with self.assertRaises(StudioError):
                ws.call(tool, args)
