"""In-memory WorldStudio contract samples. These are synthetic tests, never field receipts."""

import copy
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from blockstudio import Scene, StudioError, read_placement, request, web_export
from blockstudio.common import load, save
from blockstudio.markers import digest
from blockstudio.mcp import Workspace
from blockstudio.web_io import dependency, sha256
from examples.web_handoff import reference_grid


class Placements(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.file = self.root / "placement.json"
        s = Scene("test:unit", (9, 7, 9), origin=(-3, 64, 2))
        s.block((3, 0, 3), "minecraft:stone")
        s.marker("here", "spawn", (3, 1, 3), uid="goal", role="test", facing="west")
        s.marker(
            "line", "path", (0, 0, 0), uid="route", purpose="test", path=[(0, 0, 0), (3, 0, 0), (3, 0, 4)]
        )
        summary = web_export(s.compile(), self.root / "core", worldstudio=True)
        site = {
            "format": "world-site/1",
            "id": "test:plan",
            "dimension": "test:dimension",
            "seed": "771",
            "bounds": {"x": [-144, 143], "z": [-144, 143]},
            "instances": [],
        }
        self.doc = {
            "format": "web-placement/1",
            "id": "test:plan/placement",
            "space": "world",
            "units": "block",
            "dimension": site["dimension"],
            "seed": "771",
            "dependencies": [],
            "instances": [],
        }
        for uid, o in [("first", [-5, 81, -26]), ("second", [-5, 81, -35])]:
            item = {
                "instanceId": uid,
                "structureId": summary["id"],
                "structureRevision": summary["revision"],
                "origin": o,
                "rotation": 0,
                "mirror": "none",
            }
            site["instances"].append(item)
            self.doc["instances"].append(
                {
                    **item,
                    "status": "planned",
                    "dimension": site["dimension"],
                    "markerSha256": summary["marker_sha256"],
                    "size": summary["size"],
                    "maxInclusive": [a + b - 1 for a, b in zip(item["origin"], summary["size"])],
                }
            )
        self.pin("project", "project.json", "test:plan", site)
        for role, fn in (
            ("structure", "bundle"),
            ("layout", "layout"),
            ("markers", "markers"),
            ("geometry", "geometry"),
        ):
            suffix = "" if role == "structure" else "/" + role
            self.pin(role, f"core/{fn}.json", summary["id"] + suffix, revision=summary["revision"])
        self.write()

    def pin(self, role, name, key, data=None, revision=None):
        if data is not None:
            save(self.root / name, data)
        deps = [d for d in self.doc["dependencies"] if d["role"] != role]
        self.doc["dependencies"] = [*deps, {"role": role, **dependency(self.root, name, key, revision)}]

    def write(self):
        self.doc["revision"] = digest({k: v for k, v in self.doc.items() if k != "revision"})
        save(self.file, self.doc)

    def test_projection_selects_one_instance_and_one_origin(self):
        with self.assertRaises(StudioError) as err:
            read_placement(self.file)
        self.assertEqual(err.exception.code, "missing_reference")
        before = sha256(self.file)
        p = read_placement(self.file, instance_id="second", seed=771, dimension="test:dimension")
        self.assertEqual(p["markers"]["here"]["feet"], [-1.5, 82, -31.5])
        self.assertEqual(p["status"], "planned")
        self.assertEqual(p["terrain"], "absent")
        self.assertNotIn("receipt", p)
        output = self.root / "result.json"
        result = request(
            {
                "command": "web placement",
                "args": [str(self.file)],
                "options": {"instance_id": "second", "uid": "@route", "distance": 5, "out": str(output)},
            }
        )
        self.assertEqual(result["point"], [-2, 81, -33])
        self.assertNotIn("markers", result)
        self.assertEqual(load(output)["dependencies"][0]["sha256"], before)
        self.assertEqual(sha256(self.file), before)
        for args in [
            {"instance_id": "other"},
            {"instance_id": "second", "seed": "772"},
            {"instance_id": "second", "dimension": "test:other"},
        ]:
            with self.subTest(args=args), self.assertRaises(StudioError):
                read_placement(self.file, **args)

    def test_mcp_and_cli_never_accept_an_extra_origin(self):
        workspace = Workspace(self.root)
        q = {"placement": self.file.name, "uid": "@goal", "instance_id": "first"}
        result = workspace.call("placement_marker", q)
        self.assertEqual(result["marker"]["at"], [-2, 82, -23])
        self.assertEqual(
            workspace.call("placement_marker", {**q, "uid": "@route", "distance": 5})["point"], [-2, 81, -24]
        )
        for change in (
            {"origin": [0, 0, 0]},
            {"uid": "@missing"},
            {"placement": "../placement.json"},
            {"uid": "@goal", "distance": 1},
        ):
            with self.subTest(change=change), self.assertRaises(StudioError):
                workspace.call("placement_marker", {**q, **change})
        result = request(
            {"argv": ["web", "placement", str(self.file), "--instance-id", "first", "--uid", "@goal"]}
        )
        self.assertEqual(result["markers"]["here"], workspace.call("placement_marker", q)["marker"])
        with self.assertRaises(StudioError):
            request(
                {"argv": ["web", "placement", str(self.file), "--instance-id", "first", "--origin", 0, 0, 0]}
            )

    def test_rejects_false_receipt_and_mixed_revisions(self):
        baseline = copy.deepcopy(self.doc)
        for key, bad in [
            ("rotation", 90),
            ("status", "placed"),
            ("mirror", "x"),
            ("origin", [-5, 81, 0]),
            ("instanceId", "second"),
            ("markerSha256", "1" * 64),
            ("maxInclusive", [9, 0, 8]),
        ]:
            self.doc = copy.deepcopy(baseline)
            self.doc["instances"][0][key] = bad
            self.write()
            with self.subTest(key=key), self.assertRaises(StudioError):
                read_placement(self.file, instance_id="second")
        self.doc = copy.deepcopy(baseline)
        self.doc["dependencies"][1]["revision"] = "2" * 64
        self.write()
        with self.assertRaises(StudioError):
            read_placement(self.file, instance_id="first")
        self.doc = baseline
        self.write()
        save(self.root / "project.json", {})
        with self.assertRaises(StudioError) as err:
            read_placement(self.file, instance_id="first")
        self.assertEqual(err.exception.code, "dependency_hash")

    def test_receipt_requires_complete_matching_world_and_every_piece(self):
        p = read_placement(self.file, instance_id="first")
        frame = {"session": "test-session", "gameTime": 29, "world": "test-only"}
        row = self.doc["instances"][0]
        row.update(receipt=frame, status="placed")
        n = len(p["pieces"])
        rec = {
            "instanceId": "first",
            "session": frame["session"],
            "state": "complete",
            "space": "world",
            "status": "placed",
            "layoutSha256": sha256(self.root / "core/layout.json"),
            "markerSha256": p["marker_sha256"],
            "context": {**frame, "dimension": "test:dimension"},
            "dimension": "test:dimension",
            "seed": "771",
            "size": p["size"],
            "origin": p["origin"],
            "structureId": p["id"],
            "revision": p["revision"],
            "total": n,
            "verified": n,
            "placed": n,
            "remaining": [],
            "completed": [v["id"] for v in p["pieces"]],
            "coordinates": [{"id": v["id"], "origin": v["at"], "size": v["size"]} for v in p["pieces"]],
            "resolved": p["markers"],
        }
        self.pin("receipt", "receipt.json", "test:plan/receipt", rec)
        self.write()
        with self.assertRaises(StudioError):
            read_placement(self.file, instance_id="first")
        grid = {**reference_grid(), "source": "external", "dimension": "test:dimension"}
        self.pin("grid", "grid.json", "test:grid", grid)
        src = {
            "format": "web-grid-source/1",
            "id": "test:sample",
            "revision": "test-v1",
            "source": "external",
            "world": frame["world"],
            "session": frame["session"],
            "complete": True,
            "dimension": grid["dimension"],
            "seed": "771",
            "dependencies": [dependency(self.root, "grid.json", "test:grid")],
        }
        self.pin("source", "source.json", "test:sample", src, "test-v1")
        self.write()
        self.assertEqual(read_placement(self.file, instance_id="first")["receipt"], frame)
        self.assertEqual(read_placement(self.file, instance_id="second")["status"], "planned")
        for change in (
            {"session": "other"},
            {"context": {**rec["context"], "world": "elsewhere"}},
            {"completed": []},
            {"verified": 0},
            {"resolved": {}},
            {"status": "planned"},
        ):
            self.pin("receipt", "receipt.json", "test:plan/receipt", {**rec, **change})
            self.write()
            with self.subTest(change=change), self.assertRaises(StudioError):
                read_placement(self.file, instance_id="first")
