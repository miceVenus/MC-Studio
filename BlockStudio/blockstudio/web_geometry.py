"""WEB paths and patches in continuous block coordinates, with a single origin at the template corner."""

from __future__ import annotations

import math
from bisect import bisect_right
from collections import defaultdict
from itertools import pairwise

from .common import integer, number, require
from .sculpt import _bernstein, _curve, _mix
from .state import add, corners
from .web_io import check, context, fail

GEOMETRY = "web-geometry/1"
CENTER = (0.5, 0.5, 0.5)
ROLES = ("bearing", "bridge", "overhang")


def finite(v):
    return type(v) in (int, float) and abs(v) <= 1e100 and math.isfinite(v)


def vector(v):
    return isinstance(v, (list, tuple)) and len(v) == 3 and all(finite(n) for n in v)


def polyline(uid, points, *, closed=False, method="polyline"):
    """Return a sampled path with strictly increasing cumulative lengths. A loop ends at point zero."""
    require(
        isinstance(uid, str) and uid.strip() and type(closed) is bool,
        "Invalid path ID or closure flag",
        "web_path",
    )
    unique = []
    for i, p in enumerate(points):
        require(vector(p), "Expected finite path coordinate", "web_path", uid=uid, index=i)
        if not unique or math.dist(p, unique[-1]) > 1e-10:
            unique.append(list(p))
        require(len(unique) <= 250_000, "Path is too large to exchange", "limit", uid=uid)
    if len(unique) < 2:
        fail(
            "geometry.json",
            f"paths[{uid}].points",
            "two distinct points",
            unique,
            "Move a control point or remove the zero-length path.",
            "web_path",
        )
    if closed:
        if math.dist(unique[0], unique[-1]) <= 1e-10:
            unique[-1] = unique[0].copy()
        else:
            unique.append(unique[0].copy())
    steps = [math.dist(a, b) for a, b in pairwise(unique)]
    arc = [0]
    for step in steps:
        require(arc[-1] + step > arc[-1], "Insufficient path precision", "web_path", uid=uid)
        arc.append(arc[-1] + step)
    return {
        "uid": uid,
        "points": unique,
        "closed": closed,
        "arcLength": arc,
        "sampling": {"method": method, "maxSegmentLength": max(steps), "units": "block"},
    }


def _validate_path(path, field="path", size=None):
    file = "geometry.json"
    with context(file, field):
        uid = path["uid"]
        pts = path["points"]
        if not isinstance(pts, (list, tuple)):
            fail(file, field + ".points", "array", type(pts).__name__)
        if size is not None:
            for i, p in enumerate(pts):
                if not vector(p) or any(v < 0 or v > s for v, s in zip(p, size)):
                    fail(file, f"{field}.points[{i}]", {"min": [0, 0, 0], "max": size}, p)
        reference = polyline(uid, pts, closed=path["closed"])
        check(
            file,
            field + ".points",
            len(pts),
            len(reference["points"]),
            "Remove repeated consecutive points. Close a loop by repeating the first point at the end.",
        )
        arc = path.get("arcLength")
        if not isinstance(arc, list) or len(arc) != len(pts):
            fail(file, field + ".arcLength", f"{len(pts)} cumulative lengths", arc)
        for i, (a, b) in enumerate(zip(reference["arcLength"], arc)):
            if (
                not finite(b)
                or (i == 0 and b != 0)
                or not math.isclose(a, b, rel_tol=1e-10, abs_tol=1e-10 if size is not None else 1e-7)
                or (i and arc[i - 1] >= b)
            ):
                fail(
                    file,
                    f"{field}.arcLength[{i}]",
                    a,
                    b,
                    "Recompute cumulative Euclidean distances in blocks.",
                )
        if size is not None:
            sampling = path["sampling"]
            check(file, field + ".sampling.units", "block", sampling.get("units"))
            check(
                file,
                field + ".sampling.maxSegmentLength",
                reference["sampling"]["maxSegmentLength"],
                sampling.get("maxSegmentLength"),
            )
            if not isinstance(sampling.get("method"), str) or not sampling["method"]:
                fail(file, field + ".sampling.method", "name of sampling method", sampling.get("method"))


def sample_path(path, distance):
    """Sample a supplied WEB path by arc length in blocks. Open paths clamp and closed paths wrap."""
    _validate_path(path)
    d = number(distance)
    arc, points = path["arcLength"], path["points"]
    d = d % arc[-1] if path["closed"] else max(0, min(d, arc[-1]))
    i = min(len(arc) - 2, max(0, bisect_right(arc, d) - 1))
    t = (d - arc[i]) / (arc[i + 1] - arc[i])
    return [x + (y - x) * t for x, y in zip(points[i], points[i + 1])]


