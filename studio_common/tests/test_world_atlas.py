"""Synthetic uint16 fixtures for the large-world CLI/MCP and sparse GameBridge handoff."""

import json
import struct
import tempfile
import unittest
import zlib
from importlib.util import find_spec
from pathlib import Path

from studio_common import mcp
from studio_common.project import StudioError, read, save
from WorldStudio import Project
from WorldStudio.atlas import Atlas
from WorldStudio.atlas_checks import hits, registry
from WorldStudio.fixed import Volume
from WorldStudio.regions import compact


class AtlasTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.palette = [
            "minecraft:air",
            "minecraft:bedrock",
            "minecraft:structure_void",
            "minecraft:deepslate",
        ]
        self.palette.extend("test:state_" + str(i) for i in range(4, 1063))
        self.size = [35, 6, 3]
        self.vox = [0] * (35 * 6 * 3)
        self.vox[::6] = [1] * (35 * 3)
        self.vox[1 * 6 + 1] = 1062
        self.vox[1 * 6 + 2] = 256
        self.raw = struct.pack(f"<{len(self.vox)}H", *self.vox)
        (self.root / "map.raw").write_bytes(self.raw)
        save(self.root / "map.json", {"origin": [-2, 10, -1], "size": self.size, "palette": self.palette})
        save(
            self.root / "checks.json",
            {
                "format": "world-checks/1",
                "checks": [
                    {"id": "hit", "kind": "area", "bounds": [-2, 10, -1, -1, 13, 0]},
                    {"id": "new", "kind": "route", "path": [[0, 11, -2], [0, 11, 10]]},
                    {"id": "miss", "kind": "sight", "eye": [15, 10, 0], "target": [20, 12, 0]},
                    {"id": "sight", "kind": "sight", "eye": [-0.5, 11.5, 1.5], "target": [-0.5, 11.5, -0.5]},
                    {"id": "cam", "kind": "camera", "eye": [0, 11, 10], "target": [0, 11, 0]},
                ],
            },
        )
        self.index = "atlas/index.json"
        self.base = self.tool("atlas", source="map.json", raw="map.raw", checks="checks.json", output="atlas")
        self.patch = {
            "format": "world-edit/1",
            "ops": [{"op": "move", "box": [-1, 11, -1, -1, 12, -1], "by": [1, 0, 0]}],
        }

    def tool(self, verb, **args):
        result = mcp.call(Project, self.root, "world_" + verb, args)
        return json.loads(result["content"][0]["text"])

    def apply(self, **kw):
        return self.tool(
            "edit",
            source=self.index,
            output="atlas/v2.json",
            options={"patch": self.patch, "expect": self.base["revision"], **kw},
        )

    def test_lazy_negative_world_and_raw_roundtrip(self):
        store = Atlas(self.root / self.index, limit=1)
        self.assertEqual(store.cache.loads, 0)
        self.assertEqual(store.column(-1, -1).tolist(), [1, 1062, 256, 0, 0, 0])
        self.assertEqual(store.voxel([-1, 12, -1])["state"], "test:state_256")
        self.assertEqual(store.cache.loads, 1)
        self.assertEqual(store.column(32, 1)[0], 1)
        self.assertIsNone(store.column(33, 1))
        self.assertEqual(len(store.cache.data), 1)
        self.assertEqual(
            self.tool("voxel", source=self.index, options={"at": [-1, 11, -1]})["chunk"], [-1, -1]
        )
        self.tool("export_atlas", source=self.index, output="out")
        self.assertEqual((self.root / "out/map.raw").read_bytes(), self.raw)
        self.assertEqual(read(self.root / "out/map.json")["origin"], [-2, 10, -1])

    def test_crop_and_reimport_high_ids(self):
        report = self.tool(
            "window",
            source=self.index,
            output="crop",
            options={"bounds": [-1, -1, 0, 0], "y_range": [11, 13]},
        )
        self.assertEqual(report["tileLoads"], 4)
        self.assertEqual(report["origin"], [-1, 11, -1])
        vol = Volume((self.root / "crop/map.nbt").read_bytes())
        self.assertEqual(vol.vox[:3].tolist(), [1062, 256, 0])
        self.assertEqual(vol.mask[:3], b"\1\1\0")
        self.assertEqual(read(self.root / "crop/dimension.json")["indexBits"], 16)
        self.tool("partition", source="crop/map.nbt", settings="crop/settings.json", output="again")
        self.assertEqual(Atlas(self.root / "again/index.json").voxel([-1, 12, -1])["index"], 256)
        with self.assertRaises(StudioError):
            self.tool(
                "window",
                source=self.index,
                output="bad",
                options={"bounds": [-1, -1, 0, 0], "y_range": [0, 9]},
            )

    def test_sight_without_edit(self):
        result = self.tool("voxel", source=self.index, options={"sight": "sight"})
        self.assertEqual(result["sight"]["first"]["at"], [-1, 11, -1])
        self.assertIsNone(result["sight"]["unknown"])
        self.assertEqual(result["sight"]["scope"], "voxel-only")
        with self.assertRaises(StudioError):
            self.tool("voxel", source=self.index, options={"sight": "cam"})

    def test_move_trace_dry_run_undo_and_dirty(self):
        before = (self.root / self.index).read_bytes()
        dry = self.tool("edit", source=self.index, options={"patch": self.patch, "trace": True})
        self.assertEqual(dry["baked"], 0)
        self.assertEqual(dry["sight"][0]["before"]["at"], [-1, 11, -1])
        self.assertIsNone(dry["sight"][0]["after"])
        self.assertEqual(set(dry["tests"]), {"hit", "new", "cam", "sight"})
        self.assertEqual([p.name for p in (self.root / "atlas").glob("*.json")], ["index.json"])
        result = self.apply()
        self.assertEqual(result["baked"], 2)
        self.assertEqual(result["changed"], [[-1, -1], [0, -1]])
        self.assertEqual(result["dirtyCount"], 6)
        self.assertEqual(result["tileLoads"], 2)
        self.assertEqual((self.root / self.index).read_bytes(), before)
        store = Atlas(self.root / "atlas/v2.json")
        self.assertEqual(store.voxel([-1, 11, -1])["index"], 0)
        self.assertEqual(store.voxel([0, 11, -1])["index"], 1062)
        undo = self.tool(
            "edit", source="atlas/v2.json", edits="atlas/v2.changes/undo.json", output="atlas/undo.json"
        )
        self.assertEqual(undo["source"], self.base["source"])
        with self.assertRaises(FileExistsError):
            self.apply()

    def test_overlapping_move_and_fill(self):
        self.patch["ops"][0]["by"] = [0, 1, 0]
        self.patch["ops"].append({"op": "fill", "box": [15, 12, 0, 16, 13, 1], "state": "test:marble"})
        self.apply()
        after = Atlas(self.root / "atlas/v2.json")
        self.assertEqual(after.column(-1, -1).tolist(), [1, 0, 1062, 256, 0, 0])
        self.assertEqual(after.voxel([16, 13, 1])["index"], 1063)

    def test_stale_missing_conflict_and_escape(self):
        for expect in ("old", None):
            with self.assertRaises(StudioError):
                self.tool(
                    "edit",
                    source=self.index,
                    output="atlas/v2.json",
                    options={"patch": self.patch, **({"expect": expect} if expect else {})},
                )
        for delta in ([1, -1, 0], [-2, 0, 0]):
            self.patch["ops"][0]["by"] = delta
            with self.assertRaises(StudioError):
                self.apply()
        with self.assertRaises(StudioError):
            self.tool("atlas", source="map.json", raw="../map.raw", output="bad")
        self.assertFalse((self.root / "atlas/v2.changes").exists())

    def test_bad_payload_detected_only_on_access(self):
        store = Atlas(self.root / self.index)
        row = store.table[2, 0]
        with (store.root / "frames.bin").open("r+b") as out:
            out.seek(row["offset"])
            out.write(b"\xff")
        self.assertEqual(store.column(-1, -1)[1], 1062)
        with self.assertRaises(StudioError):
            store.column(32, 1)
        with self.assertRaises(StudioError):
            store.export(self.root / "out")
        self.assertFalse((self.root / "out").exists())

    def native(self):
        # NFM uses exact ASCII names and big-endian words. One reference at world [0,0,0].
        def string(s):
            return struct.pack(">H", len(s)) + s.encode("ascii")

        header = struct.pack(">4sHHH", b"NFM1", 2, 320, len(self.palette))
        header += b"".join(map(string, self.palette))
        header += struct.pack(">H", 1) + string("test:shed") + struct.pack(">hhhH", 0, 0, 0, 1)
        header += struct.pack(">hhh", 1, 0, 0) + string("test:protected")
        plain = bytes(2 * 16 * 16 * 320)
        data = bytearray(header)
        for i in range(4):
            frame = zlib.compress((b"\0\2" + plain[2:]) if i == 3 else plain, 4)
            data += struct.pack(">I", len(frame)) + frame
        (self.root / "test.nfm").write_bytes(data)
        raw = bytearray(2 * 32 * 32 * 320)
        struct.pack_into("<H", raw, (16 * 32 + 16) * 320 * 2, 1062)
        (self.root / "test.raw").write_bytes(raw)
        save(self.root / "test.json", {"size": [32, 320, 32], "palette": self.palette})
        return data

    def test_nfm_lossless_links_and_unresolved(self):
        original = self.native()
        result = self.tool("atlas", source="test.nfm", output="n")
        self.assertEqual(result["unresolved"], 1)
        self.assertTrue(Atlas(self.root / "n/index.json").voxel([0, 0, 0])["unknown"])
        with self.assertRaises(StudioError):
            self.tool("window", source="n/index.json", output="bad", options={"bounds": [0, 0, 0, 0]})
        self.tool("export_atlas", source="n/index.json", output="copy")
        self.assertEqual((self.root / "copy/map.nfm").read_bytes(), original)
        result = self.tool(
            "atlas", source="test.nfm", metadata="test.json", raw="test.raw", output="resolved"
        )
        self.assertEqual(result["linked"], 1)
        for x in [0, 1, 2]:
            op = {"op": "set", "at": [x, 0, 0], "state": "test:state_256"}
            args = {
                "source": "resolved/index.json",
                "output": "resolved/edit.json",
                "options": {"expect": result["revision"], "patch": {"format": "world-edit/1", "ops": [op]}},
            }
            if x != 2:
                with self.assertRaises(StudioError):
                    self.tool("edit", **args)
            else:
                self.tool("edit", **args)
        edited = Atlas(self.root / "resolved/edit.json")
        self.assertEqual(edited.voxel([0, 0, 0])["index"], 1062)
        edited.export(self.root / "export")
        fresh = self.tool("atlas", source="export/map.nfm", output="reload")
        self.assertEqual(fresh["unresolved"], 1)
        self.assertEqual(Atlas(self.root / "reload/index.json").voxel([2, 0, 0])["index"], 256)

    def test_bad_raw_pair_and_trailing_frame(self):
        original = self.native()
        with (self.root / "test.raw").open("r+b") as out:
            out.write(b"\1")
        with self.assertRaises(StudioError):
            self.tool("atlas", source="test.nfm", raw="test.raw", metadata="test.json", output="oops")
        self.assertFalse((self.root / "oops").exists())
        (self.root / "extra.nfm").write_bytes(original + b"extra")
        with self.assertRaises(StudioError):
            self.tool("atlas", source="extra.nfm", output="invalid")

    def test_nbt_legacy_and_wrong_index(self):
        self.assertFalse(Volume(compact([1, 1, 1], self.palette[:2], b"\1")).wide)
        for payload in (b"\x01", b"\xff\xff"):
            with self.assertRaises(StudioError):
                Volume(compact([1, 1, 1], self.palette, payload, wide=True))

    def test_registry_and_camera(self):
        cam = {"id": "x", "kind": "camera", "eye": [1, 2, 3], "target": [10, 2, 3], "distance": 100}
        self.assertFalse(hits(cam, [-10, 0, 0, -9, 1, 1]))
        self.assertTrue(hits(cam, [7, 2, 2, 8, 3, 3]))
        with self.assertRaises(StudioError):
            registry({"format": "world-checks/1", "checks": [cam, cam]})
        for fields in ({"kind": "sight", "fov": -1}, {"title": 5}, {"typo": 1}):
            with self.subTest(fields=fields), self.assertRaises(StudioError):
                registry({"format": "world-checks/1", "checks": [{**cam, **fields}]})

    @unittest.skipUnless(find_spec("blockstudio") and find_spec("gamebridge"), "Requires MC Studio")
    def test_layout_includes_air(self):
        result = self.apply(layout=True)
        self.assertEqual(result["layout"]["air"], 2)
        self.assertEqual(result["layout"]["records"], 4)
        self.assertEqual(result["layout"]["chunks"], 2)
