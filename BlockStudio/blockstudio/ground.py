"""Deterministic vertical placement and reversible earthworks on an immutable terrain view."""

from __future__ import annotations

from collections import Counter, deque
from statistics import median_low

from .common import integer, items, keys, require, resource
from .compiler import Cell
from .navigation import FLOWERS, NO_FLOOR, _match, rect
from .physics import FLUIDS
from .state import parse
from .web_geometry import ROLES, footprint

SKIP = {"minecraft:" + rid for rid in FLOWERS | NO_FLOOR} | FLUIDS
PARTIAL = (
    "_slab",
    "_stairs",
    "_wall",
    "_fence",
    "_pane",
    "_trapdoor",
    "_carpet",
    "_leaves",
    "_door",
    "_sign",
    "_torch",
    "_bed",
    "_sapling",
    "_flower",
)


def _columns(scene, uid):
    """Use only declared bearing feet when support regions are present."""
    lowest = {}
    for (x, y, z), c in scene.grid.items():
        if not c.state.air:
            lowest[x, z] = min(y, lowest.get((x, z), y))
    for m in scene.markers.values():
        if m["kind"] == "region" and m["data"].get("purpose") in ("foundation", "entrance"):
            require(
                "to" in m
                and (
                    m["data"].get("role") in ROLES
                    if m["data"]["purpose"] == "foundation"
                    else "maxStep" in m["data"]
                ),
                "Expected a support region with role or entrance with maxStep",
                "fit_region",
                layer=uid,
                marker=m["uid"],
            )
    mask, _ = footprint(scene)
    if mask["coverage"] == "declared":
        feet = {(row["x"], row["z"]): row["bottom"] for row in mask["columns"] if row["role"] == "bearing"}
    else:
        feet = lowest
    require(feet, "Fitting needs solid bearing columns", "fit_support", layer=uid)
    return feet, set(lowest), mask["coverage"]


def _feather(seeds, occupied, radius):
    """Nearest bearing columns in deterministic taxicab rings. Do not cross a bridge or an overhang."""
    todo = deque((p, 0, p) for p in sorted(seeds))
    seen = set(occupied)
    while todo:
        (x, z), d, source = todo.popleft()
        if d == radius:
            continue
        for p in ((x - 1, z), (x, z - 1), (x, z + 1), (x + 1, z)):
            if p in seen:
                continue
            seen.add(p)
            require(len(seen) <= 1500000, "Terrain blend exceeds column budget", "limit")
            todo.append((p, d + 1, source))
            yield p, d + 1, source


