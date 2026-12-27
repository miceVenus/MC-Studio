"""Triangle-box SAT rasterisation, ray filling and shape-aware palette fitting."""

from __future__ import annotations

import hashlib
import math
from collections import Counter, defaultdict
from functools import lru_cache
from pathlib import Path

from .assets import Assets
from .catalog import COLOR, Catalog
from .common import FORMAT, MAX_VOLUME, integer, items, keys, number, require, resource
from .model import triangles
from .state import State, parse
from .texture import Texture

EPS = 1e-8


def _dot(v, w):
    return v[0] * w[0] + v[1] * w[1] + v[2] * w[2]


def _sub(v, w):
    return v[0] - w[0], v[1] - w[1], v[2] - w[2]


def _cross(v, w):
    return (v[1] * w[2] - v[2] * w[1], v[2] * w[0] - v[0] * w[2], v[0] * w[1] - v[1] * w[0])


def _raster(points, shape, work):
    """Walk the narrow band at a triangle's dominant projection, even for long diagonal faces."""
    a, b, c = points
    ab, ac, bc = _sub(b, a), _sub(c, a), _sub(c, b)
    normal = _cross(ab, ac)
    area = _dot(normal, normal)
    if area < 1e-20:
        return
    w = max(range(3), key=lambda k: abs(normal[k]))
    u, v = (w + 1) % 3, (w + 2) % 3
    bounds = []
    for size, axis in zip(shape, zip(*points)):
        start = min(size - 1, max(0, math.floor(min(axis) + EPS)))
        end = max(start, min(size - 1, math.ceil(max(axis) - EPS) - 1))
        bounds.append((start, end))
    # Three box axes tested by the bounds. The remaining ten axes are the
    # triangle normal and cross products of each edge with the three box axes.
    planes = []
    for edge in (ab, ac, bc):
        for axis in ((1, 0, 0), (0, 1, 0), (0, 0, 1)):
            n = _cross(edge, axis)
            r = sum(map(abs, n)) * 0.5
            if r < 1.0e-12:
                continue
            vals = [_dot(p, n) for p in points]
            planes.append((n, min(vals) - r - EPS * r, max(vals) + r + EPS * r))
    # A plane crossing only the edge of a cell is assigned to its neighbour.
    # Planes parallel to a grid face still occupy one, never two, cell layers.
    d = _dot(a, normal)
    r = sum(map(abs, normal)) * 0.5
    span = r / abs(normal[w])
    point = [0] * 3
    work[0] += (bounds[u][1] - bounds[u][0] + 1) * (bounds[v][1] - bounds[v][0] + 1)
    require(work[0] <= 60_000_000, "Projection exceeds raster budget. Lower the resolution.", "limit")
    for x in range(bounds[u][0], bounds[u][1] + 1):
        point[u] = x
        for y in range(bounds[v][0], bounds[v][1] + 1):
            point[v] = y
            z = (d - normal[u] * (x + 0.5) - normal[v] * (y + 0.5)) / normal[w] - 0.5
            lo = max(bounds[w][0], math.ceil(z - span - EPS))
            hi = min(bounds[w][1], math.floor(z + span + EPS))
            for t in range(lo, hi + 1):
                point[w] = t
                center = (point[0] + 0.5, point[1] + 0.5, point[2] + 0.5)
                dist = _dot(normal, center) - d
                if span > 0.50000001 and abs(dist) >= r * (1 - EPS):
                    continue
                if any(not lower <= _dot(n, center) <= upper for n, lower, upper in planes):
                    continue
                delta = _sub(center, a)
                b1 = _dot(_cross(delta, ac), normal) / area
                b2 = _dot(_cross(ab, delta), normal) / area
                weights = [max(0.0, k) for k in (1.0 - b1 - b2, b1, b2)]
                total = sum(weights)
                weights = tuple(k / total for k in weights)
                # Compare distance to the clamped surface sample, including
                # tangential distance at triangles sharing a material seam.
                gap = sum((delta[j] - ab[j] * weights[1] - ac[j] * weights[2]) ** 2 for j in range(3))
                yield tuple(point), gap, weights


