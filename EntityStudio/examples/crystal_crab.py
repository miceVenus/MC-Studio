"""Build the starting reef crab. Pass an explicit file to avoid overwriting edited source."""

import argparse
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import itertools

from entitystudio.author import Rig, arc, frame, material
from entitystudio.pose import interpolate, rotation


def anchor_legs(rig):
    """Bake a two-link IK pass. The knee bends outward, the support feet stay planted."""
    upper, lower = 16, 22
    for side, s in (("right", -1), ("left", 1)):
        for j in range(4):
            k = j - 1.5
            yaw0 = math.radians(-s * k * 17)
            hip = [s * 17, -5, k * 8]
            anchor = [hip[0] + s * 26.25 * math.cos(yaw0), 0.72, hip[2] - s * 26.25 * math.sin(yaw0)]
            for name, clip in rig.source["clips"].items():
                tracks = clip["tracks"]
                rows = [[], [], []]
                for t in range(clip["length"] + 1):
                    pose = interpolate(tracks["shell"], t)
                    axes = rotation(pose[3:])
                    step = (t / 20 + 0.5 * ((j + (s > 0)) % 2)) % 1
                    lift = 4.4 * max(0, math.sin(2 * math.pi * step)) if name == "walk" else 0
                    slide = -5.8 * math.cos(2 * math.pi * step) if name == "walk" else 0
                    x, y, z = anchor
                    rel = [x - pose[0], y + lift - 20 - pose[1], z + slide - pose[2]]
                    dx, dy, dz = [sum(a * b for a, b in zip(rel, v)) - base for v, base in zip(axes, hip)]
                    yaw = math.atan2(-s * dz, s * dx)
                    radial = math.hypot(dx, dz)
                    length = math.hypot(radial, dy)
                    assert abs(upper - lower) < length < upper + lower
                    shoulder = math.atan2(dy, radial) + math.acos(
                        (upper**2 + length**2 - lower**2) / (2 * upper * length)
                    )
                    bend = math.acos((length**2 - upper**2 - lower**2) / (2 * upper * lower))
                    angles = [(0, yaw, 0), (0, 0, s * shoulder), (0, 0, s * (math.pi / 2 - bend))]
                    for row, angles_rad in zip(rows, angles):
                        row.append(arc(t, *(round(math.degrees(f), 4) for f in angles_rad)))
                for part, row in zip(("hip", "leg", "foot"), rows):
                    tracks[f"{part}_{side}_{j}"] = row
    for bone in rig.source["bones"]:
        n = bone["name"]
        if n.startswith(("leg_", "hip_", "foot_")):
            base = rig.source["clips"]["idle"]["tracks"][n][0][4:]
            bone["rotate"] = base
            for clip in rig.source["clips"].values():
                for key in clip["tracks"][n]:
                    key[4:] = [round(a - b, 4) for a, b in zip(key[4:], base)]


