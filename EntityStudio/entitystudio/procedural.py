"""Procedural overlays in local model pixels and degrees. Applies after animation crossfades."""

from __future__ import annotations

import math
from copy import deepcopy
from itertools import pairwise

from .molang import DEFAULTS
from .pose import matrices
from .schema import number, require

AXES = ("x", "y", "z", "pitch", "yaw", "roll")
OPTIONS = {
    "breathe": {"amplitude": 0.6, "period": 60, "axis": "y"},
    "tail": {
        "amplitude": 10,
        "period": 40,
        "delay": 2,
        "follow_turn": True,
        "axis": "yaw",
    },
    "look_at": {"yaw_limit": 65, "pitch_limit": 35, "weights": None},
    "gait": {"amplitude": 26, "stride": 2, "lift": 12, "phases": None},
    "foot_ik": {"adjust_body": True, "max_step": 8, "bend": 1},
    "wave": {
        "axis": "pitch",
        "amplitude": 10,
        "period": 32,
        "phase": 0,
        "delay": 0,
        "bias": 0,
        "clock": "time",
        "bounce": False,
    },
}


class Motion:
    """Small SDK. Pass document() to preview.export or export_runtime."""

    def __init__(self, clip="idle", *, length=100, base=None):
        self.data = (
            deepcopy(base)
            if base is not None
            else {
                "initial": "base",
                "states": {"base": [{"clip": clip, "clock": "global"}]},
                "transitions": [],
                "preview": {"length": length, "events": [], "yaw": 0, "pitch": 0},
            }
        )
        self.nodes = self.data.setdefault("procedures", [])

    def add(self, kind, bones, **options):
        self.nodes.append({"kind": kind, "bones": list(bones), **options})
        return self

    def breathe(self, bones, **kw):
        return self.add("breathe", bones, **kw)

    def tail(self, bones, **kw):
        return self.add("tail", bones, **kw)

    def look_at(self, bones, **kw):
        return self.add("look_at", bones, **kw)

    def gait(self, legs, **kw):
        return self.add("gait", legs, **kw)

    def foot_ik(self, legs, **kw):
        return self.add("foot_ik", legs, **kw)

    def wave(self, bones, **kw):
        return self.add("wave", bones, **kw)

    def flap(self, bones, **kw):
        return self.wave(bones, axis="roll", **kw)

    def sample(self, tick, **inputs):
        self.data["preview"].setdefault("samples", []).append({"tick": tick, **inputs})
        return self

    def document(self):
        return deepcopy(self.data)