def _crossings(tri, points, shape, work, columns):
    """Cast vertical centre rays with a common sub-epsilon offset for shared edges."""
    a, b, c = points
    ab, ac = _sub(b, a), _sub(c, a)
    det = ab[0] * ac[2] - ab[2] * ac[0]
    if abs(det) < 1.0e-14:
        return
    xr, zr = (
        range(
            max(0, math.ceil(min(p[k] for p in points) - 0.5 - EPS)),
            min(shape[k], math.floor(max(p[k] for p in points) - 0.5 + EPS) + 1),
        )
        for k in (0, 2)
    )
    work[0] += len(xr) * len(zr)
    require(work[0] <= 60_000_000, "Projection exceeds raster budget. Lower the resolution.", "limit")
    for x in xr:
        dx = x + 0.5 + EPS * 0.713 - a[0]
        for z in zr:
            dz = z + 0.5 + EPS * 0.377 - a[2]
            u = (dx * ac[2] - dz * ac[0]) / det
            v = (dz * ab[0] - dx * ab[2]) / det
            if u < 0 or v < 0 or u + v > 1:
                continue
            h = a[1] + u * ab[1] + v * ac[1]
            color = tri.sample((1 - u - v, u, v))
            if color is not None:
                columns[x, z].append((h, tri.material, color))
                work[1] += 1
                require(work[1] <= MAX_VOLUME, "Too many mesh intersections", "limit")


def _interior(columns, shape):
    """Even-odd fill keeps cavities empty and avoids stair artefacts at vertical faces."""
    for (x, z), hits in columns.items():
        hits.sort()
        require(
            len(hits) % 2 == 0,
            "Open or cut-out surface. Use shell mode or close the mesh.",
            "open_mesh",
            column=[x, z],
            intersections=len(hits),
        )
        for low, high in zip(hits[::2], hits[1::2]):
            if high[0] - low[0] < EPS:
                continue
            start = max(0, math.ceil(low[0] - 0.5 - EPS))
            end = min(shape[1] - 1, math.floor(high[0] - 0.5 + EPS))
            for y in range(start, end + 1):
                side = low if y + 0.5 - low[0] < high[0] - y - 0.5 else high
                yield (x, y, z), side


def _shapes(state, partial):
    props = dict(state.properties)
    if partial and state.id.endswith("_slab"):
        for half, mask in (("bottom", 15), ("top", 240)):
            if props.get("type", half) == half:
                yield mask, State.make(state.id, {**props, "type": half})
        if props.get("type") == "double":
            yield 255, state
    elif partial and state.id.endswith("_stairs"):
        for half in ("bottom", "top"):
            for facing, part in (("north", 3), ("south", 12), ("east", 10), ("west", 5)):
                if props.get("half", half) != half or props.get("facing", facing) != facing:
                    continue
                require(
                    props.get("shape", "straight") == "straight",
                    "Partial fitting requires straight stairs",
                    "mesh",
                )
                mask = 15 | (part << 4) if half == "bottom" else 240 | part
                yield (
                    mask,
                    State.make(state.id, {**props, "half": half, "facing": facing, "shape": "straight"}),
                )
    else:
        yield 255, state


def _palette(palette, catalog, sources, strict, partial):
    from .preview import shade

    options = defaultdict(list)
    colors = {}
    require(1 <= len(items(palette)) <= 512, "Use 1–512 block choices", "mesh")
    with Assets(sources) as assets:
        for rule in palette:
            if isinstance(rule, str):
                rule = {"state": rule}
            keys(rule, "state color material", "state")
            state = parse(rule["state"])
            require(not state.air, "Palette requires non-air blocks", "mesh")
            info = catalog.physical(state)
            color = rule.get("color")
            source = "palette"
            if color is None and assets.layers:
                try:
                    geo = assets.resolve(state.id, info["state"])
                    i = Counter(face[2] for face in geo).most_common(1)[0][0]
                    name = list(assets.indices)[i]
                    color = "#%02x%02x%02x" % Texture(assets.binary("textures", name, "png")).average()
                    source = name
                except (KeyError, ValueError, IndexError, OSError, TypeError, AttributeError):
                    pass
            if color is None:
                color = info.get("color", shade(state.id, info))
                source = "catalog" if "color" in info else "estimate"
            require(
                isinstance(color, str) and COLOR.fullmatch(color), "Expected #rrggbb palette color", "mesh"
            )
            rgb = tuple(bytes.fromhex(color[1:]))
            material = rule.get("material", "")
            require(isinstance(material, str), "Expected a mesh material name", "mesh")
            colors[str(state)] = {"color": color, "source": source}
            forms = list(_shapes(state, partial))
            require(forms, "Invalid stair or slab properties", "mesh", block=str(state))
            for mask, choice in forms:
                if strict or catalog.blocks:
                    known = catalog.check(choice)
                    require(known or not strict, f"No validated properties for {choice}", "unverified_state")
                options[material].append((mask, str(choice), rgb))

    @lru_cache(65536)
    def select(material, mask, color):
        allowed = options.get(material, options.get(""))
        require(allowed, "No matching palette rule or fallback block", "mesh", material=material)

        def score(form):
            occupied, _, ink = form
            r, g, b = (a - c for a, c in zip(color, ink))
            return 26000 * (occupied ^ mask).bit_count() + (0.85 * r * r + 1.35 * g * g + 0.8 * b * b)

        return min(allowed, key=score)[1]

    return select, colors