def bind_combat(rig):
    rig.socket("crystal_core", "spire_0", (0, 14, 0), (0, 0, 0))
    rig.socket("mouth", "mask", (0, -3, 4))
    rig.socket("right_claw_tip", "claw_right", (0, 2, 22))
    rig.socket("left_claw_tip", "claw_left", (0, 2, 22))
    rig.socket("right_palm", "claw_right", (0, 0, 7))
    rig.socket("impact_origin", "claw_right", (0, -7.9, 15))
    rig.socket("shell_center", "shell")
    rig.socket("crown", "spire_0", (0, 27, 0), (-90, 0, 0))
    rig.volume("carapace", "hurt", "box", "shell_center", size=[43, 24, 34])
    rig.volume("weak_point", "weak", "sphere", "crystal_core", radius=7.5)
    rig.volume("spray_axis", "projectile", "ray", "mouth", length=50)
    rig.volume(
        "crushing_claw", "attack", "box", "right_palm", size=[18, 18, 30], clip="slam", start=13, end=20
    )
    rig.volume(
        "claw_sweep",
        "guide",
        "sweep",
        "right_claw_tip",
        radius=6.5,
        clip="slam",
        start=9,
        end=21,
        history=5,
        samples=4,
    )
    rig.volume(
        "landing",
        "attack",
        "cylinder",
        "$aim",
        radius=29.6,
        height=76.8,
        useAttackRadius=True,
        clip="slam",
        start=16,
        end=16,
    )
    rig.volume(
        "dive",
        "attack",
        "sweep",
        "right_claw_tip",
        radius=15,
        clip="tidal_crush",
        start=20,
        end=24,
        history=4,
        samples=5,
    )
    # A second, manually callable move. Reuse poses without modifying the original animation.
    crush = rig.clip("tidal_crush", 40)
    knots = [(0, 0), (8, 6), (16, 11), (20, 13), (24, 16), (28, 18), (40, 36)]
    for bone, frames in rig.source["clips"]["slam"]["tracks"].items():
        baked = []
        for t in range(41):
            (a, p), (b, q) = next((x, y) for x, y in itertools.pairwise(knots) if x[0] <= t <= y[0])
            pose = interpolate(frames, p + (q - p) * (t - a) / (b - a))
            baked.append([t, *[round(value, 5) for value in pose]])
        crush[bone] = baked
    for clip, times in (("slam", (0, 0, 0, 16, 16, 36)), ("tidal_crush", (0, 8, 16, 24, 28, 40))):
        for i, (op, t) in enumerate(
            zip(("start", "lock", "warning", "damage", "knockback", "end"), times, strict=True)
        ):
            shape = {"volume": "dive"} if clip == "tidal_crush" and op in ("warning", "damage") else {}
            rig.cue(clip, t, "combat", op, **shape)
            # Names only. An external effects consumer owns all art and playback.
            signal = ("gather", "charge", "warn", "impact", "debris", "clear")[i]
            socket = ("crystal_core", "right_palm", "$aim", "impact_origin", "right_claw_tip", "$root")[i]
            rig.cue(clip, t, "fx", "reef/" + signal, name="fx_" + signal, socket=socket)
            if op == "damage":
                rig.cue(clip, t, "sound", "reef/strike", name="sound_strike", socket="impact_origin")


