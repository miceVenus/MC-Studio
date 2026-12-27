"""Run all exchanges with small synthetic data instead of studio installations."""

import tempfile
import unittest
from pathlib import Path

import VFXStudio
import WorldStudio
from examples.generate import generate
from studio_common.cli import dispatch
from studio_common.exchange import verify_inputs
from studio_common.project import StudioError, read, save
from WorldStudio import partitions

ROOT = Path(__file__).resolve().parents[2]


class Exchanges(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.path = Path(temp.name) / "demo"
        cls.examples = generate(cls.path)

    def test_offline_fixtures_are_reproducible(self):
        for name, text in self.examples.items():
            self.assertEqual((ROOT / name).read_text("utf8"), text, name)

    def test_pack_and_follow(self):
        req = {
            "action": "link",
            "source": self.path / "interface.zip",
            "options": {"clip": "pulse", "tick": 15, "feet": [5, 2, 7], "yaw": 0},
        }
        data = dispatch(VFXStudio.Project, req)
        self.assertEqual(data["bindingCount"], 4)
        self.assertEqual(data["sample"]["sockets"]["es_aim"]["position"], [5, 2, 10])
        by_id = {event["cueId"]: event for event in data["schedule"]}
        self.assertEqual(by_id["charge"]["sampledAt"], 15)
        self.assertEqual(by_id["fx_warn"]["sampledAt"], 10)
        self.assertEqual(by_id["fx_warn"]["end"], 20)
        folder = self.path / "output"
        pack = {"action": "pack", "source": req["source"], "output": folder, "options": {"substeps": 1}}
        result = dispatch(VFXStudio.Project, pack)
        self.assertEqual(result["rows"], 4)
        verify_inputs(folder / "bindings.json", read(folder / "bindings.json"))

    def test_bad_revision(self):
        with self.assertRaises(StudioError):
            dispatch(
                VFXStudio.Project,
                {"action": "link", "source": self.path / "interface.zip", "options": {"revision": "a" * 64}},
            )

    def test_partition_grid_round_trip(self):
        doc = WorldStudio.Project.example(seed="-12").doc
        doc["bounds"]["size"] = 24
        grid = WorldStudio.Project(doc).grid()
        save(self.path / "grid.json", grid)
        folder = self.path / "split"
        manifest = partitions.export(self.path / "grid.json", folder, 8)
        self.assertEqual(len(manifest["dependencies"]), 9)
        self.assertEqual(partitions.join(folder), grid)

    def test_site_and_streams(self):
        plan = self.path / "site/placement.json"
        data = dispatch(WorldStudio.Project, {"action": "site", "source": plan, "options": {"uid": "edge"}})
        self.assertEqual(data["matches"][0]["points"][0], [-2, 65, -2])
        out = self.path / "streams"
        dispatch(VFXStudio.Project, {"action": "streams", "source": self.path / "flow.json", "output": out})
        verify_inputs(out / "streams.json", read(out / "streams.json"))

    def test_corrupt_placement(self):
        doc = read(self.path / "site/placement.json")
        doc["instances"][0]["origin"][0] += 1
        save(self.path / "site/bad.json", doc)
        with self.assertRaises(StudioError):
            dispatch(WorldStudio.Project, {"action": "site", "source": self.path / "site/bad.json"})

    def test_synthetic_leak(self):
        output = self.path / "diff"
        dispatch(
            WorldStudio.Project,
            {
                "action": "diff",
                "source": self.path / "sample.json",
                "design": self.path / "designs.json",
                "output": output,
            },
        )
        site = read(output / "report.json")["sites"][0]
        self.assertEqual(site["problems"], {"leak": 1})
        self.assertEqual(site["examples"]["leak"][0]["point"], [7, 1, 8])
        self.assertEqual(site["counts"]["delta"], 1)
        self.assertIn("MIT License", (output / "index.html").read_text("utf8"))