def _normal(a, b, c):
    x, y, z = (m - n for m, n in zip(b, a))
    u, v, w = (m - n for m, n in zip(c, a))
    return (y * w - z * v, z * u - x * w, x * v - y * u)


def _normals(uid, vertices, triangles):
    normals = [(0.0, 0.0, 0.0) for _ in vertices]
    for i, tri in enumerate(triangles):
        if (
            not isinstance(tri, (tuple, list))
            or len(tri) != 3
            or any(type(k) is not int or k < 0 or k >= len(vertices) for k in tri)
        ):
            fail(
                "geometry.json",
                f"surfaces[{uid}].triangles[{i}]",
                f"three vertex indices in [0,{len(vertices)})",
                tri,
            )
        n = _normal(*(vertices[k] for k in tri))
        if math.hypot(*n) < 1e-12:
            fail(
                "geometry.json",
                f"surfaces[{uid}].triangles[{i}]",
                "non-degenerate triangle",
                tri,
                "Separate coincident patch controls or omit this surface from WEB export.",
            )
        for k in tri:
            normals[k] = add(normals[k], n)
    result = []
    for i, n in enumerate(normals):
        length = math.hypot(*n)
        if length < 1e-12:
            fail("geometry.json", f"surfaces[{uid}].normals[{i}]", "non-zero normal", n)
        result.append([v / length for v in n])
    return result


def _patch(uid, node, pose, resolution):
    """Use the same tensor product and group frame as the voxel generator."""
    grid = node["grid"]
    vertices = []
    triangles = []
    n = resolution + 1
    for u in range(n):
        wu = _bernstein(len(grid[0]) - 1, u / resolution)
        band = [_mix(row, wu) for row in grid]
        for v in range(n):
            local = _mix(band, _bernstein(len(grid) - 1, v / resolution))
            vertices.append(list(add(pose.point(local), CENTER)))
            if u and v:
                i = u * n + v
                for tri in ([i - n - 1, i - n, i], [i - n - 1, i, i - 1]):
                    triangles.append(tri[::-1] if pose.flip else tri)
    return {
        "uid": uid,
        "vertices": vertices,
        "triangles": triangles,
        "normals": _normals(uid, vertices, triangles),
        "range": {"u": [0, 1], "v": [0, 1]},
        "resolution": [resolution, resolution],
        "method": "bezier",
    }


def bound_generators(scene):
    """Unnamed operations have positional IDs, so they cannot be external dependencies."""
    for uid, (_, node, _, pose) in sorted(scene.definitions.items()):
        if "uid" in node and node["op"] in ("curve", "surface"):
            yield uid, node, pose


def _marker_path(m):
    offset = m["data"].get("pointOffset", (0, 0, 0))
    if not vector(offset) or not all(0 <= v <= 1 for v in offset):
        fail("markers.json", f"markers[{m['uid']}].data.pointOffset", "within a unit block", offset)
    return polyline(
        m["uid"], (add(p, offset) for p in m["path"]), closed=m["data"].get("closed", False), method="marker"
    )


def footprint(scene):
    """Only declared support zones are certified. Undeclared solids such as decor are left unclassified."""
    zones = []
    entries = []
    for m in sorted(scene.markers.values(), key=lambda row: row["uid"]):
        if m["kind"] != "region":
            continue
        data = m["data"]
        purpose = data.get("purpose")
        if purpose not in ("foundation", "entrance"):
            continue
        lo, hi = corners(m["at"], m["to"])
        box = {"uid": m["uid"], "at": list(lo), "to": list(hi)}
        if purpose == "entrance":
            entries.append({**box, "maxStep": data["maxStep"]})
        else:
            zones.append({**box, "role": data["role"], "maxDrop": data.get("maxDrop", 0)})
    solids = defaultdict(list)
    if zones:
        for (x, y, z), c in scene.grid.items():
            if not c.state.air:
                solids[x, z].append(y)
    columns = {}
    for zone in zones:
        x0, y0, z0 = zone["at"]
        x1, y1, z1 = zone["to"]
        uid = zone["uid"]
        for z in range(z0, z1 + 1):
            for x in range(x0, x1 + 1):
                if (x, z) in columns:
                    fail(
                        "markers.json",
                        f"markers[{uid}].to",
                        "disjoint support zones",
                        {"other": columns[x, z]["markerUid"], "column": [x, z]},
                        "Assign one role to this footprint column.",
                        "web_foundation",
                    )
                bottom = min((y for y in solids[x, z] if y0 <= y <= y1), default=None)
                if bottom is None:
                    fail(
                        "markers.json",
                        f"markers[{uid}].at",
                        "a placed block inside the declared column",
                        {"column": [x, z], "y": [y0, y1]},
                        "Restrict the mask to occupied columns or restore the support block.",
                        "web_foundation",
                    )
                col_id = f"{uid}#{x - x0},{z - z0}"
                columns[x, z] = {
                    "uid": col_id,
                    "markerUid": uid,
                    "x": x,
                    "z": z,
                    "bottom": bottom,
                    "role": zone["role"],
                    "maxDrop": zone["maxDrop"],
                }
    return {
        "coverage": "declared" if zones else "unknown",
        "zones": zones,
        "columns": list(columns.values()),
    }, entries


