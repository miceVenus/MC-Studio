"""Small original harbour. python -m examples.journey_lab -o out/harbour"""

import argparse
from pathlib import Path

from blockstudio import Scene, audit_journey
from blockstudio.common import dumps, require, save
from blockstudio.web_io import publish


def harbour():
    s = Scene("demo:tide_gate", (37, 24, 41))

    def mat(key, color, glow=0):
        key = "demo:" + key
        s.data.setdefault("appearance", {})[key] = {"color": color, "glow": glow}
        return key

    dark = mat("blue_stone", "#24475a")
    edge = mat("copper", "#cb784a")
    roof = mat("turquoise", "#228680")
    ivory = mat("shell", "#ffdda0")
    sand = mat("sand", "#b9a787")
    plank = mat("pier", "#98674b")
    light = mat("beacon", "#ffce66", 15)
    cyan = mat("aqua", "#76fff1", 13)
    s.box((0, 0, 0), (36, 1, 40), sand)
    s.box((0, 2, 0), (36, 11, 40), "minecraft:water", uid="sea")
    s.box((14, 10, 32), (22, 11, 40), plank, uid="pier")
    for x in (14, 22):
        s.box((x, 12, 32), (x, 12, 40), dark)
        for z in (32, 36, 40):
            s.box((x, 12, z), (x, 14, z), edge)
            s.block((x, 15, z), light)
    for side in (-1, 1):
        for j, z in enumerate((10, 18, 26, 34)):
            x = 18 + side * (12 + j % 2)
            s.box((x - 3, 2, z - 3), (x + 3, 12, z + 3), dark)
            s.box((x - 2, 13, z - 2), (x + 2, 15 + j % 2, z + 2), ivory)
            for h in range(3):
                r = 3 - h
                s.box((x - r, 16 + h + j % 2, z - r), (x + r, 16 + h + j % 2, z + r), roof if h else edge)
            for k in (-1, 1):
                s.block((x - 2 * side, 14, z + k), light)
        x = 18 + side * 5
        for z in (15, 24):
            s.box((x - 1, 2, z - 1), (x + 1, 13, z + 1), dark)
            s.box((x, 14, z), (x, 19, z), ivory)
            for y in (14, 18):
                s.box((x - 1, y, z - 1), (x + 1, y, z + 1), edge)
            s.block((x, 16, z + 1), light)
            s.block((x, 20, z), roof)
            s.block((x, 21, z), light)
        for z in range(3, 15, 3):
            s.box((18 + 3 * side, 2, z), (18 + 3 * side, 4, z), dark)
            s.block((18 + 3 * side, 5, z), cyan)
    s.box((12, 19, 14), (24, 19, 16), roof)
    s.box((14, 20, 14), (22, 20, 16), edge)
    s.box((16, 21, 14), (20, 21, 16), roof)
    s.box((18, 16, 15), (18, 18, 15), edge)
    s.box((17, 15, 14), (19, 16, 16), light, uid="signal")
    s.box((0, 7, 12), (36, 11, 12), dark, uid="shelf")
    for x in (16, 20):
        s.box((x, 6, 13), (x, 10, 13), edge)
        for y in (6, 8, 10):
            s.block((x, y, 14), cyan)
    for x in (17, 19):
        s.block((x, 7, 13), cyan)
    for x in (14, 22):
        s.box((x, 2, 7), (x, 7, 7), roof)
        s.box((x, 2, 6), (x, 7, 6), edge)
    s.box((14, 7, 6), (22, 7, 7), edge)
    s.box((17, 7, 7), (19, 7, 7), cyan, uid="arch")
    s.box((15, 2, 1), (21, 2, 3), dark)
    s.block((18, 3, 1), light, uid="altar")
    return s


def route(shots=8):
    return {
        "format": "blockstudio.journey/1",
        "id": "harbour",
        "space": "world",
        "from": [18, 12, 38],
        "to": [18, 3, 3],
        "start_mode": "walk",
        "goal_mode": "dive",
        "itinerary": ["walk", "boat", "dive"],
        "modes": {
            "walk": {"engine": "tiles"},
            "boat": {"surface_y": 12, "draft": 1, "turn_steps": 2},
            "dive": {"type": "swim", "surface_y": 12, "max_depth": 10, "air": 40},
        },
        "flags": ["ticket", "suit"],
        "transfers": [
            {
                "id": "pier",
                "from": "walk",
                "to": "boat",
                "at": [18, 12, 32],
                "exit": [18, 12, 30],
                "action": "board",
                "requires": ["ticket"],
            },
            {
                "id": "bell",
                "from": "boat",
                "to": "dive",
                "at": [18, 12, 15],
                "exit": [18, 10, 14],
                "action": "dive",
                "requires": ["suit"],
            },
        ],
        "guidance": {
            "shots": shots,
            "every": 3,
            "max_blind": 16,
            "water_range": 18,
            "landmarks": [
                {
                    "id": "signal",
                    "points": [[17, 15, 16], [18, 15, 16], [19, 15, 16]],
                    "start": 0,
                    "end": 20,
                    "size": 3,
                    "required": True,
                    "group": "",
                },
                {
                    "id": "side_light",
                    "at": [23, 16, 25],
                    "start": 0,
                    "end": 16,
                    "role": "competitor",
                    "size": 2,
                },
                {"id": "descent", "points": [[17, 7, 13], [19, 7, 13]], "start": 21, "end": 28},
                {"id": "arch", "at": [18, 7, 7], "start": 30, "end": 34, "size": 2, "required": True},
                {"id": "altar", "at": [18, 3, 1], "start": 32, "required": True},
            ],
        },
    }


def run(output, shots=8):
    with publish(output) as path:
        s = harbour()
        save(path / "harbour.json", s.data)
        spec = route(shots)
        save(path / "route.json", spec)
        report = audit_journey(s.compile(), spec, output=path / "review")
        require(report["reachable"], "Harbour route disconnected")
        return {
            "passed": report["passed"],
            "steps": report["steps"],
            "legs": report["legs"],
            "failures": report["guidance"]["failures"],
            "viewer": str(Path(output) / "review/index.html"),
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-o", "--out", type=Path, required=True)
    parser.add_argument("--shots", type=int, default=8)
    args = parser.parse_args()
    print(dumps(run(args.out, args.shots)))
