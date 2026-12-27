"""Discrete primitives. All bounding-box endpoints are inclusive."""

from __future__ import annotations

import math
from collections.abc import Iterator

from .common import MAX_VOLUME, keys, require
from .state import Pos, corners, pos

# These definitions also power the discovery command and JSON schema.
PRIMITIVES = {
    "block": ("at block", "nbt"),
    "box": ("from to block", "hollow"),
    "line": ("from to block", ""),
    "ellipsoid": ("from to block", "hollow"),
    "cylinder": ("from to block", "hollow axis"),
    "omit": ("from to", ""),
}


def points(node: dict) -> Iterator[Pos]:
    op = node["op"]
    required, options = PRIMITIVES[op]
    keys(node, f"op uid {required} {options} mode", required)
    if op == "block":
        yield pos(node["at"])
        return
    a, b = pos(node["from"]), pos(node["to"])
    lo, hi = corners(a, b)
    width = [h - low_value + 1 for low_value, h in zip(lo, hi)]
    if op == "line":
        require(max(width) <= MAX_VOLUME, "Line exceeds size budget", "limit")
        steps = max(width) - 1
        # Round half away from the low end, using integer maths for consistent ties.
        for i in range(steps + 1):
            yield tuple(x + (2 * (y - x) * i + steps) // (2 * max(steps, 1)) for x, y in zip(a, b))
        return
    hollow = node.get("hollow", False)
    require(type(hollow) is bool, "hollow must be true or false")
    axis = node.get("axis", "y")
    require(axis in ("x", "y", "z"), "axis must be x, y or z")
    x0, y0, z0 = lo
    x1, y1, z1 = hi
    if op in ("box", "omit"):
        volume = math.prod(width)
        if hollow:
            volume -= math.prod(max(0, n - 2) for n in width)
        require(volume <= MAX_VOLUME, "Primitive exceeds size budget", "limit", voxels=volume)
        full = range(x0, x1 + 1)
        edges = (x0, x1) if x0 != x1 else (x0,)
        for y in range(y0, y1 + 1):
            for z in range(z0, z1 + 1):
                for x in edges if hollow and y0 < y < y1 and z0 < z < z1 else full:
                    yield x, y, z
        return

    # Find the two symmetric endpoints of a solid scanline. Testing the same
    # expression as the rasterizer avoids off-by-one errors near tangent rows.
    require(width[1] * width[2] <= MAX_VOLUME, "Primitive exceeds scan budget", "limit")
    axes = tuple(i for i in range(3) if op != "cylinder" or "xyz"[i] != axis)
    mid = [(h + low_value) / 2 for low_value, h in zip(lo, hi)]
    inner = hollow and all(width[i] > 2 for i in axes)

    def edge(y, z, shrink):
        by = ((y - mid[1]) * 2 / (width[1] - shrink)) ** 2 if 1 in axes else 0
        bz = ((z - mid[2]) * 2 / (width[2] - shrink)) ** 2 if 2 in axes else 0
        if by + bz > 1:
            return None
        if 0 not in axes:
            return x0
        left, right = x0, (x0 + x1) // 2 + 1
        while left < right:
            m = (left + right) // 2
            if ((m - mid[0]) * 2 / (width[0] - shrink)) ** 2 + by + bz <= 1:
                right = m
            else:
                left = m + 1
        return left if left <= mid[0] else None

    count = 0
    for y in range(y0, y1 + 1):
        for z in range(z0, z1 + 1):
            first = edge(y, z, 0)
            if first is None:
                continue
            stop = edge(y, z, 2) if inner else None
            last = x0 + x1 - first
            count += last - first + 1 if stop is None else 2 * (stop - first)
            require(count <= MAX_VOLUME, "Primitive exceeds size budget", "limit")
            for x in range(first, last + 1 if stop is None else stop):
                yield x, y, z
            if stop is not None:
                for x in range(x0 + x1 - stop + 1, last + 1):
                    yield x, y, z
