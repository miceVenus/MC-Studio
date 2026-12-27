"""Rail-interpolating surfaces and rotation-minimizing swept profiles, sampled before snapping."""

from __future__ import annotations

import math
from itertools import pairwise

from .common import integer, items, number, require
from .sculpt import _bernstein, _curve, _length, _mix, _nearest, _vector


def _add(a, b):
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _scale(a, k):
    return (a[0] * k, a[1] * k, a[2] * k)


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _unit(a, default=(0, 1, 0)):
    length = math.hypot(*a)
    return _scale(a, 1 / length) if length > 1e-8 else default


def _spin(point, axis, theta):
    c = math.cos(theta)
    return _add(
        _scale(point, c),
        _add(_scale(_cross(axis, point), math.sin(theta)), _scale(axis, (1 - c) * _dot(point, axis))),
    )


def _bezier(controls, t):
    return _mix(controls, _bernstein(len(controls) - 1, t))


def _ramp(samples, t):
    """Uniform knots, clamped to the end values."""
    if not isinstance(samples, (list, tuple)):
        return number(samples)
    require(1 <= len(samples) <= 256, "Expected one to 256 ramp controls")
    k = (len(samples) - 1) * t
    a = int(k)
    return number(samples[a]) + (number(samples[min(a + 1, len(samples) - 1)]) - samples[a]) * (k - a)


def _loft_point(band, v):
    # Interpolating Catmull-Rom across the ribs. In particular the centre rail is reached exactly.
    q = v * (len(band) - 1)
    i = min(len(band) - 2, int(q))
    t = q - i
    if len(band) == 2:
        return _add(_scale(band[0], 1 - t), _scale(band[1], t))
    p = [band[max(0, i - 1)], band[i], band[i + 1], band[min(i + 2, len(band) - 1)]]
    return _mix(
        p,
        (
            -0.5 * t + t * t - 0.5 * t**3,
            1 - 2.5 * t * t + 1.5 * t**3,
            0.5 * t + 2 * t * t - 1.5 * t**3,
            -0.5 * t * t + 0.5 * t**3,
        ),
    )


def _twist(node):
    angle = math.radians(number(node.get("twist", 0)))
    require(abs(angle) <= math.tau * 16, "Use up to 16 full twists", "limit")
    return angle


def _samples(rails, bend, angle, steps):
    width = max(_length([_bezier(r, k / 8) for r in rails]) for k in range(9))
    length = max(_length(r) for r in rails) + math.hypot(*bend) * math.pi + abs(angle) * width * 0.5
    n = max(4, math.ceil(length * 2.4))
    m = max(2, math.ceil(width * 2.6))
    if steps:
        require(len(items(steps)) == 2, "steps must be [length_samples,width_samples]")
        n, m = (integer(k, 2, 4096) for k in steps)
    m = math.ceil(m / (len(rails) - 1)) * (len(rails) - 1)
    require((n + 1) * (m + 1) <= 800_000, "Loft sample budget exceeded", "limit")
    return n, m


def loft(node):
    """Bezier rails follow U. Thickness is a full voxel width along the local surface normal."""
    rails = [[_vector(v) for v in items(row)] for row in items(node["rails"])]
    require(
        2 <= len(rails) <= 16 and all(2 <= len(row) <= 16 for row in rails),
        "Loft needs 2–16 Bezier rails, each with 2–16 controls",
        "loft",
    )
    angle = _twist(node)
    bend = _vector(node.get("bend", [0, 0, 0]))
    n, m = _samples(rails, bend, angle, node.get("steps"))
    thickness = node.get("thickness", 1)
    if isinstance(thickness, (tuple, list)):
        require(len(thickness) == len(rails), "Use a scalar thickness or one ramp per rail", "loft")
    else:
        thickness = [number(thickness)] * len(rails)

    def row(t):
        displacement = _scale(bend, math.sin(math.pi * t))
        return [_add(displacement, _bezier(rail, t)) for rail in rails]

    def section(i):
        t = i / n
        band = row(t)
        if angle:
            center = _loft_point(band, 0.5)
            tangent = _unit(
                _sub(_loft_point(row(min(1, t + 1 / n)), 0.5), _loft_point(row(max(0, t - 1 / n)), 0.5))
            )
            band = [_add(center, _spin(_sub(p, center), tangent, t * angle)) for p in band]
        return [_loft_point(band, j / m) for j in range(m + 1)]

    seen = set()
    prev = cur = section(0)
    last_normal = (0, 1, 0)
    budget = 0
    for i in range(n + 1):
        following = section(i + 1) if i < n else cur
        thick = [_ramp(a, i / n) for a in thickness]
        require(all(0 < t <= 64 for t in thick), "Loft thickness must be in (0,64]", "loft")
        for j, p in enumerate(cur):
            tangent = _sub(following[j], prev[j])
            side = _sub(cur[min(j + 1, m)], cur[max(0, j - 1)])
            normal = _unit(_cross(tangent, side), last_normal)
            last_normal = normal
            span = max(0, _ramp(thick, j / m) - 1)
            steps = math.ceil(span * 2)
            budget += steps + 1
            require(budget <= 8_000_000, "Thickness sample budget exceeded", "limit")
            for k in range(steps + 1):
                xyz = _nearest(_add(p, _scale(normal, span * (k / max(steps, 1) - 0.5))))
                if xyz not in seen:
                    seen.add(xyz)
                    yield xyz
        prev, cur = cur, following


