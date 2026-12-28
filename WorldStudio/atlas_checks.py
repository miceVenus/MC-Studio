"""Conservative world-space test selection. A camera match requests evidence, not a visual verdict."""

import math
from itertools import pairwise

from .fixed import check, xyz


def box(value):
    check(
        isinstance(value, list)
        and len(value) == 6
        and xyz(value[:3])
        and xyz(value[3:])
        and all(a <= b for a, b in zip(value, value[3:])),
        "Expected an inclusive XYZ box [x,y,z,X,Y,Z]",
    )
    return value


def point(p):
    return (
        isinstance(p, list)
        and len(p) == 3
        and all(type(v) in (float, int) and abs(v) <= 30_000_000 for v in p)
    )


def registry(doc):
    check(isinstance(doc, dict) and doc.get("format") == "world-checks/1", "Expected world-checks/1")
    cases = doc.get("checks")
    check(isinstance(cases, list) and len(cases) <= 4096, "Invalid atlas check catalog")
    ids = set()
    for row in cases:
        check(isinstance(row, dict), "Expected a check object")
        title = row.get("title", "")
        check(isinstance(title, str) and len(title) <= 256, "Invalid check title")
        name = row.get("id")
        check(
            isinstance(name, str) and 0 < len(name) <= 128 and name not in ids,
            "Invalid or duplicate check ID",
        )
        ids.add(name)
        kind = row.get("kind")
        radius = row.get("radius", 0)
        check(type(radius) in (float, int) and 0 <= radius <= 512, "Invalid review radius")
        optional = {"id", "kind", "radius", "title"}
        extra = set(row) - optional
        if kind in ("area", "clearance", "support", "liquid", "structure", "combat", "portal"):
            check(extra == {"bounds"}, "Area checks require bounds only")
            box(row.get("bounds"))
        elif kind == "route":
            check(extra == {"path"}, "Route checks require a path only")
            path = row.get("path")
            check(
                isinstance(path, list) and 2 <= len(path) <= 1024 and all(map(point, path)), "Invalid route"
            )
        elif kind in ("sight", "camera"):
            check(
                extra <= {"eye", "target", "mode", "fov", "distance", "aspect"}, "Unexpected viewpoint fields"
            )
            a, b = row.get("eye"), row.get("target")
            check(point(a) and point(b) and math.dist(a, b) > 0, "Invalid observation points")
            check(row.get("mode", "first_person") in ("first_person", "free"), "Unknown camera mode")
            for k, lo, hi in (("fov", 1, 179), ("aspect", 0.1, 10), ("distance", 1, 8192)):
                if k in row:
                    check(type(row[k]) in (int, float) and lo <= row[k] <= hi, "Invalid " + k)
        else:
            check(False, "Unknown check kind")
    return cases


def intersects(a, b, lo, hi):
    near, far = 0.0, 1.0
    for anchor, end, low, high in zip(a, b, lo, hi):
        if end == anchor:
            if not low <= anchor <= high:
                return False
        else:
            t, u = (low - anchor) / (end - anchor), (high - anchor) / (end - anchor)
            near, far = max(near, min(t, u)), min(far, max(t, u))
            if near > far:
                return False
    return True


def in_view(row, lo, hi):
    # Bounding sphere against the view cone enclosing the rectangular frustum.
    eye, target = row["eye"], row["target"]
    distance = math.dist(eye, target)
    axis = [(b - a) / distance for a, b in zip(eye, target)]
    d = [(a + b) / 2 - o for a, b, o in zip(lo, hi, eye)]
    r = math.dist(lo, hi) / 2
    depth = sum(v * n for v, n in zip(d, axis))
    if depth + r < 0 or depth - r > row.get("distance", 512):
        return False
    radial = math.sqrt(max(0, sum(v * v for v in d) - depth * depth))
    slope = math.tan(math.radians(row.get("fov", 70)) / 2) * math.hypot(1, row.get("aspect", 16 / 9))
    return radial <= depth * slope + r * math.hypot(1, slope)


def hits(row, bounds):
    pad = row.get("radius", 0)
    lo, hi = [v - pad for v in bounds[:3]], [v + 1 + pad for v in bounds[3:]]
    kind = row["kind"]
    if kind == "camera":
        return in_view(row, lo, hi)
    if kind == "sight":
        return intersects(row["eye"], row["target"], lo, hi)
    if kind == "route":
        return any(intersects(a, b, lo, hi) for a, b in pairwise(row["path"]))
    region = row["bounds"]
    return all(low < b + 1 and a < high for low, high, a, b in zip(lo, hi, region, region[3:]))


def impact(cases, points):
    # A separate tight box per touched chunk keeps distant edits independent.
    ranges = {}
    for p in points:
        key = p[0] // 16, p[2] // 16
        bounds = ranges.setdefault(key, list(p) * 2)
        for i, v in enumerate(p):
            bounds[i] = min(bounds[i], v)
            bounds[i + 3] = max(bounds[i + 3], v)
    selected = []
    for row in cases:
        if any(hits(row, region) for region in ranges.values()):
            selected.append(row)
    return selected, list(ranges.values())


def ray(eye, target):
    """Traverse positive-length intersections with unit cells, excluding the target point."""
    cell = [math.floor(v) for v in eye]
    delta = [b - a for a, b in zip(eye, target)]
    direction = [1 if v > 0 else -1 for v in delta]
    gap = [abs(1 / v) if v else math.inf for v in delta]
    edge = [(c + (v > 0) - p) / v if v else math.inf for c, p, v in zip(cell, eye, delta)]
    t = 0
    while t < 1:
        boundary = min(edge)
        if boundary > t:
            yield tuple(cell)
        if boundary >= 1:
            break
        for axis in range(3):
            if edge[axis] <= boundary + 1e-12:
                cell[axis] += direction[axis]
                edge[axis] += gap[axis]
        t = boundary


def sight_report(store, selected, delta):
    """Check occupied voxels, without guessing transparency, slab shapes or render distance."""
    from .fixed import AIR

    updated = {tuple(row["at"]): row["after"] for row in delta}
    results = []
    budget = 65536
    for check_case in selected:
        if check_case["kind"] != "sight":
            continue
        row = {"id": check_case["id"], "before": None, "after": None, "scope": "voxel-only"}
        for p in ray(check_case["eye"], check_case["target"]):
            if budget <= 0 or any(not a <= v < a + n for a, n, v in zip(store.origin, store.size, p)):
                row["unknown"] = "outside" if budget > 0 else "budget"
                break
            budget -= 1
            old = store.voxel(list(p))
            if old["unknown"]:
                row["unknown"] = "template"
                break
            for phase, state in (("before", old["state"]), ("after", updated.get(p, old["state"]))):
                if row[phase] is None and state.split("[", 1)[0] not in AIR:
                    row[phase] = {"at": list(p), "state": state}
            if row["before"] and row["after"]:
                break
        results.append(row)
    return results
