import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from blockstudio import StudioError, inspect_structure, nbt, request
from blockstudio.common import save
from blockstudio.mcp import Workspace


def template(entries):
    return nbt.encode(
        {
            "DataVersion": 3120,
            "size": [8, 8, 8],
            "palette": [{"Name": ident} for ident, _, _ in entries],
            "blocks": [{"state": i, "pos": p, "nbt": n} for i, (_, p, n) in enumerate(entries)],
        }
    )


def make_pack(path):
    first = template(
        [
            ("minecraft:jigsaw", [0, 1, 0], {"name": "qa:door", "target": "qa:door", "pool": "qa:side"}),
            ("qa:altar_trap_ice", [1, 2, 3], {}),
        ]
    )
    second = template(
        [
            ("minecraft:jigsaw", [0, 0, 0], {"name": "qa:door", "target": "qa:door", "pool": "qa:start"}),
            ("minecraft:structure_block", [3, 3, 3], {"mode": "DATA", "metadata": "bonus"}),
            ("minecraft:spawner", [3, 5, 2], {"SpawnData": {"entity": {"id": "qa:moth"}}}),
            ("qa:danger", [2, 1, 1], {}),
        ]
    )

    def pool(loc):
        child = {"element_type": "minecraft:legacy_single_pool_element", "location": loc}
        return json.dumps(
            {
                "fallback": "minecraft:empty",
                "elements": [
                    {
                        "weight": 3,
                        "element": {
                            "element_type": "minecraft:list_pool_element",
                            "elements": [child, child],
                        },
                    }
                ],
            }
        )

    with zipfile.ZipFile(path, "w") as jar:
        jar.writestr(
            "data/addon/worldgen/structure/ruin.json",
            json.dumps({"type": "addon:custom", "start_pool": "qa:start"}),
        )
        jar.writestr("data/qa/worldgen/template_pool/start.json", pool("qa:entrance"))
        jar.writestr("data/qa/worldgen/template_pool/side.json", pool("qa:room"))
        jar.writestr("data/qa/structures/entrance.nbt", first)
        jar.writestr("data/qa/structure/room.nbt", second)
        jar.writestr("data/qa/structure/unrelated.nbt", first)


class Structures(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.jar = self.root / "temple.jar"
        make_pack(self.jar)

    def test_across_namespaces_cycles_and_repeat_references(self):
        before = self.jar.read_bytes()
        spec = {"match": {"hazard": ["qa:danger"]}}
        r = inspect_structure(
            self.jar, "data/addon/worldgen/structure/ruin.json", spec, output=self.root / "out"
        )
        self.assertEqual(
            r["counts"], {"jigsaw": 2, "trap": 1, "structure_block": 1, "spawner": 1, "hazard": 1}
        )
        self.assertEqual([m["id"] for m in r["templates"]], ["qa:entrance", "qa:room"])
        self.assertEqual(r["templates"][0]["data_version"], 3120)
        self.assertTrue(r["inventory_complete"])
        self.assertFalse(r["simulated"])
        self.assertEqual(r["unresolved"][0]["reason"], "custom_structure_type")
        self.assertEqual(len(r["connections"]), 2)
        (spawn,) = [b for b in r["blocks"] if "spawner" in b["kinds"]]
        self.assertEqual((spawn["local"], spawn["entity"]), ([3, 5, 2], "qa:moth"))
        self.assertEqual(before, self.jar.read_bytes())
        self.assertEqual(r["revision"], inspect_structure(self.jar, "addon:ruin", spec)["revision"])

    def test_overrides_fallback_missing_link_and_unknown_type(self):
        patch = self.root / "overlay"
        save(
            patch / "data/qa/worldgen/template_pool/side.json",
            {
                "fallback": "qa:side",
                "elements": [
                    {"weight": 1, "element": {"element_type": "qa:tree"}},
                    {"weight": 2, "element": {"location": "qa:missing"}},
                ],
            },
        )
        r = inspect_structure([self.jar, patch], "addon:ruin")
        self.assertFalse(r["inventory_complete"])
        self.assertEqual(
            {u["reason"] for u in r["unresolved"]},
            {"unsupported_element", "custom_structure_type", "missing_template", "missing_target"},
        )
        save(patch / "data/qa/worldgen/template_pool/side.json", {"fallback": "qa:other", "elements": []})
        save(
            patch / "data/qa/worldgen/template_pool/other.json",
            {"elements": [{"element": {"location": "qa:room"}}]},
        )
        r = inspect_structure([self.jar, patch], "addon:ruin")
        self.assertTrue(r["connections"][0]["fallback"])
        self.assertTrue(r["inventory_complete"])
        self.assertEqual(r["pools"][1]["source"]["pack"], 1)
        with self.assertRaises(StudioError):
            inspect_structure(self.jar, "qa:../escape")

    def test_paged_cli_and_mcp(self):
        found = request(
            {
                "command": "structure",
                "args": ["addon:ruin", str(self.jar)],
                "options": {"rules": "-", "kind": "hazard"},
                "stdin": {"match": {"hazard": ["qa:danger"]}},
            }
        )
        self.assertEqual(found["blocks"][0]["local"], [2, 1, 1])
        r = request(
            {"command": "structure", "args": ["addon:ruin", str(self.jar)], "options": {"kind": "spawner"}}
        )
        self.assertEqual(r["page"]["total"], 1)
        w = Workspace(self.root)
        r = w.call(
            "inspect_structure",
            {
                "file": "temple.jar",
                "structure": "addon:ruin",
                "section": "connections",
                "limit": 1,
                "offset": 1,
            },
        )
        self.assertEqual(r["page"]["total"], 2)
        self.assertEqual(r["connections"][0]["to"]["template"], "qa:entrance")
        with self.assertRaises(StudioError):
            w.call(
                "inspect_structure",
                {"file": "temple.jar", "structure": "addon:ruin", "overlays": ["../else"]},
            )