def web_geometry(scene, *, dependencies=(), resolution=8):
    """Extract continuous local geometry from a WEB-validated scene without changing its NBT or marker data."""
    integer(resolution, 1, 64)
    paths = [_marker_path(m) for m in scene.markers.values() if m["kind"] == "path"]
    surfaces = []
    for uid, node, pose in bound_generators(scene):
        if node["op"] == "curve":
            points = [add(pose.point(p), CENTER) for p, _ in _curve(node)]
            paths.append(
                polyline(uid, points, closed=points[0] == points[-1], method=node.get("kind", "catmull"))
            )
        else:
            surfaces.append(_patch(uid, node, pose, resolution))
    foundation, entries = footprint(scene)
    result = {
        "format": GEOMETRY,
        "id": scene.id,
        "structureId": scene.id,
        "revision": scene.project_revision,
        "dependencies": list(dependencies),
        "space": "structure",
        "units": "block",
        "size": list(scene.size),
        "paths": sorted(paths, key=lambda p: p["uid"]),
        "surfaces": surfaces,
        "foundation": foundation,
        "entrances": entries,
    }
    validate_geometry(result, scene)
    return result


def validate_geometry(doc, scene):
    """Verify spatial consistency against a freshly assembled template, including marker-derived geometry."""
    file = "geometry.json"
    with context(file):
        for key, expected in (
            ("format", GEOMETRY),
            ("id", scene.id),
            ("structureId", scene.id),
            ("space", "structure"),
            ("units", "block"),
            ("size", list(scene.size)),
        ):
            check(file, key, expected, doc.get(key))
        paths = {m["uid"]: _marker_path(m) for m in scene.markers.values() if m["kind"] == "path"}
        used = {m["uid"] for m in scene.markers.values() if m["kind"] != "path"}
        for kind in ("paths", "surfaces"):
            if not isinstance(doc.get(kind), list):
                fail(file, kind, "array of geometry records", type(doc.get(kind)).__name__)
            for i, record in enumerate(doc[kind]):
                field = f"{kind}[{i}]"
                with context(file, field):
                    uid = record["uid"]
                    if not isinstance(uid, str) or not uid.strip() or uid in used:
                        fail(file, field + ".uid", "unique stable UID", uid)
                    used.add(uid)
                    if kind == "paths":
                        _validate_path(record, field, scene.size)
                        if uid in paths:
                            check(file, field, paths.pop(uid), record)
                        elif record["sampling"]["method"] == "marker":
                            fail(file, field + ".uid", "existing path marker", uid)
                        continue
                    res = record["resolution"]
                    if (
                        not isinstance(res, list)
                        or len(res) != 2
                        or any(type(r) is not int or not 1 <= r <= 64 for r in res)
                    ):
                        fail(file, field + ".resolution", "two subdivision counts in [1,64]", res)
                    check(file, field + ".range", {"u": [0, 1], "v": [0, 1]}, record["range"])
                    verts, tris = record["vertices"], record["triangles"]
                    check(file, field + ".vertices.length", (res[0] + 1) * (res[1] + 1), len(verts))
                    check(file, field + ".triangles.length", 2 * res[0] * res[1], len(tris))
                    for j, p in enumerate(verts):
                        if not vector(p) or any(v < 0 or v > s for v, s in zip(p, scene.size)):
                            fail(file, f"{field}.vertices[{j}]", "point inside template", p)
                    normals = _normals(uid, verts, tris)
                    check(file, field + ".normals.length", len(verts), len(record["normals"]))
                    for j, (a, b) in enumerate(zip(normals, record["normals"])):
                        if not vector(b) or math.dist(a, b) > 1e-7:
                            fail(file, f"{field}.normals[{j}]", a, b)
        if paths:
            fail(file, "paths", "one path for each path marker", {"missing": sorted(paths)})
        foundation, entries = footprint(scene)
        check(file, "foundation", foundation, doc.get("foundation"))
        check(file, "entrances", entries, doc.get("entrances"))