def compile_procedures(rig, doc):
    bones = {b["name"]: b for b in rig["bones"]}
    children = {k: [] for k in bones}
    for b in bones.values():
        if b["parent"]:
            children[b["parent"]].append(b["name"])

    def leg(chain):
        if isinstance(chain, str):
            chain = [chain]
            while len(chain) < 3:
                kids = children.get(chain[-1], [])
                require(len(kids) == 1, "Specify [hip, knee, foot] for branched legs")
                chain.append(kids[0])
        require(
            isinstance(chain, (list, tuple))
            and len(chain) == 3
            and all(k in bones for k in chain),
            "Invalid leg",
        )
        for a, b in pairwise(chain):
            vec = bones[b]["pivot"]
            require(
                bones[b]["parent"] == a and math.hypot(vec[1], vec[2]) > 0.001,
                "Leg needs two nonzero connected segments",
            )
        return list(chain)

    nodes = doc.get("procedures", [])
    require(
        isinstance(nodes, list) and len(nodes) <= 128,
        "Expected up to 128 procedural layers",
    )
    out = []
    for raw in nodes:
        require(
            isinstance(raw, dict) and raw.get("kind") in OPTIONS,
            "Unknown procedural layer",
        )
        kind = raw["kind"]
        require(
            not set(raw) - set(OPTIONS[kind]) - {"kind", "bones", "weight", "states"},
            "Unknown field in " + kind,
        )
        item = {**OPTIONS[kind], "weight": 1, "states": [], **raw}
        names = item.get("bones")
        require(
            isinstance(names, list) and 1 <= len(names) <= 128,
            "Missing procedural bones",
        )
        require(
            isinstance(item["states"], list)
            and set(item["states"]) <= set(doc["states"]),
            "Unknown procedural state",
        )
        number(item["weight"], 0, 1, "weight")
        if kind in ("gait", "foot_ik"):
            legs = [leg(chain) for chain in names]
            require(
                len({k for chain in legs for k in chain}) == 3 * len(legs),
                "Overlapping leg chains",
            )
            item["legs"] = legs
            names = item["bones"] = [c[0] for c in legs]
        require(
            len(set(names)) == len(names) and set(names) <= set(bones),
            "Unknown or repeated bone in " + kind,
        )
        if kind == "tail":
            require(
                all(bones[b]["parent"] == a for a, b in pairwise(names)),
                "Tail must follow parent order",
            )
        if "axis" in item:
            require(item["axis"] in AXES, "Unknown axis")
            item["axis"] = AXES.index(item["axis"])
        for key, lo, hi in (
            ("amplitude", -360, 360),
            ("period", 0.01, 24000),
            ("delay", -200, 200),
            ("yaw_limit", 0, 180),
            ("pitch_limit", 0, 90),
            ("stride", 0.05, 64),
            ("lift", 0, 145),
            ("phase", -3600, 3600),
            ("bias", -360, 360),
            ("max_step", 0, 32),
        ):
            if key in item:
                number(item[key], lo, hi, key)
        for key in ("adjust_body", "follow_turn", "bounce"):
            if key in item:
                require(type(item[key]) is bool, key + " must be boolean")
        if kind == "wave":
            require(item["clock"] in ("time", "walk"), "Use time or walk")
        if kind == "look_at":
            weights = item["weights"]
            if weights is None:
                weights = [1] * len(names)
            require(len(weights) == len(names), "One weight per neck bone")
            for v in weights:
                number(v, 0, 100, "look weight")
            require(sum(weights) > 0, "Empty look weights")
            item["weights"] = [v / sum(weights) for v in weights]
        if kind == "gait":
            if item["phases"] is None:
                item["phases"] = [180 * (i % 2) for i in range(len(names))]
            require(len(item["phases"]) == len(names), "One phase per leg")
            for v in item["phases"]:
                number(v, -3600, 3600, "phase")
        if kind == "foot_ik":
            require(item["bend"] in (-1, 1), "Bend must be 1 or -1")
            roots = []
            for hip in names:
                root = hip
                while bones[root]["parent"]:
                    root = bones[root]["parent"]
                roots.append(root)
            require(len(set(roots)) == 1, "Legs must share a root")
            item["body"] = roots[0]
            rest = matrices(rig)
            item["sole"] = [rest[c[2]][0][1] for c in item["legs"]]
        out.append(item)
    return out


def preview_signals(preview, rig):
    """Sample authored query and floor changes. Distances integrate speed in blocks/second."""
    series = {}
    feet = {b["name"] for b in rig["bones"]}
    samples = preview.get("samples", [])
    require(
        isinstance(samples, list) and len(samples) <= 2401,
        "Invalid preview sample count",
    )
    prev = -1
    for row in samples:
        number(row["tick"], prev + 1, preview["length"], "sample tick", integer=True)
        prev = row["tick"]
        for k, v in row.items():
            if k == "tick":
                continue
            if k == "ground":
                require(isinstance(v, dict) and set(v) <= feet, "Unknown ground probe")
                for foot, y in v.items():
                    number(y, -32, 32, "ground height")
                    series.setdefault("floor." + foot, []).append((prev, y))
            else:
                require(
                    k in DEFAULTS and k not in ("anim_time", "life_time"),
                    "Unknown preview input " + k,
                )
                number(v, -1e6, 1e6, k)
                series.setdefault(k, []).append((prev, v))
    from bisect import bisect_right

    def sample(keys, t):
        i = bisect_right(keys, (t, math.inf))
        if not i:
            return keys[0][1]
        if i == len(keys):
            return keys[-1][1]
        a, x = keys[i - 1]
        b, y = keys[i]
        return x + (y - x) * (t - a) / (b - a)

    distance = 0
    frames = []
    for t in range(preview["length"] + 1):
        q = {"head_y_rotation": preview["yaw"], "head_x_rotation": preview["pitch"]}
        q.update({k: sample(keys, t) for k, keys in series.items()})
        speed = q.get("ground_speed", 0)
        q.setdefault("modified_distance_moved", distance)
        q.setdefault("limb_swing", q["modified_distance_moved"] * 4)
        q.setdefault("limb_swing_amount", min(1, abs(speed) / 4))
        q.setdefault("is_moving", int(abs(speed) > 0.001))
        distance += abs(speed) / 20
        frames.append(q)
    return frames


