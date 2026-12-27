"""Forward kinematics shared by offline bounds checks and the inspection CLI."""

from __future__ import annotations

import math
from bisect import bisect_right
from itertools import product

from .schema import number


def rotation(degrees):
    """Rz * Ry * Rx, columns are local axes in the parent frame."""
    x, y, z = map(math.radians, degrees)
    sx, sy, sz = map(math.sin, (x, y, z))
    cx, cy, cz = map(math.cos, (x, y, z))
    return (
        (cy * cz, cy * sz, -sy),
        (cz * sy * sx - sz * cx, sz * sy * sx + cz * cx, cy * sx),
        (cz * sy * cx + sz * sx, sz * sy * cx - cz * sx, cy * cx),
    )


def transform(m, v):
    return [sum(x[i] * c for x, c in zip(m, v)) for i in range(3)]


def add(a, b):
    return [i + j for i, j in zip(a, b)]


def interpolate(frames, t, curve="smoothstep"):
    if not frames:
        return [0] * 6
    if t <= frames[0][0]:
        return frames[0][1:]
    if t >= frames[-1][0]:
        return frames[-1][1:]
    i = bisect_right(frames, t, key=lambda row: row[0])
    left, right = frames[i - 1], frames[i]
    u = (t - left[0]) / (right[0] - left[0])
    if curve != "linear":
        u = u * u * (3 - 2 * u)
    return [a + (b - a) * u for a, b in zip(left[1:], right[1:])]


def sample_deltas(clip, name, t, inputs=None):
    values = interpolate(clip["tracks"].get(name), t, clip.get("curve"))
    if drivers := clip.get("drivers", {}).get(name):
        from . import molang

        values = molang.apply(drivers, values, t, molang.context(t, inputs=inputs))
    return values


def matrices(data, clip=None, t=0, *, only=None, inputs=None, deltas=None):
    sample = data["clips"][clip] if clip is not None else {"tracks": {}, "length": 0}
    number(t, 0, sample["length"], "tick")
    world = {None: ([0, 0, 0], rotation([0, 0, 0]))}
    bones = data["bones"]
    if only is not None:
        lookup = {b["name"]: b for b in bones}
        chain = []
        while only is not None:
            bone = lookup[only]
            chain.append(bone)
            only = bone["parent"]
        bones = reversed(chain)
    for bone in bones:
        name = bone["name"]
        p, m = world[bone["parent"]]
        f = (
            deltas[name]
            if deltas is not None
            else sample_deltas(sample, name, t, inputs)
        )
        axes = rotation(add(bone["rotate"], f[3:6]))
        if len(f) == 9:
            axes = [
                [k * scale for k in axis]
                for axis, scale in zip(axes, f[6:], strict=True)
            ]
        pos = add(p, transform(m, add(bone["pivot"], f[:3])))
        world[name] = (pos, [transform(m, v) for v in axes])
    return world


def bounds(data, clip=None, t=0):
    world = matrices(data, clip, t)
    result = {}
    for bone in data["bones"]:
        pos, axes = world[bone["name"]]
        corners = []
        for b in bone["boxes"]:
            for signs in product((-0.5, 0.5), repeat=3):
                vec = [c + d * s for c, d, s in zip(b["center"], b["size"], signs)]
                corners.append(add(pos, transform(axes, vec)))
        if corners:
            coords = list(zip(*corners))
            result[bone["name"]] = [round(f(v), 4) for f in (min, max) for v in coords]
    return result
