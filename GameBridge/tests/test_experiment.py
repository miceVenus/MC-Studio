import json
import tempfile
import unittest
from pathlib import Path

from gamebridge.experiment import load_plan, recording, replay, validate, wait_until


class Fake:
    _recording = None

    def __init__(self):
        self.meta = {"mods": ["self"]}

    elapsed = 0

    def call(self, op, **args):
        return {
            "dimension": "minecraft:the_end",
            "seedText": "771",
            "origin": [0, 82, 0],
            "events": [{"count": self.elapsed}],
        }

    def step(self, ticks):
        self.elapsed += ticks


class Experiments(unittest.TestCase):
    def test_example(self):
        p = load_plan(Path(__file__).parents[1] / "examples/expedition.yaml")
        self.assertIn(
            {"equip": {"type": "minecraft:shield", "hand": "off"}}, p["steps"]
        )

    def test_yaml(self):
        with tempfile.TemporaryDirectory() as d:
            x = Path(d) / "test.yaml"
            for bad in [
                "steps: [{save: true, save: true}]",
                "steps: [&x {save: true}, *x]",
                "steps: [{reload: false}]",
                "steps: [{screenshot: ../x}]",
                "steps: [{dimension: 1}]",
            ]:
                x.write_text("dimension: minecraft:overworld\n" + bad)
                with self.assertRaises(ValueError):
                    load_plan(x)

    def test_wait(self):
        f = Fake()
        self.assertEqual(
            wait_until(f, "events.0.count", 3, 3, 2, "observe", {}, "eq")["ticks"], 3
        )
        with self.assertRaises(ValueError):
            wait_until(f, "mode", 1, 1, 1, "control", {"action": "give"}, "eq")

    def test_replay_check(self):
        f = Fake()
        with tempfile.TemporaryDirectory() as d:
            x = Path(d) / "inputs.json"
            with recording(f, x):
                f._recording.append({"op": "step", "ticks": 1})
            self.assertTrue(replay(f, x)["ok"])
            doc = json.loads(x.read_text())
            doc["commands"].append({"op": "remove", "id": "cow"})
            x.write_text(json.dumps(doc))
            with self.assertRaises(ValueError):
                replay(f, x)
            f.meta = {"mods": ["test"]}
            with self.assertRaisesRegex(ValueError, "environment"):
                replay(f, x)

    def test_same_tick(self):
        row = {"id": "p", "action": "interact", "target": "cow"}
        p = {"dimension": "x:d", "steps": [{"parallel": [row]}]}
        validate(p)
        row["pos"] = [1, 0, 0]
        with self.assertRaises(ValueError):
            validate(p)
