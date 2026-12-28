"""World-space contacts. AABBs use [minX,minY,minZ,maxX,maxY,maxZ] in blocks."""

from __future__ import annotations

import math
from itertools import pairwise, product

from .geometry import add, dot, nearest_segment, scaled, sub
from .motion_check import _overlap

EPS = 1e-7


def center(box):
    return [(box[i] + box[i + 3]) / 2 for i in range(3)]


def box_axes(box):
    return center(box), [[(box[i + 3] - box[i]) / 2 if i == j else 0 for j in range(3)] for i in range(3)]


def touching(piece, target):
    """SAT also handles nonuniformly scaled parents and sheared child axes."""
    c, axes = piece
    p, h = target
    if any(abs(c[i] - p[i]) > h[i][i] + sum(abs(a[i]) for a in axes) + EPS for i in range(3)):
        return False
    # Use the same separating axes as motion-check, including boundary contact.
    return _overlap(piece, target, -EPS, separated=None) is not None


def first_contact(a, b, radius, box0, box1=None):
    """First fraction of a translating sphere intersecting a linearly moving AABB.

    Between successive crossings of a face the squared gap is quadratic.
    This tests the rounded corners, unlike intersecting a uniformly inflated box.
    """
    if box1 is None:
        box1 = box0
    if any(
        max(a[i], b[i]) + radius + EPS < min(box0[i], box1[i])
        or min(a[i], b[i]) - radius - EPS > max(box0[i + 3], box1[i + 3])
        for i in range(3)
    ):
        return None
    start = [a[i % 3] - box0[i] for i in range(6)]
    slope = [b[i % 3] - box1[i] - start[i] for i in range(6)]
    cuts = {0.0, 1.0}
    for d, v in zip(start, slope):
        if v and 0 < -d / v < 1:
            cuts.add(-d / v)
    for lo, hi in pairwise(sorted(cuts)):
        mid = (lo + hi) / 2
        aa = bb = 0.0
        cc = -(radius**2)
        for i in range(3):
            j = i if start[i] + mid * slope[i] < 0 else i + 3
            if j >= 3 and start[j] + mid * slope[j] <= 0:
                continue
            u = start[j] + lo * slope[j]
            v = slope[j]
            aa += v * v
            bb += u * v
            cc += u * u
        if cc <= 1e-13:
            return lo
        if aa and bb < 0:
            disc = bb * bb - aa * cc
            if disc >= -1e-13 * aa:
                t = cc / (-bb + math.sqrt(max(disc, 0)))
                if t <= hi - lo + 1e-12:
                    return min(hi, lo + t)
    return None


def _round_zone(shape, box):
    """Clip the player's box to the local height slab and project it onto XZ.

    For a disk/wedge the nearest candidate is the axis, a polygon edge or a
    wedge boundary. All pairwise chords include every edge of the projection.
    """
    pos, axes = shape["pos"], shape["axes"]
    h = shape["height"] / 2
    radius = shape["radius"] + EPS
    vertical = scaled(axes[1], h)
    if first_contact(sub(pos, vertical), add(pos, vertical), 0, box) is not None:
        return True
    vertices = []
    for signs in product((0, 3), repeat=3):
        v = [box[i + s] - pos[i] for i, s in enumerate(signs)]
        vertices.append([dot(v, row) for row in axes])
    pts = []
    for idx, (x, y, z) in enumerate(vertices):
        if abs(y) <= h + EPS:
            pts.append((x, z))
        for bit in (1, 2, 4):
            if idx & bit:
                continue
            X, Y, Z = vertices[idx | bit]
            for plane in (-h, h):
                if min(y, Y) < plane < max(y, Y):
                    f = (plane - y) / (Y - y)
                    pts.append((x + (X - x) * f, z + (Z - z) * f))
    angle = math.radians(shape.get("angle", 360)) / 2

    def inside(x, z):
        return math.hypot(x, z) <= radius and abs(math.atan2(x, z)) <= angle + 1e-9

    if any(inside(*p) for p in pts):
        return True
    for i, (x, z) in enumerate(pts):
        for X, Z in pts[:i]:
            if inside(*nearest_segment([0, 0], [x, z], [X, Z])):
                return True
            if angle >= math.pi:
                continue
            # Intersections with the two finite radial edges of a sector.
            dx, dz = X - x, Z - z
            for a in (-angle, angle):
                sx, sz = math.sin(a), math.cos(a)
                det = dx * sz - dz * sx
                if abs(det) > 1e-12:
                    t = (z * sx - x * sz) / det
                    r = (z * dx - x * dz) / det
                    if -EPS <= t <= 1 + EPS and -EPS <= r <= radius:
                        return True
    return False


def intersects(shape, box):
    kind = shape["kind"]
    pos = shape["pos"]
    radius = shape.get("radius", 0)
    if kind == "box":
        axes = [scaled(a, n / 2) for a, n in zip(shape["axes"], shape["size"], strict=True)]
        return touching((pos, axes), box_axes(box))
    if kind in ("cylinder", "sector"):
        return _round_zone(shape, box)
    if kind == "sweep":
        path = shape["path"]
        return (
            any(first_contact(a, b, radius, box) is not None for a, b in pairwise(path))
            or first_contact(pos, pos, radius, box) is not None
        )
    if kind in ("sphere", "capsule", "ray"):
        return first_contact(pos, shape.get("tip", pos), radius, box) is not None
    raise ValueError(f"Unsupported trace shape {kind}")
