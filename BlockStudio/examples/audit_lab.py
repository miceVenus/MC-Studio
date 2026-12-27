"""No game assets required. Run python -m examples.audit_lab -o out/audit-lab."""

import argparse
from pathlib import Path

from blockstudio import Level, PackedMap, Scene, audit_integrity, audit_states, inspect_structure, nbt
from blockstudio.common import dumps, require, save
from blockstudio.web_io import publish

STONE = "minecraft:stone"
AIR = "minecraft:air"


def level(path):
    size = (64, 20, 48)
    data = bytearray(64 * 20 * 48)
    for z in range(48):
        for x in range(64):
            # Two distinct crossings. No connection between them.
            height = 6 if x < 10 or x >= 54 else 1
            for y in range(height):
                data[(64 * z + x) * 20 + y] = 1
    PackedMap(size, [AIR, STONE], data, origin=(-32, 58, -24), id="demo:banks").save(path / "banks.nbt")
    deck = Scene("demo:bridge", size)
    for i, z in enumerate([14, 34]):
        deck.box((9, 5, z), (54, 5, z + 2), "minecraft:spruce_planks", uid=f"span{i}")
    deck.box((24, 13, 21), (32, 14, 25), STONE, uid="island")
    deck.box((18, 11, 7), (20, 12, 7), STONE, uid="loose")
    deck.block((41, 9, 19), "minecraft:gravel", uid="gravel")
    deck.block((15, 6, 13), "minecraft:fern", uid="fern")
    deck.block((46, 6, 35), "minecraft:barrel", uid="cache")
    deck.block((46, 7, 35), STONE, uid="lid")
    gap = Scene("demo:gap", (1, 1, 3)).box((0, 0, 0), (0, 0, 2), AIR, uid="gap")
    plan = Level("demo:check", base="banks.nbt").layer("deck", "structure", deck)
    plan.layer("collapse", "structure", gap, (32, 5, 14), enabled=False)
    plan.save(path / "map.json")
    checks = {
        "format": "blockstudio.integrity/1",
        "anchors": [[-4, 71, -1]],
        "ignore": ["minecraft:fern", "minecraft:gravel"],
        "rules": [
            {
                "id": "plants",
                "match": ["minecraft:fern"],
                "accept": ["minecraft:dirt", "minecraft:grass_block"],
            },
            {"id": "gravity", "match": ["minecraft:gravel", "minecraft:sand"]},
            {"id": "cache", "match": ["minecraft:barrel"], "clearance": 1},
        ],
    }
    states = {
        "format": "blockstudio.states/1",
        "space": "world",
        "engine": "tiles",
        "states": [
            {"id": "intact"},
            {"id": "broken", "layers": {"collapse": True}},
            {
                "id": "player",
                "layers": {"collapse": True},
                "compare_to": "broken",
                "patches": [{"at": [0, 63, -9], "if_block": AIR, "block": STONE}],
            },
        ],
        "routes": [
            {
                "id": "bridge",
                "from": [-24, 64, -9],
                "to": [24, 64, -9],
                "bounds": [-28, 62, -12, 28, 67, -6],
                "expect": {"*": "open", "broken": "closed"},
                "permission": "gate permission tracked separately",
            },
            {"id": "backup", "from": [-24, 64, 10], "to": [24, 64, 10], "bounds": [-28, 62, 9, 28, 67, 13]},
        ],
    }
    save(path / "integrity.json", checks)
    save(path / "states.json", states)
    return plan.compile(base_dir=path), checks, states


def pack(path):
    save(
        path / "data/demo/worldgen/structure/gate.json",
        {"type": "minecraft:jigsaw", "start_pool": "lab:entry"},
    )
    for i, piece in enumerate(("entry", "hall")):
        save(
            path / f"data/lab/worldgen/template_pool/{piece}.json",
            {
                "fallback": "minecraft:empty",
                "elements": [
                    {
                        "weight": 1,
                        "element": {
                            "element_type": "minecraft:single_pool_element",
                            "location": "lab:" + piece,
                        },
                    }
                ],
            },
        )
        port = (
            {"target": "lab:door", "pool": "lab:hall"}
            if not i
            else {"name": "lab:door", "pool": "minecraft:empty"}
        )
        save(
            path / f"data/lab/structure/{piece}.nbt",
            nbt.encode(
                {
                    "DataVersion": 3955,
                    "size": [4, 3, 3],
                    "palette": [
                        {
                            "Name": "minecraft:jigsaw",
                            "Properties": {"orientation": "west_up" if i else "east_up"},
                        },
                        {"Name": "minecraft:spawner" if i else "lab:gate_trap_stone"},
                    ],
                    "blocks": [
                        {"pos": [0 if i else 3, 1, 1], "state": 0, "nbt": port},
                        {
                            "pos": [1, 1, 1],
                            "state": 1,
                            "nbt": {"SpawnData": {"entity": {"id": "lab:keeper"}}} if i else {},
                        },
                    ],
                }
            ),
        )


def run(output):
    with publish(output) as path:
        scene, checks, states = level(path)
        pack(path / "pack")
        support = audit_integrity(scene, checks, output=path / "integrity")
        matrix = audit_states(scene, states, output=path / "states")
        structure = inspect_structure(path / "pack", "demo:gate", output=path / "structure")
        require(
            support["counts"] == {"floating": 1, "unsupported": 2, "clearance": 1}, "Unexpected issue count"
        )
        require(matrix["passed"] and matrix["checks"] == 6, "Route matrix failed")
        require(
            len(structure["connections"]) == 1 and structure["counts"]["spawner"] == 1, "Missing connection"
        )
        return {
            "output": str(output),
            "intentional_issues": support["counts"],
            "passed_routes": matrix["checks"],
            "links": 1,
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-o", "--out", type=Path, required=True)
    print(dumps(run(parser.parse_args().out)))
