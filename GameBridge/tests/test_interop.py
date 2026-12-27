"""Use isolated temporary paths and data, without requiring a running game."""

from __future__ import annotations

import sys
import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

GB = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(GB))
from gamebridge import client, grid, layout, operations, placements


class Interop(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_marker_spaces(self):
        markers = {
            "box": {
                "at": [3, 1, 3],
                "to": [6, 2, 6],
                "world": [13, 17, 28],
                "uid": "a",
            },
            "line": {"path": [[0, 1, 2], [1, 2, 3]], "uid": "b"},
        }
        original = deepcopy(markers)
        shifted = placements.translate(markers, [-3, -1, -3], size=[7, 3, 7])
        self.assertEqual(shifted["box"]["at"], [0, 0, 0])
        self.assertEqual(shifted["box"]["world"], [13, 17, 28])
        self.assertEqual(shifted["line"]["path"], [[-3, 0, -1], [-2, 1, 0]])
        self.assertEqual(
            placements.resolved(markers, [-3, 207, -3])["box"]["feet"], [0.5, 208, 0.5]
        )
        self.assertEqual(original, markers)
        with self.assertRaisesRegex(ValueError, "outside"):
            placements.translate(markers, [0, 0, 0], size=[6, 3, 7])
        markers["line"]["uid"] = "a"
        with self.assertRaisesRegex(ValueError, "duplicate"):
            placements.translate(markers, [0, 0, 0])
        for p in ([1, 1, True], [1, -0.25, 1], [1, 2]):
            with self.assertRaises(ValueError):
                placements.point(p, "position")

    def test_grid_integrity(self):
        base = {
            "seed": "9007199254740993",
            "dimension": "minecraft:overworld",
            "size": 4,
            "step": 2,
            "noiseY": 12,
            "minY": -64,
            "maxY": 320,
            "x0": -17,
            "z0": -1,
            "sea": 63,
        }
        grid_doc = {
            **base,
            "format": "studio-grid/1",
            "source": "external",
            "biomes": ["minecraft:forest"],
            "blocks": ["minecraft:air", "minecraft:stone"],
            "columns": [[33, 1, 319, 0] for _ in range(16)],
            "biome": [0] * 16,
        }
        grid.check_grid(grid_doc, base)
        for bad in (
            [318, 0],
            [30, 1, 30, 0, 319, 1],
            [319, 2],
            [319, -1],
            [319, False],
            [319.0, 0],
            [319],
            [],
        ):
            doc = deepcopy(grid_doc)
            doc["columns"][4] = bad
            with self.assertRaisesRegex(ValueError, r"columns\[4\]"):
                grid.check_grid(doc, base)
        for value in [2**53 + 1, str(2**63), "1_000", "-01"]:
            with self.assertRaisesRegex(ValueError, "decimal"):
                grid.check_grid({**grid_doc, "seed": value}, {**base, "seed": value})
        with self.assertRaisesRegex(ValueError, "disagree"):
            grid.sample_grid(None, seed="1", expectedSeed="2")

    def test_incomplete_never_published(self):
        bridge = client.Bridge.__new__(client.Bridge)
        bridge.io = self.root
        bridge.meta = {"session": "run"}
        status = {
            "state": "incomplete",
            "jobId": "abc",
            "folder": "abc",
            "dimension": "minecraft:overworld",
            "seed": "771",
            "missingColumns": 2,
            "size": 4,
            "step": 2,
            "x0": 7,
            "z0": 0,
            "noiseY": 64,
        }
        source = {
            **status,
            "complete": False,
            "session": "run",
            "format": "web-grid-source/1",
        }
        path = self.root / "abc" / "source.json"
        path.parent.mkdir()
        client.write(path, source)
        status["output"] = {"source.json": placements.digest(path.read_bytes())}
        saved = grid.collect(bridge, status, self.root / "copy")
        self.assertFalse(saved["complete"])
        self.assertFalse((self.root / "copy/grid.json").exists())
        with self.assertRaisesRegex(ValueError, "already exists"):
            grid.collect(bridge, status, self.root / "copy")
        path.write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "sha256"):
            grid.collect(bridge, status, self.root / "bad")
        self.assertFalse((self.root / "bad").exists())

    def test_negative_chunks_and_summary(self):
        payload = b"template bytes"
        part = {
            "id": "demo",
            "chunk": [-2, 0, -1],
            "offset": [0, 0, 0],
            "world": [-17, 5, -4],
            "size": [1, 8, 4],
            "blocks": 1,
            "air": 0,
            "sha256": placements.digest(payload),
            "path": "part.nbt",
        }
        doc = {
            "id": "gb:example",
            "format": "blockstudio.chunks/1",
            "origin": [-17, 5, -4],
            "size": [1, 8, 4],
            "chunks": [part],
            "records": 1,
            "marker_sha256": placements.marker_digest({}),
            "markers": {},
        }
        (self.root / "part.nbt").write_bytes(payload)
        path = self.root / "layout.json"
        client.write(path, doc)
        self.assertEqual(layout.read_layout(path)["origin"], doc["origin"])
        moved = layout.enrich(
            {"origin": [-1, 0, 0], "placed": 1, "state": "complete"}, doc
        )
        self.assertEqual(moved["coordinates"][0]["chunkStart"], [-1, 0])
        for key, value in [
            ("world", [-15, 5, -4]),
            ("size", [2, 8, 4]),
            ("sha256", "0" * 64),
            ("path", "../outside.nbt"),
            ("blocks", 2),
        ]:
            client.write(path, {**doc, "chunks": [{**part, key: value}]})
            with self.assertRaises(ValueError):
                layout.read_layout(path)

    def test_protocol_validation(self):
        self.assertEqual(operations.describe()["protocol"], 1)
        operations.check_fields("step", {"ticks": 2, "continuous": True})
        operations.check_fields(
            "plugin",
            {"plugin": "vfxstudio", "action": "preview", "worldPos": [0, 64, 0]},
        )
        operations.check_fields("photo", {"name": "view", "frame": 42})
        for op, args in [
            ("step", {"ticks": 2, "continuous": 1}),
            ("grid", {"action": "cancel"}),
            ("layout", {"action": "retry"}),
            ("photo", {"name": "a", "unknown": 0}),
            ("trace", {"name": "test", "stop": True}),
        ]:
            with self.assertRaises(ValueError):
                operations.check_fields(op, args)

    def test_locked_reply_does_not_repeat_command(self):
        b = client.Bridge.__new__(client.Bridge)
        b.run = b.io = self.root
        b.meta = {"pid": 1, "session": "run"}
        b.timeout = 1
        client.write(b.run / "instance.json", b.meta)
        (b.io / "ready.json").touch()
        calls = []
        original_read = client.read
        # Avoid changing the helper's binding while constructing the mock response.
        original_write = client.write

        def submit(path, data):
            calls.append(data["id"])
            original_write(
                path.with_suffix(".reply"),
                {"id": data["id"], "ok": True, "result": {"count": 1}},
            )

        blocked = []

        def read(path):
            if path.suffix == ".reply" and not blocked:
                blocked.append(path)
                raise PermissionError("temporary scanner lock")
            return original_read(path)

        with (
            patch.object(client, "write", submit),
            patch.object(client, "read", read),
            patch.object(client, "alive", return_value=True),
        ):
            self.assertEqual(b.call("step", ticks=1), {"count": 1})
        self.assertEqual((len(calls), len(blocked)), (1, 1))


if __name__ == "__main__":
    unittest.main()