def voxelize(
    path,
    id,
    *,
    resolution=None,
    voxel_size=None,
    solid=False,
    partial=False,
    up="y",
    palette=None,
    assets=(),
    catalog=None,
    strict=False,
):
    """Return (editable scene, conversion report) for a local static mesh."""
    resource(id)
    require(up in ("y", "z"), "up must be y or z", "mesh")
    require(resolution is None or voxel_size is None, "Choose resolution or voxel_size, not both", "mesh")
    if palette is None:
        palette = ["minecraft:stone"]
    select, colors = _palette(palette, catalog or Catalog(), assets, strict, partial)
    mesh = triangles(path)

    def orient(p):
        return p if up == "y" else (p[0], p[2], -p[1])

    bounds = [[math.inf, -math.inf] for k in range(3)]
    for tri in mesh:
        for p in tri.vertices:
            for pair, x in zip(bounds, orient(p)):
                pair[0] = min(pair[0], number(x))
                pair[1] = max(pair[1], x)
    length = max(b - a for a, b in bounds)
    require(math.isfinite(length) and length > 0, "No model extent", "mesh")
    if voxel_size is not None:
        require(number(voxel_size) > 0, "Voxel size must be positive", "mesh")
        scale = 1.0 / voxel_size
    else:
        scale = integer(48 if resolution is None else resolution, 1, 1024) / length
    size = tuple(max(1, math.ceil((b - a) * scale - EPS)) for a, b in bounds)
    require(max(size) <= 1024, "Mesh would exceed 1024 blocks. Increase voxel size.", "limit")
    factor = 2 if partial else 1
    shape = tuple(k * factor for k in size)
    if solid:
        require(
            math.prod(shape) <= MAX_VOLUME * 4 and math.prod(size) <= MAX_VOLUME,
            "Solid fill exceeds voxel budget. Lower resolution.",
            "limit",
        )
    surface = {}
    work = [0, 0]
    columns = defaultdict(list)
    for tri in mesh:
        points = [
            tuple((x - ab[0]) * scale * factor for x, ab in zip(orient(v), bounds)) for v in tri.vertices
        ]
        if solid:
            _crossings(tri, points, shape, work, columns)
            continue
        for p, gap, weights in _raster(points, shape, work):
            if p in surface and surface[p][0] <= gap:
                continue
            color = tri.sample(weights)
            if color is not None:
                surface[p] = (gap, tri.material, color)
        require(len(surface) <= MAX_VOLUME, "Surface too large. Lower resolution.", "limit")
    require(surface or columns, "Model has no visible triangles at this resolution", "mesh")
    batches = defaultdict(list)
    counts = Counter()

    def emit(point, material, mask, color):
        state = select(material, mask, color)
        counts[state] += 1
        batches[material].append((point, state))

    samples = _interior(columns, shape) if solid else surface.items()
    if partial:
        cells = {}
        for (x, y, z), (_, material, color) in samples:
            key = x // 2, y // 2, z // 2
            record = cells.setdefault(key, [0, {}])
            record[0] |= 1 << ((y % 2) * 4 + (z % 2) * 2 + (x % 2))
            acc = record[1].setdefault(material, [0, 0, 0, 0])
            acc[3] += 1
            for k, c in enumerate(color):
                acc[k] += c
        for point, (mask, by_material) in cells.items():
            material = max(by_material, key=lambda m: by_material[m][3])
            totals = by_material[material]
            emit(point, material, mask, tuple(round(c / totals[3]) for c in totals[:3]))
    else:
        for point, (_, material, color) in samples:
            emit(point, material, 255, color)
    require(counts, "No enclosed volume. Increase resolution or use shell mode.", "mesh")
    groups = []
    materials = []
    for mat, rows in sorted(batches.items()):
        name = "mesh_" + hashlib.sha256(mat.encode("utf8")).hexdigest()[:16]
        states = sorted({s for _, s in rows})
        ids = {s: i for i, s in enumerate(states)}
        blocks = [[*point, ids[s]] for point, s in sorted(rows)]
        groups.append(
            {
                "op": "group",
                "name": name,
                "uid": name,
                "nodes": [{"op": "stamp", "uid": "surface", "palette": states, "blocks": blocks}],
            }
        )
        materials.append({"material": mat, "group": name, "blocks": len(blocks), "palette": states})
    scene = {"format": FORMAT, "id": id, "size": list(size), "title": Path(path).stem, "nodes": groups}
    return scene, {
        "triangles": len(mesh),
        "voxel_size": 1.0 / scale,
        "source_bounds": bounds,
        "up": up,
        "solid": solid,
        "partial": partial,
        "materials": materials,
        "counts": dict(sorted(counts.items())),
        "colors": colors,
        "surface_samples": work[1] if solid else len(surface),
    }
