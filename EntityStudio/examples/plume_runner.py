"""An original feathered biped for inspecting gaze, turns and two-link legs, outside the main catalog."""

from __future__ import annotations

import json
import sys
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from entitystudio.author import Rig, arc, material
from entitystudio.motion import Motion
from entitystudio.preview import export
from entitystudio.workspace import starter


def make():
    basic = starter("plume_runner")
    basic["body"].update(width=1.15, height=2.1, eye=1.8)
    palette = {
        k: material(color, pattern)
        for k, color, pattern in (
            ("jade", "#239485", "shell"),
            ("reef", "#145761", "shell"),
            ("ink", "#122636", "solid"),
            ("lime", "#a0d666", "stripe"),
            ("sand", "#f6d58c", "bone"),
            ("tangerine", "#fc8039", "stripe"),
            ("amber", "#ffcb4b", "eye"),
            ("bone", "#fff3c7", "bone"),
        )
    }
    rig = Rig(
        basic["id"],
        {"zh_cn": "翠羽疾行龙", "en_us": "Plume Runner"},
        basic["body"],
        basic["behavior"],
        basic["attack"],
        basic["spawn"],
        [],
        palette,
    )
    body = rig.bone("hips", pivot=[0, 16, 0])
    body.box("reef", [0, 1, -2], [11, 9, 13]).box("jade", [0, 3, -2], [10, 7, 12]).box(
        "sand", [0, -2, 0], [8, 4, 11]
    )
    chest = rig.bone("chest", "hips", [0, 1, 4])
    chest.box("jade", [0, 2, 2], [12, 9, 11]).box("sand", [0, -1, 4], [9, 6, 9]).box(
        "reef", [0, 6, 1], [9, 2, 10]
    )
    for i in range(4):
        chest.box("lime", [0, 7 - i * 0.3, 5 - i * 2.5], [3, 2, 1])
    neck = rig.bone("neck_a", "chest", [0, 4, 5], [-24, 0, 0])
    neck.box("reef", [0, 2, 2], [8, 8, 7]).box("sand", [0, 1, 4], [6, 6, 5])
    rig.bone("neck_b", "neck_a", [0, 4, 3], [15, 0, 0]).box(
        "jade", [0, 2, 2], [7, 7, 7]
    ).box("sand", [0, 1, 5], [5, 6, 4])
    head = rig.bone("head", "neck_b", [0, 3, 4], [9, 0, 0])
    head.box("jade", [0, 1, 2], [10, 8, 10]).box("reef", [0, 1, 8], [8, 4, 6]).box(
        "ink", [0, 0, 11], [7, 2, 2]
    )
    head.box("lime", [0, 4, 4], [7, 2, 6]).box("tangerine", [0, 6, -1], [3, 5, 6])
    head.box("tangerine", [0, 8, -5], [2, 3, 5]).box("sand", [0, 9, -7], [1, 2, 4])
    rig.bone("jaw", "head", [0, -2, 4]).box("sand", [0, 0, 3], [8, 2, 8])
    legs = []
    for side, s in [("left", 1), ("right", -1)]:
        head.box("ink", [s * 5, 1, 3], [1, 4, 5]).box(
            "amber", [s * 5.6, 1, 3], [1, 3, 3]
        )
        head.box("ink", [s * 6.15, 1, 3.5], [1, 2, 1]).box(
            "lime", [s * 5, 3.5, 3], [2, 1, 6]
        )
        head.box("ink", [s * 2.6, 3, 9], [1, 1, 2]).box(
            "tangerine", [s * 4, 2, -4], [3, 4, 6]
        )
        for z in (5, 7, 9):
            head.box("bone", [s * 3.25, -1.4, z], [1, 2, 1])
        chest.box("lime", [s * 5.8, 4, 3], [1, 2, 6])
        shoulder = rig.bone("wing_" + side, "chest", [s * 5, 3, 4])
        shoulder.box("reef", [s * 1, -1, -1], [4, 5, 8])
        for j in range(4):
            shoulder.box(
                ("lime", "jade", "tangerine", "sand")[j],
                [s * (2 + j * 0.66), -2 - j * 0.7, -4 - j],
                [2, 2, 9 + j],
            )
        leg = "thigh_" + side
        legs.append(leg)
        rig.bone(leg, "hips", [s * 5, 0, 0]).box("jade", [0, -3, 1], [6, 9, 8]).box(
            "reef", [0, -6, 3], [5, 6, 6]
        )
        shin = rig.bone("shin_" + side, leg, [0, -8, 4])
        shin.box("tangerine", [0, -1, -1], [4, 4, 4]).box(
            "sand", [0, -4, -3], [3, 6, 3]
        )
        foot = rig.bone("foot_" + side, "shin_" + side, [0, -7, -4])
        foot.box("tangerine", [0, 0.5, 1], [4, 3, 5])
        for x in (-1.5, 0, 1.5):
            foot.box("ink", [x, 0, 4 if x == 0 else 3], [1, 2, 5])
    chain = []
    for i in range(6):
        name = f"tail_{i + 1}"
        parent = chain[-1] if chain else "hips"
        chain.append(name)
        b = rig.bone(
            name,
            parent,
            [0, 3, -7] if i == 0 else [0, 0, -5],
            [-6 if i < 2 else 4, 0, 0],
        )
        size = 8 - i
        b.box("jade" if i % 2 == 0 else "reef", [0, 0, -2.5], [size, size, 6])
        b.box("lime" if i < 4 else "tangerine", [0, size * 0.5, -3], [2, 2, 4])
        if i == 5:
            b.box("sand", [0, 0, -6], [2, 2, 4])
    rig.socket("snout", "head", [0, 0, 12])
    rig.socket("tail_tip", chain[-1], [0, 0, -8])
    for name in ("idle", "walk"):
        rig.clip(name, 40, True)["hips"] = [arc(0), arc(40)]
    attack = rig.clip("strike", 24)
    attack["jaw"] = [arc(0), arc(8, 25), arc(12), arc(24)]
    attack["neck_a"] = [arc(0), arc(7, -12), arc(12, 28), arc(24)]
    base = {
        "initial": "roam",
        "states": {"roam": [{"clip": "idle"}], "bite": [{"clip": "strike"}]},
        "transitions": [
            {"from": "roam", "on": "attack", "to": "bite", "fade": 3},
            {"from": "bite", "on": "recover", "to": "roam", "fade": 4},
        ],
        "preview": {
            "length": 160,
            "yaw": 0,
            "pitch": 0,
            "events": [
                {"tick": 122, "trigger": "attack"},
                {"tick": 146, "trigger": "recover"},
            ],
        },
    }
    m = Motion(base=base)
    m.breathe(["chest"], amplitude=0.65, period=52).tail(
        chain, amplitude=6, period=48, delay=3
    )
    m.look_at(["neck_a", "neck_b", "head"], weights=[0.2, 0.3, 0.5])
    m.gait(legs, stride=2.6, amplitude=23, lift=26).foot_ik(legs, max_step=6)
    for sign, side in ((1, "left"), (-1, "right")):
        m.flap(["wing_" + side], amplitude=sign * 9, period=28)
    for t, speed, turn, yaw, pitch, level in (
        (0, 0, 0, 0, 0, 0),
        (20, 0, 0, 48, -10, 0),
        (42, 4, 0, 12, 0, 0),
        (64, 4, 5, -44, 12, 0),
        (77, 3, 0, -15, 0, 0),
        (94, 0, 0, 0, 20, 0),
        (105, 0, 0, 30, 24, 4),
        (118, 0, 0, 0, 4, 4),
        (145, 0, 0, 0, 0, 0),
        (160, 0, 0, 0, 0, 0),
    ):
        m.sample(
            t,
            ground_speed=speed,
            yaw_speed=turn,
            head_y_rotation=yaw,
            head_x_rotation=pitch,
            ground={"foot_left": level},
        )
    return rig, m.document()


if __name__ == "__main__":
    folder = Path(__file__).resolve().parents[1] / "out/plume_runner"
    rig, doc = make()
    rig.save(folder / "plume_runner.json")
    (folder / "motion.json").write_text(
        json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf8"
    )
    print(export(rig.source, folder, motion=doc)["preview"])
