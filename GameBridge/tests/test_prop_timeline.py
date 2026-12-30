import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from gamebridge.operations import check_fields
from gamebridge.prop_timeline import capture, replay


class Timeline(unittest.TestCase):
    def test_fields(self):
        args = {"action": "start", "plugin": "workshop"}
        check_fields("prop_timeline", {**args, "pos": [0, 0, 0]})
        check_fields("prop_timeline", {**args, "worldPos": [-30, 77, 148]})
        for action in ("read", "stop"):
            check_fields("prop_timeline", {**args, "action": action})
        for extra in (
            {},
            {"pos": [1, 2]},
            {"pos": [3, 19, 1]},
            {"pos": [0, 0, 0], "worldPos": [0, 0, 0]},
            {"worldPos": [2, 3, True]},
            {"worldPos": [3, 1, 1], "action": "stop"},
            {"action": "bogus"},
        ):
            with self.assertRaises(ValueError):
                check_fields("prop_timeline", {**args, **extra})

    def test_replay_and_no_clobber(self):
        data = {
            "format": "propstudio.timeline/1",
            "namespace": "workshop",
            "active": False,
            "worldPos": [1, 0, -1],
            "dimension": "minecraft:overworld",
            "dropped": 7,
            "events": [{"seq": i + 8, "event": "slots", "full": True, "tick": 8} for i in range(64)],
        }
        bridge = Mock()
        bridge.call.return_value = data
        with tempfile.TemporaryDirectory() as dest:
            path = Path(dest) / "first.json"
            fields = {"plugin": "workshop", "action": "stop"}
            self.assertEqual(capture(bridge, fields, path)["events"], 64)
            with self.assertRaisesRegex(ValueError, "new"):
                capture(bridge, fields, path)
            bridge.call.assert_called_once_with("prop_timeline", **fields)
            record = json.loads(path.read_bytes())
        self.assertEqual(replay(record, seq=23)["event"], data["events"][15])
        for seq in (7, 72):
            with self.assertRaisesRegex(ValueError, "range"):
                replay(record, seq=seq)
        record["events"][3]["seq"] = 13
        with self.assertRaisesRegex(ValueError, "sequence"):
            replay(record)
