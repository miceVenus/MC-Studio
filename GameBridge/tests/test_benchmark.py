import tempfile
import unittest
from pathlib import Path

from gamebridge.benchmark import command, execute, summarize
from gamebridge.operations import check_fields


def sample(count, variant):
    return {
        "framesMs": [10] * 99 + [50],
        "seen": [count] * 100,
        "expected": count,
        "variant": variant,
        "elapsedMs": 1040,
        "requestedMs": 1000,
        "supported": True,
        "gpuMs": [],
        "serverMspt": [4, 6],
        "jvm": {},
    }


class Client:
    def __init__(self, fail=False):
        self.fail = fail
        self.frozen = False
        self.entities = set()

    def call(self, op, **args):
        check_fields(op, args)
        if op == "status":
            return {
                "frozen": self.frozen,
                "actors": [],
                "capabilities": {"profile_frames": {"installed": True}},
            }
        if op in ("freeze", "resume"):
            self.frozen = op == "freeze"
        if op == "spawn":
            self.entities.add(args["id"])
        if op == "remove":
            self.entities.remove(args["id"])
        if op == "profile_frames":
            if self.fail:
                raise ValueError("Timeout")
            return sample(len(args["subjects"]), args["variant"])


class Bench(unittest.TestCase):
    def test_frames(self):
        raw = sample(1, "baseline")
        row = summarize(raw)
        self.assertEqual(row["onePercentLow"], 20)
        self.assertEqual(row["meanMs"], 10.4)
        self.assertEqual(row["mspt"], 5)
        self.assertIsNone(row["gpuMs"])
        self.assertIsNone(row["processCpuCores"])
        raw["seen"][2] = 0
        self.assertFalse(summarize(raw)["valid"])
        raw["seen"][2] = 1
        raw["supported"] = False
        self.assertFalse(summarize(raw)["valid"])

    def test_matrix(self):
        plan = command(["minecraft:cow", "--plan"], "test", 30)
        with tempfile.TemporaryDirectory() as tmp:
            client = Client()
            result = execute(client, plan, Path(tmp) / "run")
            self.assertEqual(len(result["results"]), 16)
            self.assertTrue(result["ok"])
            self.assertFalse(client.entities)
            self.assertFalse(client.frozen)
            self.assertTrue((Path(tmp) / "run/results.csv").is_file())

    def test_restore_on_error(self):
        client = Client(True)
        client.frozen = True
        plan = command(["minecraft:cow", "--plan"], "test", 30)
        with (
            tempfile.TemporaryDirectory() as tmp,
            self.assertRaisesRegex(ValueError, "Timeout"),
        ):
            execute(client, plan, Path(tmp) / "run")
        self.assertTrue(client.frozen)
        self.assertFalse(client.entities)