def create():
    rig = Rig(
        "entitystudio:crystal_crab",
        {"zh_cn": "水晶螃蟹", "en_us": "Crystal Crab"},
        {
            "width": 3.15,
            "height": 3.55,
            "eye": 2.04,
            "health": 64,
            "armor": 6,
            "speed": 0.235,
            "range": 26,
            "knockback": 0.68,
            "xp": 8,
        },
        {"temper": "retaliate", "wander": True, "look": True},
        {
            "clip": "slam",
            "hit": 16,
            "cooldown": 46,
            "radius": 1.85,
            "reach": 3.65,
            "vertical": 2.4,
            "damage": 8,
            "knockback": 0.55,
            "lineOfSight": True,
        },
        {
            "biomes": ["minecraft:beach", "minecraft:snowy_beach"],
            "surface": ["minecraft:sand", "minecraft:red_sand"],
            "from": 13000,
            "to": 22999,
            "weight": 3,
            "minimum": 1,
            "maximum": 1,
            "altar": {
                "center": "minecraft:chiseled_sandstone",
                "arms": "minecraft:prismarine_bricks",
                "offer": "minecraft:amethyst_shard",
            },
        },
        [
            {"item": "minecraft:prismarine_crystals", "min": 1, "max": 3},
            {"item": "minecraft:amethyst_shard", "min": 1, "max": 2},
        ],
        {
            "abyss": material("#10223d", "shell"),
            "joint": material("#253853", "metal"),
            "under": material("#722f32", "shell"),
            "coral": material("#d75b39", "shell"),
            "flame": material("#fc9250", "shell"),
            "gold": material("#eda64d", "metal"),
            "bronze": material("#a05e33", "metal"),
            "ivory": material("#ffedb3", "bone"),
            "reef": material("#117479", "shell"),
            "jade": material("#28aaa0", "shell"),
            "tide": material("#55cfb3", "stripe"),
            "mineral": material("#19799a", "gem"),
            "glacier": material("#30dcd7", "gem", 0.48),
            "frost": material("#a2fff1", "gem", 0.75),
            "amber": material("#ffbe48", "eye", 0.81),
            "spark": material("#fff0ad", "eye", 0.94),
            "rune": material("#47f9e2", "eye", 0.88),
            "pupil": material("#08162c"),
        },
    )
    shell = rig.bone("shell", pivot=[0, 20, 0])
    # Broad stepped carapace with a bright seam and narrow luminous ports.
    shell.box("joint", [0, -4.35, 0], [36, 11, 27]).box("under", [0, -2, 2], [39, 7, 29])
    shell.box("abyss", [0, 1, 0], [44, 7, 34]).box("bronze", [0, 2, 0], [47, 3, 37])
    shell.box("gold", [0, 3, 0], [48, 2, 38]).box("reef", [0, 6, 0], [46, 5, 36])
    shell.box("jade", [0, 9, -1], [43, 4, 32]).box("tide", [0, 11, -1], [38, 2, 28])
    shell.box("reef", [0, 12, -2], [32, 2, 23]).box("abyss", [0, 13, -2], [28, 2, 20])
    for s in (-1, 1):
        for i in range(5):
            z = i * 6 - 12
            shell.box("abyss", [s * 23, 6, z], [2, 3, 4])
            shell.box("rune" if i % 2 == 0 else "gold", [s * 24, 6, z], [1, 1 if i % 2 else 2, 2])
        for i in range(4):
            shell.box("jade", [s * (20.2 - i * 4), 9 - (i % 2), -17], [3, 3, 3])
        shell.box("bronze", [s * 14, 8, 14], [9, 5, 6])
        shell.box("reef", [s * 14, 10.4, 14], [8, 4, 5])
        shell.box("gold", [s * 13, -5, 16], [6, 2, 4])
        shell.box("ivory", [s * 12, -5.2, 18], [3, 2, 2])
    head = rig.bone("mask", "shell", [0, 1, 16])
    head.box("reef", [0, 0, 1], [23, 8, 5]).box("abyss", [0, -1, 3], [18, 5, 3])
    head.box("gold", [0, 2, 4], [16, 1, 2])
    for i in range(-3, 4):
        head.box("rune", [2 * i, -1, 4.5], [1, 3 - abs(i) // 2, 1])
    for s in (-1, 1):
        head.box("bronze", [s * 8, -4, 3], [5, 4, 4])
        head.box("ivory", [s * 6, -4, 5], [4, 3, 3])
    idle = rig.clip("idle", 60, True)
    walk = rig.clip("walk", 20, True)
    slam = rig.clip("slam", 36)
    idle["shell"] = [frame(0), frame(27, [0, 0.75, 0], [0.6, 0, 0]), frame(60)]
    walk["shell"] = [
        frame(t, [0, t % 10 / 5, 0], [0, v, 0]) for t, v in ((0, 0), (5, 2), (10, 0), (15, -2), (20, 0))
    ]
    slam["shell"] = [
        frame(0),
        frame(4, [0, -1, -0.6], [3, 0, 0]),
        frame(11, [0, 2, -2], [-4, -6, -3]),
        frame(13, [0, 2, -1.5], [-4, -5, -3]),
        frame(16, [0, -2.1, 2], [5, 4, 1]),
        frame(19, [0, -1.5, 2], [4, 3, 1]),
        frame(24, [0, -1, 1.7], [3, 3, 0]),
        frame(32, [0, 0.8, 0]),
        frame(36),
    ]
    # Five uneven quartz spires. Each is a short stack of bevel-like steps, on its own pivot.
    for i, (x, z, width, height, rx, rz) in enumerate(
        [
            (0, -4, 11, 22, -6, 0),
            (-11, -6, 7, 14, -9, 15),
            (11, -6, 7, 14, -9, -15),
            (-7, 5, 5, 9, 7, 10),
            (7, 5, 5, 9, 7, -10),
        ]
    ):
        name = "spire_" + str(i)
        root = rig.bone(name, "shell", [x, 13, z], [rx, 0, rz])
        root.box("bronze", [0, 1, 0], [width + 3, 3, width + 3])
        root.box("gold", [0, 2.24, 0], [width + 4, 1, width + 4])
        base_height = height // 3
        root.box("mineral", [0, 2 + base_height / 2, 0], [width, base_height, width])
        root.box("glacier", [0, 2 + base_height * 1.5, 0], [width, base_height, width])
        root.box("frost", [0, 2 + base_height * 2.5, 0], [width - 2, base_height, width - 2])
        root.box("frost", [0, 3 + base_height * 3, 0], [max(2, width - 5), 2, max(2, width - 5)])
        root.box("rune", [width * 0.24, 2 + base_height, width * 0.5], [1, base_height + 1, 1])
        slam[name] = [
            frame(0),
            frame(11, [0, 2 + i % 2, 0]),
            frame(15, [0, 3 + i % 2, 0]),
            frame(17, [0, -1, 0]),
            frame(21, [0, 0.6, 0]),
            frame(27),
        ]
    for s, side in ((-1, "right"), (1, "left")):
        eye = "eye_" + side
        stalk = rig.bone(eye, "mask", [s * 10, 4, -1], [0, 0, -s * 8])
        stalk.box("bronze", [0, 4, 0], [4, 10, 4]).box("gold", [0, 5.6, 0], [5, 2, 5])
        stalk.box("abyss", [0, 9, 1], [9, 8, 8]).box("jade", [0, 13, 1], [10, 2, 9])
        stalk.box("tide", [0, 14, 0], [8, 1, 6]).box("gold", [0, 5.3, 1], [10, 1, 9])
        stalk.box("pupil", [0, 9, 5], [8, 6, 2]).box("amber", [0, 9, 6], [5, 4, 1])
        stalk.box("spark", [-s, 10.3, 6.8], [2, 2, 1])
        idle[eye] = [arc(0), arc(13, -3, 6 * s), arc(35, 1, -6 * s), arc(60)]
        slam[eye] = [arc(0), arc(9, -4, s * 6), arc(15, -3), arc(17, 17), arc(24, 4), arc(36)]
        ant = "whisker_" + side
        arm = rig.bone(ant, "mask", [s * 12, 0, 0], [0, s * 52, s * 12])
        arm.box("gold", [0, 0, 5], [1, 1, 10]).box("rune", [0, 0, 10], [2, 2, 2])
        idle[ant] = [arc(0), arc(11, 6), arc(25, -5), arc(44, 4), arc(60)]
        # Four two-segment legs per side. Neighbouring legs step out of phase.
        for j in range(4):
            k = j - 1.5
            name = f"leg_{side}_{j}"
            foot = f"foot_{side}_{j}"
            hinge = f"hip_{side}_{j}"
            rig.bone(hinge, "shell", [s * 17, -5, k * 8])
            thigh = rig.bone(name, hinge)
            thigh.box("joint", [s * 8, 0, 0], [17, 5, 5]).box("reef", [s * 8, 0, 0], [10, 6, 6])
            thigh.box("gold", [s * 12.25, 0, 0], [2, 8, 8]).box("under", [s * 16, 0, 0], [6, 6, 6])
            thigh.box("flame", [s * 16, 1, 0], [7, 5, 7]).box("gold", [s * 16, 3.4, 0], [5, 2, 4])
            shin = rig.bone(foot, name, [s * 16, 0, 0])
            shin.box("under", [0, -8, 0], [5, 16, 5]).box("coral", [0, -7, 0], [6, 9, 6])
            shin.box("gold", [0, -12.6, 0], [6, 2, 6]).box("joint", [0, -16, 0], [4, 6, 4])
            shin.box("ivory", [0, -20, 0], [3, 4, 3])
        shoulder = "arm_" + side
        fore = "wrist_" + side
        hand = "claw_" + side
        jaw = "pincer_" + side
        arm = rig.bone(shoulder, "shell", [s * 17, -1, 11], [10, s * 39, 0])
        arm.box("joint", [0, 0, 6], [8, 8, 14]).box("reef", [0, 0, 7], [9, 9, 8])
        arm.box("bronze", [0, 0, 13], [10, 10, 7]).box("gold", [0, 0, 14], [11, 11, 3])
        wrist = rig.bone(fore, shoulder, [0, 0, 14], [-24, -s * 49, 0])
        wrist.box("abyss", [0, 0, 6], [7, 7, 13]).box("jade", [0, 0, 6], [8, 8, 7])
        wrist.box("gold", [0, 0, 10], [9, 9, 2])
        palm = rig.bone(hand, fore, [0, 0, 13], [10, s * 8, 0])
        size = 16 if s < 0 else 13
        palm.box("under", [0, 0, 1], [size, size, 12]).box("coral", [0, 0, 3], [size + 1, size + 1, 11])
        palm.box("flame", [0, 5.72, 3], [size - 1, 6, 12]).box("gold", [0, 0, -3], [size + 2, size - 1, 3])
        palm.box("bronze", [s * (size * 0.5), 0, 3.17], [2, 9, 8]).box(
            "gold", [s * (size * 0.5 + 1), 0, 3], [1, 6, 6]
        )
        palm.box("rune", [s * (size * 0.5 + 2), 0, 3], [2, 3, 3])
        palm.box("coral", [0, 5, 12], [size - 4, 6, 10]).box("flame", [0, 7, 11], [size - 5, 4, 9])
        palm.box("ivory", [0, 4.2, 18], [size - 7, 4, 5]).box("ivory", [0, 2, 20], [size - 8, 3, 3])
        palm.box("ivory", [0, 1.5, 11], [size - 7, 3, 3])
        lower = rig.bone(jaw, hand, [0, -4, 6], [13, 0, 0])
        lower.box("coral", [0, 0, 5], [size - 5, 5, 11]).box("flame", [0, -1, 9], [size - 6, 4, 6])
        lower.box("ivory", [0, 1, 13], [size - 8, 3, 4]).box("ivory", [0, 2, 6], [size - 8, 2, 3])
        idle[jaw] = [arc(0), arc(22, 4), arc(31, -8), arc(39, 1), arc(60)]
        idle[fore] = [arc(0), arc(30, s * 4), arc(60)]
        walk[shoulder] = [arc(0), arc(5, -7 * s), arc(10), arc(15, 7 * s), arc(20)]
        if s < 0:
            slam[shoulder] = [
                arc(0),
                arc(4, 5),
                arc(10, -56, -18, -6),
                arc(13, -60, -14, -5),
                frame(16, (0, 1.35, 0), (-4, 24, 0)),
                arc(22, -4, 24, 0),
                arc(30, -7, 6),
                arc(36),
            ]
            slam[fore] = [
                arc(0),
                arc(4, 8),
                arc(11, -13, -5),
                arc(13, -14, -5),
                arc(16, 35, -14),
                arc(22, 35, -14),
                arc(28, 8, -7),
                arc(36),
            ]
            slam[hand] = [
                arc(0),
                arc(5, -10),
                arc(11, 15, 7, 8),
                arc(13, 16, 7, 8),
                arc(16, -24, -4, -6),
                arc(19, -23, -4, -6),
                arc(22, -23, -4, -6),
                arc(29, -19, 0, -5),
                arc(36),
            ]
            slam[jaw] = [arc(0), arc(8, 17), arc(13, 14), arc(16, -20), arc(24, -20), arc(32, 8), arc(36)]
        else:
            slam[shoulder] = [arc(0), arc(12, 1, 21), arc(16, 0, 23), arc(29, -3, 14), arc(36)]
            slam[fore] = [arc(0), arc(11, 14, 8), arc(16, 5, 14), arc(27, 6, 8), arc(36)]
            slam[jaw] = [arc(0), arc(11, -9), arc(16, 8), arc(27, 4), arc(36)]
    anchor_legs(rig)
    bind_combat(rig)
    rig.source["boss"] = {
        "activation": "altar",
        "threshold": 0.5,
        "rage": {"hit": 12, "recovery": 18, "cooldown": 28, "damage": 10, "radius": 2.2},
    }
    return rig


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("output", type=Path)
    args = p.parse_args()
    if args.output.exists():
        p.error("Choose an unused output file")
    print(create().save(args.output))