def fit_ground(level, scene, uid, at, options, *, world=False):
    """Return adjusted origin and terrain edits, without mutating either input."""
    keys(options, "method search max_shift max_fill max_cut blend fill surface ground protect")
    method = options.get("method", "median")
    require(
        method in ("median", "highest", "lowest", "fixed"),
        "Unknown terrain fit method",
        "fit_method",
        layer=uid,
    )
    search = integer(options.get("search", 16), 1, 128)
    move = integer(options.get("max_shift", search), 0, 128)
    fill_limit = integer(options.get("max_fill", 8), 0, 128)
    cut_limit = integer(options.get("max_cut", 4), 0, 128)
    radius = integer(options.get("blend", 0), 0, 32)
    ground = {resource(rid) for rid in items(options.get("ground", []))}
    fill = parse(options["fill"]) if "fill" in options else None
    surface = parse(options["surface"]) if "surface" in options else None
    for state in (fill, surface):
        if state is not None:
            require(
                not state.air and state.id not in SKIP and not state.id.endswith(PARTIAL),
                "Use solid foundation and surface blocks",
                "fit_material",
                layer=uid,
                block=str(state),
            )
            level.check_state(state)
    protected = [rect(level, r, world) for r in items(options.get("protect", []))]
    require(len(protected) <= 128, "Too many protected volumes", "limit", layer=uid)
    x0, y0, z0 = at
    sx, sy, sz = level.size
    feet, occupied, source = _columns(scene, uid)
    occupied = {(x + x0, z + z0) for x, z in occupied}
    feet = {(x + x0, z + z0): y + y0 for (x, z), y in feet.items()}

    def soil(c):
        if not c or c.state.air or c.nbt is not None:
            return False
        rid = c.state.id
        return rid not in SKIP and not rid.endswith(PARTIAL) and (not ground or rid in ground)

    def ground_at(x, z, nominal):
        if 0 <= x < sx and 0 <= z < sz:
            for y in range(min(sy - 1, nominal + search - 1), max(-1, nominal - search - 2), -1):
                c = level.terrain.get((x, y, z))
                if c and not c.state.air:
                    if soil(c):
                        return y, c.state
                    break
        return None

    samples = {}
    for (x, z), y in sorted(feet.items()):
        sample = ground_at(x, z, y)
        require(
            sample is not None,
            "Missing or unsafe ground below bearing column",
            "fit_ground",
            layer=uid,
            world=level.world((x, y, z)),
            search=search,
            hint="Adjust search or ground IDs, or declare a bridge/overhang instead of a bearing column.",
        )
        samples[x, z] = sample
    shifts = [samples[p][0] + 1 - y for p, y in feet.items()]
    dy = {"highest": max, "lowest": min, "median": median_low, "fixed": lambda _: 0}[method](shifts)
    require(
        abs(dy) <= move,
        "Required terrain shift exceeds max_shift",
        "fit_shift",
        layer=uid,
        shift=dy,
        limit=move,
    )

    edits = {}
    skipped = Counter()
    counts = Counter()
    examples = []

    def grade(x, z, sample, target, ring):
        old, state = sample
        change = target - old
        if change == 0 and ring:
            return
        limit = fill_limit if change > 0 else cut_limit

        def reject(code, y):
            if ring:
                skipped[code] += 1
                return
            require(
                False,
                "Foundation cannot be blended safely",
                "fit_conflict",
                layer=uid,
                world=level.world((x, y, z)),
                reason=code,
                delta=change,
                limit=limit,
            )

        # A preceding tunnel/aperture may have removed the surface we sampled.
        # A bearing foot must keep its final support even if no earthwork is needed.
        rest = (x, min(target, old), z)
        if level.grid.get(rest) is not level.terrain.get(rest):
            return reject("support_changed", rest[1])
        if not ring:
            under = scene.grid.get((x - x0, target - y0 - dy, z - z0))
            if under and under.state.air:
                return reject("explicit_air_below_foot", target)
        if change == 0:
            return
        if abs(change) > limit:
            return reject("max_fill" if change > 0 else "max_cut", target)
        if not 0 <= target < sy:
            return reject("bounds", target)
        if change < 0 and not soil(level.terrain.get((x, target, z))):
            return reject("unsupported_after_cut", target)
        cut = change < 0
        ops = {}
        for y in range(min(old, target) + 1, max(old, target) + 1):
            p = x, y, z
            c = level.terrain.get(p)
            if (cut and not soil(c)) or (not cut and c and not c.state.air):
                return reject("unsafe_material", y)
            ops[p] = parse("minecraft:air") if cut else (surface or state) if y == target else (fill or state)
        if cut and surface and ring:
            ops[x, target, z] = surface
        for p in ops:
            if level.grid.get(p) is not level.terrain.get(p):
                return reject("another_layer", p[1])
            if any(_match(p, box) for box in protected):
                return reject("protected", p[1])
        require(len(edits) + len(ops) <= 4194304, "Too many terrain edits", "limit", layer=uid)
        for p, s in ops.items():
            edits[p] = Cell(s, uid, node=uid + "/@ground")
        counts["cut" if cut else "fill"] += abs(change)
        if ring:
            counts["blend_columns"] += 1
        if len(examples) < 8:
            examples.append(
                {"from": level.world((x, old, z)), "to": level.world((x, target, z)), "ring": ring}
            )

    targets = {p: y + dy - 1 for p, y in feet.items()}
    for (x, z), sample in samples.items():
        grade(x, z, sample, targets[x, z], 0)
    if radius:
        for (x, z), d, key in _feather(feet, occupied, radius):
            sample = ground_at(x, z, feet[key])
            if not sample:
                skipped["no_safe_ground"] += 1
                continue
            delta = targets[key] - sample[0]
            # Half-up rounding makes a one-block lip fade instead of biasing cuts.
            distance = (abs(delta) * (radius + 1 - d) + (radius + 1) // 2) // (radius + 1)
            grade(x, z, sample, sample[0] + (distance if delta > 0 else -distance), d)
    info = {
        "shift": dy,
        "method": method,
        "support": source,
        "columns": len(samples),
        "ground_y": [
            min(v[0] for v in samples.values()) + level.origin[1],
            max(v[0] for v in samples.values()) + level.origin[1],
        ],
        "fill": counts["fill"],
        "cut": counts["cut"],
        "blend_columns": counts["blend_columns"],
        "skipped": dict(skipped),
        "examples": examples,
    }
    return (x0, y0 + dy, z0), edits, info, protected
