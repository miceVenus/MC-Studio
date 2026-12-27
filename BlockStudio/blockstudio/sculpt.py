"""Voxel sampling for organic forms and finite landscapes, in local coordinates."""

from __future__ import annotations

import itertools
import math
from collections.abc import Iterable
from functools import lru_cache

from .common import MAX_VOLUME, integer, items, number, require
from .state import corners, pos

SCULPT = {
    "curve": ("points block", "kind radius mode"),
    "surface": ("grid block", "radius mode"),
    "loft": ("rails block", "thickness twist bend steps mode"),
    "sweep": ("points profile block", "kind up twist scale hollow mode"),
    "terrain": ("from to block", "top soil depth seed scale octaves island mode heights"),
}


def _vector(value):
    require(len(items(value, "control point")) == 3, "Control points need three coordinates")
    p = tuple(number(x) for x in value)
    require(all(abs(x) <= 30_000_000 for x in p), "Control point outside the coordinate range", "limit")
    return p


def _radius(value):
    require(0 <= number(value) <= 48, "Radius must be in [0,48]", "limit")
    return value


def _length(points):
    return sum(math.dist(p, q) for p, q in itertools.pairwise(points))


def _bernstein(n, t):
    return tuple(math.comb(n, i) * t**i * (1 - t) ** (n - i) for i in range(n + 1))


def _mix(control, weights):
    return tuple(sum(a * b for a, b in zip(col, weights)) for col in zip(*control))


def _curve(node):
    pts = [_vector(p) for p in items(node["points"], "points")]
    kind = node.get("kind", "catmull")
    require(kind in ("catmull", "bezier", "polyline"), "kind must be catmull, bezier or polyline")
    require(2 <= len(pts) <= (16 if kind == "bezier" else 2048), "Invalid curve control count")
    radius = node.get("radius", 0)
    radii = (
        [_radius(v) for v in radius] if isinstance(radius, (tuple, list)) else [_radius(radius)] * len(pts)
    )
    require(len(radii) == len(pts), "Use one radius or one per control point")
    if kind == "bezier":
        # A derivative bound keeps samples close even when the control polygon is uneven.
        n = len(pts) - 1
        steps = max(1, math.ceil(2 * n * max(math.dist(a, b) for a, b in itertools.pairwise(pts))))
        require(steps <= 100_000, "Curve too long", "limit")
        for i in range(steps + 1):
            w = _bernstein(n, i / steps)
            yield _mix(pts, w), sum(a * b for a, b in zip(radii, w))
        return
    require(_length(pts) < 50_000, "Curve too long", "limit")
    for j, (b, c) in enumerate(itertools.pairwise(pts)):
        a, d = pts[max(0, j - 1)], pts[min(len(pts) - 1, j + 2)]
        steps = max(
            1,
            math.ceil(
                3 * math.dist(b, c) + (0.6 * (math.dist(a, b) + math.dist(c, d)) if kind == "catmull" else 0)
            ),
        )
        for i in range(steps):
            t = i / steps
            if kind == "polyline":
                p = _mix((b, c), (1 - t, t))
            else:
                p = _mix(
                    (a, b, c, d),
                    (
                        -0.5 * t + t * t - 0.5 * t**3,
                        1 - 2.5 * t * t + 1.5 * t**3,
                        0.5 * t + 2 * t * t - 1.5 * t**3,
                        -0.5 * t * t + 0.5 * t**3,
                    ),
                )
            yield p, radii[j] + (radii[j + 1] - radii[j]) * t
    yield pts[-1], radii[-1]


def _density(lines):
    n = len(lines[0]) - 1
    longest = max(math.dist(a, b) for row in lines for a, b in itertools.pairwise(row))
    return max(1, math.ceil(n * longest * 2))


def _surface(node):
    grid = [[_vector(p) for p in items(row)] for row in items(node["grid"])]
    require(
        2 <= len(grid) <= 8 and 2 <= len(grid[0]) <= 8 and all(len(r) == len(grid[0]) for r in grid),
        "Bezier patch requires a rectangular grid of 2–8 rows and columns",
    )
    nu, nv = _density(grid), _density(list(zip(*grid)))
    require((nu + 1) * (nv + 1) <= 2_000_000, "Patch sample budget exceeded", "limit")
    radius = _radius(node.get("radius", 0))
    weights = [_bernstein(len(grid) - 1, v / nv) for v in range(nv + 1)]
    for u in range(nu + 1):
        wu = _bernstein(len(grid[0]) - 1, u / nu)
        band = [_mix(row, wu) for row in grid]
        for wv in weights:
            yield _mix(band, wv), radius


def _nearest(p):
    return tuple(math.floor(x + 0.5) for x in p)