def _profile(node, maximum):
    points = items(node["profile"])
    require(
        3 <= len(points) <= 256 and all(len(items(q)) == 2 for q in points),
        "Sweep requires a polygon of 3 to 256 [right, up] pairs",
        "sweep",
    )
    profile = [tuple(number(v) for v in p) for p in points]
    require(all(abs(v) * maximum <= 256 for p in profile for v in p), "Sweep profile too large", "limit")
    edges = list(pairwise([*profile, profile[0]]))
    # Sample the perimeter at sub-voxel spacing even for a hollow section.
    for (x, y), (u, v) in edges:
        steps = max(1, math.ceil(math.hypot(u - x, v - y) * maximum * 2.5))
        for i in range(steps):
            yield (x + (u - x) * i / steps, y + (v - y) * i / steps)
    if node.get("hollow", False):
        return
    low = min(y for _, y in profile)
    high = max(y for _, y in profile)
    steps = max(1, math.ceil((high - low) * maximum * 2.5))
    for i in range(steps):
        y = low + (high - low) * (i + 0.5) / steps
        hits = sorted(x + (u - x) * (y - a) / (b - a) for (x, a), (u, b) in edges if (a > y) != (b > y))
        for start, end in zip(hits[::2], hits[1::2]):
            n = max(1, math.ceil((end - start) * maximum * 2.5))
            for j in range(n):
                yield start + (end - start) * (j + 0.5) / n, y


def sweep(node):
    """Sweep a closed polygon along a path, transporting the frame with minimal roll."""
    path = [v for v, _ in _curve({"points": node["points"], "kind": node.get("kind", "catmull")})]
    angle = _twist(node)
    scales = node.get("scale", 1)
    scales = scales if isinstance(scales, (list, tuple)) else [scales]
    require(1 <= len(scales) <= 256 and all(0 < number(x) <= 64 for x in scales), "Invalid sweep scale")
    up = _unit(_vector(node.get("up", [0, 1, 0])))
    section = list(_profile(node, max(scales)))
    length = _length(path)
    require(length > 0.001, "A sweep requires a nonzero path", "sweep")
    require(len(path) * len(section) < 15_000_000, "Sweep sample budget exceeded", "limit")
    seen = set()
    tangent = None
    distance = 0
    for i, center in enumerate(path):
        if i:
            distance += math.dist(path[i - 1], center)
        t = min(1, distance / length)
        axis = _unit(_sub(path[min(i + 1, len(path) - 1)], path[max(0, i - 1)]), tangent or (0, 1, 0))
        if tangent is None:
            if abs(_dot(axis, up)) > 0.999:
                up = min(((1, 0, 0), (0, 1, 0), (0, 0, 1)), key=lambda v: abs(_dot(v, axis)))
            right = _unit(_cross(axis, up))
        else:
            turn = _cross(tangent, axis)
            s = math.hypot(*turn)
            if s > 1e-8:
                right = _spin(right, _scale(turn, 1 / s), math.atan2(s, _dot(tangent, axis)))
            right = _unit(_sub(right, _scale(axis, _dot(right, axis))))
        tangent = axis
        size = _ramp(scales, t)
        r = _scale(_spin(right, axis, angle * t), size)
        u = _cross(r, axis)
        for a, b in section:
            voxel = _nearest(_add(center, _add(_scale(r, a), _scale(u, b))))
            if voxel not in seen:
                seen.add(voxel)
                yield voxel


def rotate_control(node, degrees):
    """Apply the non-orthogonal residual to geometry before voxelization."""
    if abs(degrees) < 1e-9:
        return node
    angle = math.radians(degrees)
    c, s = math.cos(angle), math.sin(angle)

    def rotate(p):
        x, y, z = _vector(p)
        return (x * c - z * s, y, x * s + z * c)

    node = dict(node)
    op = node["op"]
    if op in ("curve", "sweep"):
        node["points"] = [rotate(p) for p in node["points"]]
        if "up" in node:
            node["up"] = rotate(node["up"])
    elif op in ("surface", "loft"):
        key = "rails" if op == "loft" else "grid"
        node[key] = [[rotate(p) for p in row] for row in node[key]]
        if "bend" in node:
            node["bend"] = rotate(node["bend"])
    elif op in ("marker", "block", "line"):
        for key in ("at", "from", "to"):
            if key in node:
                node[key] = _nearest(rotate(node[key]))
        if "path" in node:
            node["path"] = [_nearest(rotate(p)) for p in node["path"]]
    else:
        require(
            False,
            "Use a curve, loft, sweep, surface, line, block or marker in non-orthogonal radial arrays",
            "radial",
            op=op,
        )
    return node