def clamp(v, limit):
    return max(-limit, min(limit, v))


def animate(rig, pose, nodes, tick, state, q, turn_at):
    amount = min(1, max(0, q.get("limb_swing_amount", 0)))
    for r in nodes:
        if r["states"] and state not in r["states"]:
            continue
        kind = r["kind"]
        w = r["weight"]
        if kind == "foot_ik":
            continue
        for i, b in enumerate(r["bones"]):
            dest = pose[b]
            if kind == "look_at":
                dest[4] += (
                    w
                    * r["weights"][i]
                    * clamp(q.get("head_y_rotation", 0), r["yaw_limit"])
                )
                dest[3] += (
                    w
                    * r["weights"][i]
                    * clamp(q.get("head_x_rotation", 0), r["pitch_limit"])
                )
            elif kind == "gait":
                phase = math.tau * q["modified_distance_moved"] / r[
                    "stride"
                ] + math.radians(r["phases"][i])
                swing = w * amount * r["amplitude"] * math.sin(phase)
                lift = w * amount * r["lift"] * max(0, math.cos(phase))
                _, knee, foot = r["legs"][i]
                dest[3] += swing - lift * 0.5
                pose[knee][3] += lift
                pose[foot][3] -= swing + lift * 0.5
            else:
                walking = r.get("clock") == "walk"
                time = q["limb_swing"] if walking else tick
                delay = i * r.get("delay", 0)
                phase = math.tau * (time - delay) / r["period"] + math.radians(
                    r.get("phase", 0)
                )
                value = r["amplitude"] * math.sin(phase) + r.get("bias", 0)
                if r.get("bounce"):
                    value = abs(value)
                if r.get("follow_turn"):
                    value += clamp(turn_at(tick - delay) * 1.5, 25)
                dest[r["axis"]] += value * w * (amount if walking else 1)
    if q.get("is_on_ground", 1) > 0.5:
        for r in nodes:
            if r["kind"] == "foot_ik" and (not r["states"] or state in r["states"]):
                solve_feet(rig, pose, r, q)
    return pose


def solve_feet(rig, pose, r, q):
    """Sagittal two-link IK. Keep stride Z, compensate at the ankle and preserve authored foot lift."""
    world = matrices(rig, deltas=pose)
    rows = []
    for i, chain in enumerate(r["legs"]):
        hip, knee, foot = [world[k][0] for k in chain]
        rise = clamp(q.get("floor." + chain[2], 0), r["max_step"])
        y = r["sole"][i] + rise + max(0, foot[1] - r["sole"][i])
        a = math.dist(hip[1:], knee[1:])
        b = math.dist(knee[1:], foot[1:])
        if min(a, b) < 1e-5:
            continue
        z = foot[2] - hip[2]
        ceiling = y + math.sqrt(max(0, (a + b) ** 2 - z * z)) - hip[1]
        rows.append((chain, hip, knee, foot, y, a, b, z, rise, ceiling))
    if not rows:
        return
    weight = r["weight"]
    dy = 0
    if r["adjust_body"]:
        dy = clamp(
            min(sum(row[-2] for row in rows) / len(rows), min(row[-1] for row in rows)),
            r["max_step"],
        )
        pose[r["body"]][1] += dy * weight

    def angle(p, v):
        return math.atan2(p[2] - v[2], p[1] - v[1])

    def wrap(v):
        return math.degrees(math.atan2(math.sin(v), math.cos(v)))

    for chain, h, k, f, y, a, b, z, _, _ in rows:
        down = h[1] + dy - y
        bend = r["bend"] * math.acos(
            clamp((down * down + z * z - a * a - b * b) / (2 * a * b), 1)
        )
        upper = math.atan2(-z, down) - math.atan2(
            b * math.sin(bend), a + b * math.cos(bend)
        )
        dh = weight * wrap(upper - angle(h, k))
        dk = weight * wrap(bend - angle(k, f) + angle(h, k))
        pose[chain[0]][3] += dh
        pose[chain[1]][3] += dk
        pose[chain[2]][3] -= dh + dk
