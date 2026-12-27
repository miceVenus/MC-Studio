import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from gamebridge.client import BridgeError, instance, pointer, write
from gamebridge.conditions import perform
from gamebridge.experiment import validate
from gamebridge.presets import resolve

from gamebridge import snapshots as worlds


class WorldTests(unittest.TestCase):
    def test_presets(self):
        self.assertEqual(resolve("Survival")["rules"], {})
        self.assertTrue(resolve("survival")["generateStructures"])
        self.assertFalse(resolve()["generateStructures"])
        self.assertEqual(
            resolve("Benchmark", {"rules": {"randomTickSpeed": 3}})["rules"][
                "randomTickSpeed"
            ],
            3,
        )
        with self.assertRaises(ValueError):
            resolve("Survival", {"generateStructures": "false"})

    def test_cold_snapshot(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.dict(os.environ, GAMEBRIDGE_HOME=folder),
        ):
            meta = {
                "id": "a" * 16,
                "pid": 0,
                "session": "b" * 32,
                "minecraft": "1.21.1",
                "loader": "neoforge-21.1.268",
            }
            run = Path(folder) / ".local/runs" / meta["id"]
            ref = pointer("lab")
            ref.parent.mkdir(parents=True)
            level = Path("saves") / worlds.world(meta)
            file = level / "DIM-1/region/data"
            for rel in [
                file,
                level / "level.dat",
                level / "session.lock",
                "mods/a.jar",
                ".bridge/origins.json",
                ".bridge/token/file.req",
            ]:
                p = run / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(b"original")
            write(run / "instance.json", meta)
            write(ref, meta)
            worlds.capture("lab", "boss")
            self.assertEqual(len(worlds.verify("boss")["files"]), 4)
            worlds.fork("boss", "melee")
            branch, info = instance("melee")
            self.assertNotEqual(info["id"], info["worldId"])
            self.assertFalse((branch / level / "session.lock").exists())
            (branch / file).write_bytes(b"trial")
            worlds.fork("boss", "melee", reset=True)
            self.assertEqual((branch / file).read_bytes(), b"trial")
            self.assertEqual((instance("melee")[0] / file).read_bytes(), b"original")
            self.assertEqual((run / file).read_bytes(), b"original")
            with self.assertRaises(BridgeError):
                worlds.fork("boss", "lab", reset=True)
            with self.assertRaises(BridgeError):
                worlds.capture("lab", "boss")
            with self.assertRaises(ValueError):
                worlds.fork("boss", "../lab")
            (worlds.location("boss") / "data" / file).write_bytes(b"bad")
            with self.assertRaises(BridgeError):
                worlds.fork("boss", "ranged")

    def test_state_difference(self):
        r = worlds.compare(
            {"actors": {"boss": {"hp": 50}}}, {"actors": {"boss": {"hp": 42}}}
        )
        self.assertEqual(r["differences"][0]["path"], "actors.boss.hp")
        self.assertEqual(worlds.compare(None, {})["state"], "unknown")


class Client:
    tick = 0
    released = False

    def call(self, op, **args):
        if op == "probe":
            return {
                "alive": True,
                "dimension": "minecraft:overworld",
                "worldPos": [0, 90 - self.tick, 0],
                "onGround": self.tick >= 5,
                "ready": True,
                "target": None,
            }
        if args.get("action") == "clear":
            self.released = True

    def step(self, ticks, continuous):
        self.tick += ticks
        return {"ticks": ticks}


class ConditionTests(unittest.TestCase):
    def test_drive(self):
        spec = {
            "keys": ["forward"],
            "until": {
                "all": [{"grounded": True}, {"region": [[-1, 80, -1], [1, 88, 1]]}]
            },
            "stable": 2,
        }
        validate({"dimension": "minecraft:overworld", "steps": [{"act_until": spec}]})
        b = Client()
        result = perform(b, spec)
        self.assertTrue(result["ok"] and b.released)
        self.assertEqual(result["ticks"], 6)

    def test_missing_is_not_death(self):
        b = Client()
        result = perform(
            b, {"keys": ["attack"], "target": "boss", "until": {"target_dead": True}}
        )
        self.assertEqual(result["reason"], "target_unloaded")
        self.assertTrue(b.released)

    def test_timeout(self):
        b = Client()
        result = perform(b, {"keys": ["jump"], "ticks": 2, "until": {"mounted": True}})
        self.assertEqual(result["reason"], "tick_timeout")
        self.assertTrue(b.released)
        with self.assertRaises(ValueError):
            perform(b, {"until": {"foo": True}})
