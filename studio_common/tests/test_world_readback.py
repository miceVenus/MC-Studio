"""Tiny synthetic maps and captures. No personal saves, game library, or production resources."""

import gzip
import json
import tempfile
import unittest
from pathlib import Path

import VFXStudio
import WorldStudio
from studio_common import mcp
from studio_common.project import StudioError, read, save, sha
from WorldStudio.fixed import Volume
from WorldStudio.readback import agrees
from WorldStudio.record import pack_tile
from WorldStudio.regions import Tiles, compact


class WorldReadback(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name).resolve()
        self.source = self.path / "map.nbt"
        self.palette = ["minecraft:air", "minecraft:stone", "minecraft:water"]
        self.vox = bytearray([1, 0, 0, 0, 0, 0] * 20 * 5)
        self.source.write_bytes(compact([20, 6, 5], self.palette, self.vox))
        save(
            self.path / "settings.json",
            {
                "id": "test:world",
                "origin": [-2, 0, -2],
                "spawn": [0, 1, 0],
                "portals": {"end": [16, 1, 0]},
                "clearance": {"door": [[4, 1, 0], [4, 2, 0]]},
            },
        )
        self.tool("world_partition", source="map.nbt", settings="settings.json", output="design")
        self.plan = {
            "format": "world-designs/1",
            "sites": {
                "trial": {
                    "path": "design/index.json",
                    "connect": ["end"],
                    "buildings": [{"id": "hall", "min": [4, 1, -2], "max": [4, 2, 2]}],
                }
            },
        }
        save(self.path / "plan.json", self.plan)

    def tool(self, verb, **args):
        project = VFXStudio.Project if verb.startswith("vfx_") else WorldStudio.Project
        return json.loads(mcp.call(project, self.path, verb, args)["content"][0]["text"])

    def test_selective_reads_and_edit(self):
        d = Tiles(self.path / "design/index.json", limit=1)
        self.assertEqual(len(d.table), 6)
        self.assertEqual(d.column(-2, -2), b"\1\0\0\0\0\0")
        self.assertIsNone(d.column(18, 2))
        d.column(16, 1)
        self.assertEqual((len(d.cache.data), d.cache.loads), (1, 2))
        stats = self.tool(
            "world_window", source="design/index.json", output="detail", options={"bounds": [-2, -2, 17, 2]}
        )
        self.assertEqual(Volume((self.path / "detail/map.nbt").read_bytes()).vox, self.vox)
        self.assertEqual(stats["size"], [20, 6, 5])
        self.assertEqual(stats["points"]["spawn"]["point"], [0, 1, 0])
        self.assertEqual(stats["points"]["end"]["point"], [16, 1, 0])
        self.vox[2] = 2
        (self.path / "edited.nbt").write_bytes(compact([20, 6, 5], self.palette, self.vox))
        result = self.tool(
            "world_partition",
            source="edited.nbt",
            settings="settings.json",
            previous="design/index.json",
            output="changed",
        )
        self.assertEqual((result["changed"], result["dirty"]), (1, 4))
        with self.assertRaises(StudioError):
            self.tool(
                "world_window",
                source="design/index.json",
                output="outside",
                options={"bounds": [0, 0, 18, 1]},
            )

    def fixture(self, *, broken=False, omit=False, links=True):
        rows = []
        for cz in (-1, 0):
            for cx in (0, 1):
                t = {
                    "palette": [
                        ["minecraft:air", True, False, ""],
                        ["minecraft:stone", False, True, ""],
                        ["minecraft:water", False, False, "minecraft:water"],
                    ],
                    "columns": [],
                    "base": [[0, 1, 5, 0]] * 256,
                    "biomes": ["test:biome"] * 256,
                    "biomeY": 2,
                    "references": [],
                    "starts": [],
                }
                if cz == 0:
                    if cx == 0:
                        t["starts"] = [{"id": "a:hut", "box": [15, 0, 0, 16, 3, 0], "pieces": []}]
                    if links or cx == 0:
                        t["references"] = [["a:hut", 0, 0]]
                for n in range(256):
                    x, z = cx * 16 + n % 16, cz * 16 + n // 16
                    col = [0, 1, 5, 0]
                    if broken and x == 4:
                        col = [3, 1, 5, 0] if z != 0 else [0, 0, 1, 2, 5, 0]
                    t["columns"].append(col)
                packed = gzip.compress(json.dumps(t).encode("utf8"), mtime=0)
                h = sha(packed)
                dest = self.path / "tiles" / (h + ".json.gz")
                dest.parent.mkdir(exist_ok=True)
                dest.write_bytes(packed)
                if not omit or cx == 0:
                    rows.append({"cx": cx, "cz": cz, "dimension": "test:world", "sha256": h})
        root = {
            "format": "world-readback/1",
            "seed": "-9007199254740993",
            "mods": {},
            "tiles": rows,
            "dimensions": {"test:world": {"minY": 0, "maxY": 5, "structuresEnabled": True}},
            "sites": [
                {
                    "name": "trial",
                    "dimension": "test:world",
                    "area": [0, -2, 17, 2],
                    "offset": [0, 0, 0],
                    "sha256": sha(self.source.read_bytes()),
                }
            ],
            "targets": [
                {"id": "a:hut", "chunk": [0, 0], "dimension": "test:world"},
                {"id": "a:missing", "chunk": [0, 0], "dimension": "test:world"},
            ],
        }
        save(self.path / "input.json", root)

    def test_missing_links_damage_and_route(self):
        self.fixture(broken=True, links=False)
        a = self.tool("world_diff", source="input.json", design="plan.json", output="out")
        r = read(self.path / "out/report.json")
        self.assertEqual(a["structures"], {"check": 1, "missing": 1})
        self.assertEqual(r["structures"][0]["missingLinks"], [[1, 0]])
        s = r["sites"][0]
        self.assertTrue({"buried", "floating", "leak"} <= s["problems"].keys())
        self.assertEqual(s["routes"][0]["status"], "disconnected")
        self.assertGreater(s["counts"]["postBase"], 0)

    def test_unread_unknown_and_bad_checksum(self):
        self.fixture(omit=True)
        self.tool("world_diff", source="input.json", design="plan.json", output="out")
        r = read(self.path / "out/report.json")
        self.assertEqual(r["structures"][0]["status"], "unknown")
        self.assertEqual(r["sites"][0]["status"], "unknown")
        self.assertEqual(r["sites"][0]["counts"]["unknownColumns"], 10)
        for p in (self.path / "tiles").glob("*.gz"):
            p.write_bytes(b"corrupt")
        with self.assertRaises(StudioError):
            self.tool("world_diff", source="input.json", design="plan.json", output="bad")

    def test_atlas_reuses_only_unaffected_sites(self):
        self.fixture()
        initial = self.tool("world_atlas", source="map.nbt", settings="settings.json", output="atlas")
        snapshot = read(self.path / "input.json")

        def audit(name, info, previous=None):
            plan = {"format": "world-designs/1", "sites": {"trial": {"path": f"atlas/{name}.json"}}}
            snapshot["sites"][0]["sha256"] = info["source"]
            save(self.path / f"{name}.input.json", snapshot)
            save(self.path / f"{name}.plan.json", plan)
            return self.tool(
                "world_diff",
                source=f"{name}.input.json",
                design=f"{name}.plan.json",
                output=f"{name}_audit",
                **({"previous": f"{previous}_audit/report.json"} if previous else {}),
            )

        def modify(source, name, info, x):
            return self.tool(
                "world_edit",
                source=f"atlas/{source}.json",
                output=f"atlas/{name}.json",
                options={
                    "expect": info["revision"],
                    "patch": {
                        "format": "world-edit/1",
                        "ops": [{"op": "set", "at": [x, 2, 1], "state": "minecraft:water"}],
                    },
                },
            )

        self.assertEqual(audit("index", initial)["reused"], 0)
        outside = modify("index", "outside", initial, -1)
        self.assertEqual(audit("outside", outside, "index")["reused"], 1)
        inside = modify("outside", "inside", outside, 3)
        self.assertEqual(audit("inside", inside, "outside")["reused"], 0)

    def test_previous_and_cross_chunk_route(self):
        self.fixture()
        self.tool("world_diff", source="input.json", design="plan.json", output="initial")
        r = read(self.path / "initial/report.json")
        self.assertEqual(r["sites"][0]["routes"][0]["steps"], 16)
        self.assertEqual(r["structures"][0]["status"], "found")
        after = self.tool(
            "world_diff",
            source="input.json",
            design="plan.json",
            output="repeat",
            previous="initial/report.json",
        )
        self.assertEqual(after["reused"], 1)
        self.plan["sites"]["trial"]["strict"] = True
        save(self.path / "changed.json", self.plan)
        changed = self.tool(
            "world_diff",
            source="input.json",
            design="changed.json",
            output="change",
            previous="initial/report.json",
        )
        self.assertEqual(changed["reused"], 0)
        self.assertTrue(agrees("a:a[axis=x]", "a:a[axis=x,age=2]"))
        self.assertFalse(agrees("a:a[axis=y]", "a:a[axis=x]"))

    def test_sight_rejects_bad_clock(self):
        fake = {"format": "vfx-sight/1", "scenes": [{"scene": "day", "warning": 16, "hit": 24, "frames": {}}]}
        save(self.path / "bad-capture.json", fake)
        with self.assertRaises(StudioError):
            self.tool("vfx_visibility", source="bad-capture.json", output="no")
        self.assertFalse((self.path / "no").exists())

    def test_normalized_tile_order(self):
        a = {
            "starts": [],
            "references": [["example:b", 1, 2], ["example:a", 0, 0]],
            "columns": [[8, 1], [8, 2]],
        }
        b = {"columns": a["columns"], "references": a["references"][::-1], "starts": []}
        self.assertEqual(pack_tile(a), pack_tile(b))
        b["columns"] = b["columns"][::-1]
        self.assertNotEqual(pack_tile(a), pack_tile(b))