def _cloud(samples: Iterable, *, connected):
    """Union of variable-radius balls. Join thin segments by face-neighbour steps."""
    seen = set()
    previous = None
    budget = 0
    for p, r in samples:
        center = _nearest(p)
        if connected and previous is not None and center != previous and r < 1:
            q = list(previous)
            for axis in sorted(range(3), key=lambda i: abs(center[i] - previous[i]), reverse=True):
                while q[axis] != center[axis]:
                    q[axis] += 1 if center[axis] > q[axis] else -1
                    voxel = tuple(q)
                    if voxel not in seen:
                        seen.add(voxel)
                        yield voxel
        previous = center
        if center not in seen:
            seen.add(center)
            yield center
        if r < 0.5:
            continue
        x, y, z = p
        box = [range(math.ceil(v - r), math.floor(v + r) + 1) for v in p]
        budget += math.prod(map(len, box))
        require(budget < 30_000_000, "Brush sample budget exceeded. Split into smaller curves.", "limit")
        for a in box[0]:
            dx = (a - x) ** 2
            for b in box[1]:
                limit = r * r - dx - (b - y) ** 2 + 1e-7
                if limit < 0:
                    continue
                for c in box[2]:
                    voxel = (a, b, c)
                    if (c - z) ** 2 <= limit and voxel not in seen:
                        seen.add(voxel)
                        yield voxel


def organic(node):
    if node["op"] in ("loft", "sweep"):
        from .loft import loft, sweep

        yield from (loft(node) if node["op"] == "loft" else sweep(node))
    elif node["op"] == "curve":
        yield from _cloud(_curve(node), connected=True)
    else:
        yield from _cloud(_surface(node), connected=False)


def sample_patch(function, u_steps, v_steps, radius=0):
    """Python-only parametric form, frozen as ordinary voxels in the resulting JSON."""
    integer(u_steps, 1, 4096)
    integer(v_steps, 1, 4096)
    _radius(radius)
    require(u_steps * v_steps <= 2_000_000, "Patch sample budget exceeded", "limit")
    samples = (
        (_vector(function(i / u_steps, j / v_steps)), radius)
        for i in range(u_steps + 1)
        for j in range(v_steps + 1)
    )
    return _cloud(samples, connected=False)


@lru_cache(maxsize=32768)
def _noise_corner(x, z, seed):
    v = (x * 374761393 + z * 668265263 + seed * 1274126177) & 0xFFFFFFFF
    v = ((v ^ (v >> 13)) * 1274126177) & 0xFFFFFFFF
    return (v ^ (v >> 16)) / 4294967295.0


def _value(x, z, seed):
    ix, iz = math.floor(x), math.floor(z)
    u, v = x - ix, z - iz
    u, v = u * u * (3 - 2 * u), v * v * (3 - 2 * v)
    a, b = _noise_corner(ix, iz, seed), _noise_corner(ix + 1, iz, seed)
    c, d = _noise_corner(ix, iz + 1, seed), _noise_corner(ix + 1, iz + 1, seed)
    return (a * (1 - u) + b * u) * (1 - v) + (c * (1 - u) + d * u) * v


def terrain(node, seed):
    lo, hi = corners(pos(node["from"]), pos(node["to"]))
    x0, y0, z0 = lo
    x1, y1, z1 = hi
    w, h, d = x1 - x0 + 1, y1 - y0 + 1, z1 - z0 + 1
    require(w * h * d <= MAX_VOLUME, "Terrain exceeds volume budget", "limit")
    seed = integer(node.get("seed", seed))
    scale = number(node.get("scale", 18))
    require(0.25 <= scale <= 8192, "scale must be in [0.25,8192]")
    octaves = integer(node.get("octaves", 4), 1, 9)
    island = node.get("island", False)
    require(type(island) is bool, "island must be true or false")
    heights = node.get("heights")
    if heights is not None:
        require(
            len(items(heights)) == d and all(len(items(row)) == w for row in heights),
            f"Expected {d} rows of {w} absolute heights in z,x order",
        )
    depth = integer(node.get("depth", 2), 0, 1024)
    weights = sum(0.5**i for i in range(octaves))
    for z in range(z0, z1 + 1):
        for x in range(x0, x1 + 1):
            if heights is None:
                n = (
                    sum(
                        _value(x * (2**i) / scale, z * (2**i) / scale, seed + i) * (0.5**i)
                        for i in range(octaves)
                    )
                    / weights
                )
                if island:
                    radius = math.hypot((2 * (x - x0) + 1) / w - 1, (2 * (z - z0) + 1) / d - 1)
                    n *= min(1.0, max(0.0, (1 - radius) * 2.8))
                peak = y0 + round(n * (h - 1))
            else:
                peak = integer(heights[z - z0][x - x0], y0 - 1, y1)
            for y in range(y0, peak + 1):
                layer = "top" if y == peak else "soil" if peak - y <= depth else "block"
                yield (x, y, z), layer if layer in node else "block"
