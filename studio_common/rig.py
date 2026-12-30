"""Parent-first forward kinematics for a prepared bone tree. Coordinates use the caller's units."""

import math
from bisect import bisect_right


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


def forward(bones, sample, *, only=None):
    """Resolve rest transforms plus a per-bone translation, rotation and optional scale."""
    world = {None: ([0, 0, 0], rotation([0, 0, 0]))}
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
        f = sample(name)
        axes = rotation(add(bone["rotate"], f[3:6]))
        if len(f) == 9:
            axes = [
                [k * scale for k in axis]
                for axis, scale in zip(axes, f[6:], strict=True)
            ]
        pos = add(p, transform(m, add(bone["pivot"], f[:3])))
        world[name] = (pos, [transform(m, v) for v in axes])
    return world
