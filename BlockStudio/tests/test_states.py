import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

from blockstudio import Level, PackedMap, Scene, StudioError
from blockstudio.states import audit_states

STONE = "minecraft:stone"
AIR = "minecraft:air"


def bridge():
    vox = bytearray(9 * 4 * 4)
    for x in range(9):
        for z in (0, 3):
            vox[(z * 9 + x) * 4] = 1
    return PackedMap([9, 4, 4], [AIR, STONE], vox, origin=[-4, 32, 2])


def suite():
    return {
        "space": "world",
        "engine": "tiles",
        "states": [
            {"id": "intact"},
            {"id": "broken", "patches": [{"at": [0, 32, 2], "block": AIR}]},
            {
                "id": "player",
                "compare_to": "broken",
                "patches": [{"at": [0, 32, 2], "block": "minecraft:gold_block"}],
            },
        ],
        "routes": [
            {
                "id": "cross",
                "from": [-4, 33, 2],
                "to": [4, 33, 2],
                "expect": {"*": "open", "broken": "closed"},
                "permission": "boss flag <defeated>",
            },
            {"id": "backup", "from": [-4, 33, 5], "to": [4, 33, 5]},
        ],
    }


class States(unittest.TestCase):
    def test_immutable_snapshots_and_matrix(self):
        base = bridge()
        copy = bytes(base.voxels)
        spec = suite()
        untouched = deepcopy(spec)
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "states"
            r = audit_states(base, spec, output=out)
            self.assertIn("&lt;defeated&gt;", (out / "index.html").read_text(encoding="utf8"))
            self.assertTrue((out / "state-2.html").is_file())
        self.assertTrue(r["passed"])
        self.assertFalse(r["permissions_evaluated"])
        self.assertEqual([s["routes"][0]["result"] for s in r["states"]], ["open", "closed", "open"])
        self.assertEqual([s["routes"][1]["steps"] for s in r["states"]], [8] * 3)
        change = r["states"][1]["routes"][0]["change"]
        self.assertEqual(change["first_break"]["reason"], "no_support")
        self.assertEqual(change["first_break"]["world"], [0, 32, 2])
        self.assertEqual(r["states"][2]["routes"][0]["change"]["state"], "restored")
        self.assertEqual(r, audit_states(base, spec, output=None) | {"files": r["files"]})
        self.assertEqual(base.voxels, copy)
        self.assertEqual(spec, untouched)

    def test_layer_switch_and_conditional_patch(self):
        layer = Scene("qa:hole", (1, 1, 1)).block((0, 0, 0), AIR)
        level = Level("qa:level", base=bridge()).layer(
            "gap", "terrain", layer, (0, 32, 2), space="world", enabled=False
        )
        view = level.compile()
        spec = suite()
        spec["states"][1] = {"id": "broken", "layers": {"gap": True}}
        spec["states"][2]["patches"][0].update(if_block=AIR, block=AIR)
        spec["engine"] = "collision"
        r = audit_states(view, spec)
        self.assertTrue(r["passed"])
        self.assertEqual(r["states"][2]["skipped"], 1)
        self.assertFalse(view.source["layers"][0]["enabled"])
        self.assertEqual(r["states"][1]["routes"][0]["change"]["first_break"]["group"], "gap")

    def test_uncertain_and_observe(self):
        spec = suite()
        spec["routes"][0].update(limit=1, expect="closed")
        spec["routes"][1].update(limit=1, expect="record")
        r = audit_states(bridge(), spec)
        self.assertEqual(r["failures"], 3)
        self.assertEqual(r["states"][0]["routes"][0]["result"], "inconclusive")
        spec = suite()
        spec["routes"][0].update(expect="closed")
        spec["states"][1]["patches"][0]["at"] = [-4, 32, 2]
        r = audit_states(bridge(), spec)
        self.assertEqual(r["failures"], 3)
        self.assertEqual(r["states"][1]["routes"][0]["result"], "invalid")

    def test_errors_and_obstruction(self):
        spec = suite()
        spec["states"][1]["patches"] = [{"at": [0, 34, 2], "block": STONE}]
        r = audit_states(bridge(), spec)
        point = r["states"][1]["routes"][0]["change"]["first_break"]
        self.assertEqual((point["reason"], point["world"]), ("obstructed", [0, 34, 2]))
        for state in (
            {"compare_to": "player"},
            {"layers": {"deck": True}},
            {"patches": [{"at": [0, 99, 2], "block": AIR}]},
        ):
            spec["states"][1] = {"id": "broken", **state}
            with self.assertRaises(StudioError) as err:
                audit_states(bridge(), spec)
            self.assertEqual(err.exception.details["state_id"], "broken")
