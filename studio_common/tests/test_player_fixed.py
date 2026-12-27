"""Exercise both integration workflows through public MCP commands with small, exact fixtures."""

import json
import tempfile
import unittest
from pathlib import Path

import VFXStudio
import WorldStudio
from studio_common import mcp, nbt
from studio_common.project import StudioError, read, save, sha
from WorldStudio.fixed import Volume


class FixedAndPlayer(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()

    def tool(self, tool, **args):
        project = VFXStudio.Project if tool.startswith("vfx") else WorldStudio.Project
        return json.loads(mcp.call(project, self.root, tool, args)["content"][0]["text"])

    def map(self):
        data = bytearray(7 * 6 * 5)

        def put(x, y, z, n):
            data[(z * 7 + x) * 6 + y] = n

        for x in range(7):
            for z in range(5):
                put(x, 0, z, 1)
        # A 3x3x3 shell with a 1-cell sealed interior and one detached block.
        for x in range(1, 4):
            for z in range(1, 4):
                for y in range(1, 4):
                    if (x, y, z) != (2, 2, 2):
                        put(x, y, z, 1)
        put(5, 3, 2, 2)
        return {
            "Format": "mini/1",
            "Size": nbt.typed("int_array", [7, 6, 5]),
            "Palette": ["minecraft:air", "minecraft:stone", "minecraft:oak_log[axis=y]"],
            "Voxels": nbt.typed("byte_array", list(data)),
        }

    def test_fixed_world(self):
        raw = nbt.encode(self.map())
        (self.root / "input.nbt").write_bytes(raw)
        v = Volume(raw)
        self.assertEqual(v.at([2, 3, 0]), "minecraft:oak_log[axis=y]")
        self.assertEqual(v.at([4, 3, 0]), None)
        save(
            self.root / "settings.json",
            {
                "spawn": [3, 1, 0],
                "supports": [[-3, 0, 0]],
                "placement": [-1, 1, 0],
                "portals": {"gate": [2, 2, 0]},
                "clearance": {"test": [[2, 3, 0], [2, 3, 0]]},
            },
        )
        structure = {
            "palette": [{"Name": "minecraft:stone"}, {"Name": "minecraft:air"}],
            "blocks": [
                {"pos": [0, 0, 0], "state": 0},
                {"pos": [1, 0, 0], "state": 1},
                {"pos": [99, 0, 0], "state": 0},
            ],
        }
        (self.root / "hut.nbt").write_bytes(nbt.encode(structure))
        r = self.tool(
            "world_fixed", source="input.nbt", settings="settings.json", structure="hut.nbt", output="bundle"
        )
        self.assertEqual((r["cavities"], r["detached"], r["overlap"], r["outside"]), (1, 1, 2, 1))
        self.assertEqual(r["points"]["spawn"]["status"], "clear")
        self.assertNotEqual(r["points"]["gate"]["status"], "clear")
        self.assertEqual(read(self.root / "bundle/audit.json")["cavities"]["largest"][0]["point"], [-1, 2, 0])
        self.assertEqual((self.root / "bundle/map.nbt").read_bytes(), raw)
        self.assertEqual(read(self.root / "bundle/dimension.json")["sha256"], sha(raw))
        self.assertNotIn("/*VOLUME*/{}", (self.root / "bundle/index.html").read_text("utf8"))

    def test_invalid_maps(self):
        for key, val in (
            ("Voxels", nbt.typed("byte_array", [1])),
            ("Palette", ["minecraft:air"]),
            ("Size", nbt.typed("int_array", [7, 1, 1])),
        ):
            with self.assertRaises(StudioError):
                Volume(nbt.encode({**self.map(), key: val}))
        with self.assertRaises(StudioError):
            self.tool("world_fixed", source="../map.nbt", output="bundle")
        with self.assertRaises(StudioError):
            self.tool("world_fixed", source="bad.json", output="bundle")
        (self.root / "input.nbt").write_bytes(nbt.encode(self.map()))
        save(self.root / "bad.json", {"border": [-1000, 0, 0, 0]})
        with self.assertRaises(StudioError):
            self.tool("world_fixed", source="input.nbt", settings="bad.json", output="bundle")
        self.assertFalse((self.root / "bundle").exists())

    def test_fixed_reopen_with_changed_settings(self):
        raw = nbt.encode(self.map(), compress=False)
        (self.root / "garden.nbt").write_bytes(raw)
        self.tool("world_fixed", source="garden.nbt", output="first")
        settings = read(self.root / "first/settings.json")
        settings["supports"] = [[2, 3, 0]]
        settings["border"] = [-3, -2, 2, 2]
        settings["portals"] = {"gate": [3, 1, 0]}
        settings["looks"][1]["density"] = 0.46
        save(self.root / "changed.json", settings)
        r = self.tool("world_fixed", source="first/map.nbt", settings="changed.json", output="second")
        self.assertEqual(r["map"], sha(raw))
        self.assertEqual(r["points"]["gate"]["status"], "outside")
        self.assertEqual((r["cavities"], r["detached"]), (1, 0))
        self.assertEqual(read(self.root / "second/dimension.json")["settings"], settings)
        with self.assertRaises(FileExistsError):
            self.tool("world_fixed", source="first/map.nbt", output="second")

    def test_embedded_timing(self):
        VFXStudio.Project.example(preset="garden").write(self.root / "king.json")
        r = self.tool(
            "vfx_player",
            source="king.json",
            output="mod",
            options={"sync_track": "shock", "event_ticks": 40, "substeps": 1},
        )
        timing = r["timing"]
        self.assertEqual([timing[k] for k in ("sourceCue", "eventCue", "sourceDuration")], [45, 40, 70])
        self.assertAlmostEqual(timing["markers"][0]["eventTick"], 70 * 40 / 45)
        files = read(self.root / "mod/player.json")["files"]
        self.assertFalse(any(k.endswith("EntitySockets.java") for k in files))
        for k, v in files.items():
            data = (self.root / "mod" / k).read_bytes()
            self.assertEqual(sha(data), v)
            if k.endswith(".java"):
                self.assertNotIn(b"dev.entitystudio", data)
                self.assertNotIn(b"dev.vfxstudio", data)
                self.assertNotIn(b"ParticleEngine.add", data)
        for opts in (
            {"package": "../file"},
            {"package": "studio.class"},
            {"sync_track": "bad"},
            {"event_ticks": 0},
        ):
            with self.assertRaises(StudioError):
                self.tool("vfx_player", source="king.json", output="bad", options=opts)
        self.assertFalse((self.root / "bad").exists())

    def test_entity_adapter_and_full_duration(self):
        VFXStudio.Project.example(preset="garden").write(self.root / "input.json")
        r = self.tool(
            "vfx_player",
            source="input.json",
            output="kit",
            options={"entitystudio": True, "event_ticks": 35, "package": "mod.sample.fx"},
        )
        self.assertEqual(r["timing"]["end"], 35)
        self.assertEqual(r["timing"]["sourceCue"], 70)
        base = self.root / "kit/src/main/java/mod/sample/fx"
        self.assertTrue((base / "EntitySockets.java").is_file())
        self.assertTrue((base / "Ground.java").is_file())
        for path in base.glob("*.java"):
            self.assertTrue(path.read_text("utf8").startswith("package mod.sample.fx;"))
        self.assertIn("untilHit", (base / "EntitySockets.java").read_text("utf8"))
