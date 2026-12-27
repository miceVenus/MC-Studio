"""Read-only, six-neighbour integrity checks on packed columns and sparse level overlays."""

from __future__ import annotations

import re
from collections import Counter
from fnmatch import fnmatchcase
from pathlib import Path

from .analysis import _png
from .audit_view import page
from .common import integer, items, keys, mapping, require, save
from .compiler import name
from .level import LevelView
from .markers import digest
from .navigation import rect
from .state import ZERO, add, parse, pos, within
from .volume import PackedMap
from .web_io import publish

FORMAT = "blockstudio.integrity/1"
REPORT = "blockstudio.integrity-report/1"
DIRECTIONS = {
    "up": (0, 1, 0),
    "down": (0, -1, 0),
    "west": (-1, 0, 0),
    "east": (1, 0, 0),
    "north": (0, 0, -1),
    "south": (0, 0, 1),
}
DEFAULT_IGNORE = ["minecraft:water", "minecraft:lava"]
RUN = re.compile(b"[^\0]+")
CELL = re.compile(b"[^\0]")
GROUP = "ground_y anchors anchor_blocks include ignore"


def selector(patterns):
    """Glob IDs, or exact IDs with a subset of block properties."""
    tests = []
    for pattern in items(patterns):
        require(
            isinstance(pattern, str) and pattern, "Expected a block ID, glob or block state", "block_filter"
        )
        if "[" in pattern:
            s = parse(pattern)
            tests.append((s.id, s.properties))
        else:
            tests.append((pattern, ()))

    def selected(state):
        return any(
            fnmatchcase(state.id, pattern) and all(p in state.properties for p in props)
            for pattern, props in tests
        )

    return selected


def _point(scene, p):
    c = scene.grid.get(p) if within(p, scene.size) else None
    row = {"world": list(scene.world(p)), "block": str(c.state) if c else None}
    if c:
        row.update(group=c.group, node=c.node)
        if isinstance(scene, (LevelView, PackedMap)):
            row["layer"] = c.group.split("/")[0]
        if c.generated:
            row["generated"] = c.generated
    return row


class _Columns:
    """Classify the base palette once. Sparse overlay states need no free palette slots."""

    def __init__(self, scene):
        self.size = scene.size
        self.base = scene if isinstance(scene, PackedMap) else getattr(scene, "base", None)
        self.edits = {}
        self.states = set(self.base.palette if self.base else ())
        if isinstance(scene, PackedMap):
            return
        cells = scene._effective() if isinstance(scene, LevelView) else scene.grid.items()
        for (x, y, z), c in cells:
            self.states.add(c.state)
            self.edits.setdefault(z * self.size[0] + x, []).append((y, c.state))

    def masks(self, flags):
        sx, h, sz = self.size
        base = self.base
        empty = bytes(h)
        if base:
            table = bytes(flags[s] for s in base.palette).ljust(256, b"\0")
            data = base.voxels
        for i in range(sx * sz):
            col = data[i * h : i * h + h].translate(table) if base else empty
            changed = self.edits.get(i)
            if changed:
                col = bytearray(col)
                for y, state in changed:
                    col[y] = flags[state]
            yield col


class _Part:
    """Only representatives touching the current Z row survive a row boundary."""

    __slots__ = ("parent", "size", "x0", "x1", "z0", "z1", "lo", "hi", "fixed", "samples")

    def __init__(self, x, z, lo, hi, fixed, samples):
        self.parent = None
        self.size = hi - lo
        self.x0 = self.x1 = x
        self.z0 = self.z1 = z
        self.lo, self.hi = lo, hi - 1
        self.fixed = fixed
        self.samples = samples

    def root(self):
        p = self
        while p.parent is not None:
            if p.parent.parent is not None:
                p.parent = p.parent.parent
            p = p.parent
        return p

    def join(self, b, limit):
        a, b = self.root(), b.root()
        if a is b:
            return a
        if a.size < b.size:
            a, b = b, a
        b.parent = a
        a.size += b.size
        a.fixed |= b.fixed
        a.x0, a.x1 = min(a.x0, b.x0), max(a.x1, b.x1)
        a.z0, a.z1 = min(a.z0, b.z0), max(a.z1, b.z1)
        a.lo, a.hi = min(a.lo, b.lo), max(a.hi, b.hi)
        if not a.fixed and len(a.samples) < limit:
            a.samples.extend(b.samples[: limit - len(a.samples)])
        return a


def _components(scene, columns, cfg, area, world, samples, emit, heights):
    """Find connected runs across X and Z. Intervals are half-open, so diagonals never join."""
    include = selector(cfg.get("include", ["*"]))
    ignore = selector(cfg.get("ignore", DEFAULT_IGNORE))
    anchors = selector(cfg.get("anchor_blocks", []))
    flags = {s: 0 if s.air or not include(s) or ignore(s) else 2 if anchors(s) else 1 for s in columns.states}
    points = {}
    for value in items(cfg.get("anchors", [])):
        p = scene.local(pos(value)) if world else pos(value)
        c = scene.grid.get(p) if within(p, scene.size) else None
        require(
            c and flags[c.state],
            "Anchor must be a block included by this group",
            "anchor",
            world=scene.world(p),
            group=cfg["id"],
        )
        points.setdefault((p[0], p[2]), set()).add(p[1])
    ground = cfg.get("ground_y", scene.origin[1] if world else 0)
    ground = -1 if ground is None else integer(ground) - (scene.origin[1] if world else 0)
    sx, h, sz = columns.size
    (x0, y0, z0), (x1, y1, z1) = area
    previous = [[] for _ in range(sx)]
    active = {}
    total = anchored = loose = blocks = visible = 0
    stream = columns.masks(flags)
    for z in range(sz + 1):
        left = []
        current = {}
        if z < sz:
            for x in range(sx):
                col = next(stream)
                spans = []
                front = previous[x]
                i = j = 0
                for m in RUN.finditer(col):
                    lo, hi = m.span()
                    fixed = lo <= ground or col.find(b"\2", lo, hi) >= 0
                    if points and not fixed:
                        fixed = any(lo <= y < hi for y in points.get((x, z), ()))
                    seen = []
                    if not fixed and x0 <= x <= x1 and z0 <= z <= z1 and hi > y0 and lo <= y1:
                        seen = [(x, y, z) for y in range(max(lo, y0), min(hi, y1 + 1, max(lo, y0) + samples))]
                    part = _Part(x, z, lo, hi, fixed, seen)
                    active[part] = None
                    while i < len(left) and left[i][1] <= lo:
                        i += 1
                    while j < len(front) and front[j][1] <= lo:
                        j += 1
                    for neighbours, k in ((left, i), (front, j)):
                        while k < len(neighbours) and neighbours[k][0] < hi:
                            part = part.join(neighbours[k][2], samples)
                            k += 1
                    spans.append((lo, hi, part))
                if heights is not None and spans:
                    heights[z * sx + x] = max(heights[z * sx + x], 1 + 254 * spans[-1][1] // h)
                left = previous[x] = spans
            for spans in previous:
                for i, (lo, hi, p) in enumerate(spans):
                    root = p.root()
                    spans[i] = (lo, hi, root)
                    current[root] = None
        for p in active:
            if p.parent is not None or p in current:
                continue
            total += 1
            if p.fixed:
                anchored += 1
            else:
                loose += 1
                blocks += p.size
                if p.samples:
                    visible += 1
                    emit("floating", cfg["id"], p.samples, p.size, (p.x0, p.lo, p.z0), (p.x1, p.hi, p.z1))
        active = current
    return {
        "id": cfg["id"],
        "components": total,
        "anchored": anchored,
        "unanchored": loose,
        "unanchored_blocks": blocks,
        "reported": visible,
    }


def _supports(scene, columns, rules, area, ignore, emit):
    """Check attachments separately: a wall touching a flower cannot support its base."""
    (x0, y0, z0), (x1, y1, z1) = area
    sx = columns.size[0]
    skipped = selector(ignore)
    compiled = []
    by_state = {s: [] for s in columns.states}
    for rule in rules:
        keys(rule, "id match direction accept through deny clearance", "id match")
        ident = name(rule["id"])
        direction = rule.get("direction", "down")
        require(
            isinstance(direction, str) and direction in DIRECTIONS, "Invalid support direction", rule=ident
        )
        match = selector(rule["match"])
        hit = selector(rule.get("accept", ["*"]))
        deny = selector(rule.get("deny", []))
        relay = selector(rule.get("through", []))
        clear = integer(rule.get("clearance", 0), 0, 256)
        stats = {"id": ident, "checked": 0, "failed": 0}
        compiled.append(stats)
        for s in columns.states:
            if not s.air and match(s):
                by_state[s].append((stats, DIRECTIONS[direction], hit, deny, relay, clear, "accept" in rule))
    if not any(by_state.values()):
        return compiled
    flags = {s: int(bool(r)) for s, r in by_state.items()}
    for i, col in enumerate(columns.masks(flags)):
        z, x = divmod(i, sx)
        if not (x0 <= x <= x1 and z0 <= z <= z1):
            continue
        for m in CELL.finditer(col, y0, y1 + 1):
            p = (x, m.start(), z)
            state = scene.grid.get(p).state
            for stats, d, hit, deny, relay, clear, explicit in by_state[state]:
                stats["checked"] += 1
                q = add(p, d)
                kind = None
                while within(q, scene.size):
                    c = scene.grid.get(q)
                    if not c or c.state.air or not relay(c.state):
                        break
                    q = add(q, d)
                else:
                    c = None
                if (
                    not c
                    or c.state.air
                    or not hit(c.state)
                    or deny(c.state)
                    or (not explicit and skipped(c.state))
                ):
                    kind = "unsupported"
                else:
                    for j in range(1, clear + 1):
                        q = add(p, (0, j, 0))
                        c = scene.grid.get(q)
                        if not within(q, scene.size) or (c and not c.state.air):
                            kind = "clearance"
                            break
                if kind:
                    stats["failed"] += 1
                    emit(kind, stats["id"], [p], 1, p, p, q)
    return compiled


COLORS = {"floating": "#ff576d", "unsupported": "#ffbc45", "clearance": "#37d3ff"}


def render_issues(report, output=None, *, scale=None, heights=None, pins=None):
    """Top-down RGB PNG. World X increases right and Z down. Marks samples, not full footprints."""
    require(report.get("format") == REPORT, "Expected an integrity report", "version")
    sx, _, sz = pos(report["source"]["size"], lo=1, hi=1024)
    ox, _, oz = report["source"]["origin"]
    if scale is None:
        scale = max(1, min(12, 1024 // max(sx, sz)))
    scale = integer(scale, 1, 32)
    width, height = sx * scale, sz * scale
    require(width * height <= 4194304, "Issue map too large", "limit")
    if pins is None:
        pins = bytearray(sx * sz)
        for row in report["issues"]:
            x, _, z = row["world"]
            pins[(z - oz) * sx + x - ox] = list(COLORS).index(row["kind"]) + 1
    rows = []
    # Shade the two incoming slopes from the northwest. Keep height cues
    # legible on deep maps without using the error colours for terrain.
    terrain = heights if heights is not None else bytes(sx * sz)
    stride = 16
    for z in range(sz):
        line = bytearray()
        for x in range(sx):
            i = z * sx + x
            h = terrain[i]
            dx = h - terrain[i - 1] if x else 0
            dz = h - terrain[i - sx] if z else 0
            slope = max(-min(40, h // 3), min(46, 4 * (dx + dz))) if h else 0
            t = slope + (6 if (x + ox) % stride == 0 or (z + oz) % stride == 0 else 0)
            line.extend(bytes((13 + h // 3 + t, 25 + h * 5 // 8 + t, 42 + h * 3 // 5 + t)) * scale)
        rows.extend(line.copy() for _ in range(scale))
    for i, label in enumerate(pins):
        if not label:
            continue
        c = bytes.fromhex(list(COLORS.values())[label - 1][1:])
        x, z = (i % sx) * scale + scale // 2, (i // sx) * scale + scale // 2
        radius = max(4, scale // 2 + 1)
        for j in range(-radius, radius + 1):
            for k in (-1, 0, 1):
                for a, b in ((x + j, z + k), (x + k, z + j)):
                    if 0 <= a < width and 0 <= b < height:
                        rows[b][3 * a : 3 * a + 3] = c
    png = _png(width, height, rows)
    if output is not None:
        save(output, png)
    return png


def audit_integrity(scene, spec=None, *, output=None):
    """Scan PackedMap, LevelView or compiled scene without cropping support. Inputs default to world coordinates."""
    spec = {} if spec is None else mapping(spec)
    keys(spec, "format space groups rules region limit samples " + GROUP)
    require(spec.get("format", FORMAT) == FORMAT, "Expected " + FORMAT, "version")
    require(spec.get("space", "world") in ("local", "world"), "Invalid coordinate space")
    world = spec.get("space", "world") == "world"
    area = rect(scene, spec["region"], world) if "region" in spec else (ZERO, add(scene.size, (-1, -1, -1)))
    limit = integer(spec.get("limit", 256), 1, 10000)
    samples = integer(spec.get("samples", 4), 1, 16)
    groups = items(spec.get("groups", [{"id": "structure"}]))
    rules = items(spec.get("rules", []))
    require(0 < len(groups) + len(rules) <= 128, "Expected 1 to 128 groups and rules", "limit")
    ids = [name(mapping(row).get("id")) for row in [*groups, *rules]]
    require(len(ids) == len(set(ids)), "Group and rule IDs must be unique", "duplicate_id")
    columns = _Columns(scene)
    issues = []
    counts = Counter()
    sx, _, sz = scene.size
    heights = bytearray(sx * sz) if output is not None else None
    pins = bytearray(sx * sz) if output is not None else None

    def emit(kind, rule, points, n, a, b, other=None):
        counts[kind] += 1
        x, _, z = points[0]
        if pins is not None:
            pins[z * sx + x] = list(COLORS).index(kind) + 1
        if len(issues) >= limit:
            return
        locations = [_point(scene, p) for p in points]
        row = {
            "kind": kind,
            "rule": rule,
            "blocks": n,
            "bounds": [*scene.world(a), *scene.world(b)],
            **locations[0],
            "samples": locations,
        }
        if other is not None:
            row["neighbor"] = _point(scene, other)
        issues.append(row)

    results = []
    for group in groups:
        keys(group, "id " + GROUP, "id")
        cfg = {**{k: spec[k] for k in GROUP.split() if k in spec}, **group}
        results.append(_components(scene, columns, cfg, area, world, samples, emit, heights))
    checks = _supports(scene, columns, rules, area, spec.get("ignore", DEFAULT_IGNORE), emit)
    total = sum(counts.values())
    report = {
        "format": REPORT,
        "space": "world",
        "source": {
            "id": scene.id,
            "revision": scene.project_revision,
            "origin": list(scene.origin),
            "size": list(scene.size),
        },
        "request": spec,
        "region": [*scene.world(area[0]), *scene.world(area[1])],
        "groups": results,
        "rules": checks,
        "passed": not total,
        "failures": total,
        "counts": dict(counts),
        "issues": issues,
        "truncated": total - len(issues),
        "legend": COLORS,
    }
    report["revision"] = digest(report)
    if output is not None:
        root = Path(output)
        with publish(root) as stage:
            png = render_issues(report, stage / "issues.png", heights=heights, pins=pins)
            save(stage / "integrity.json", report)
            save(stage / "index.html", page(report, png))
        report["files"] = {
            "report": str(root / "integrity.json"),
            "map": str(root / "issues.png"),
            "viewer": str(root / "index.html"),
        }
    return report


def audit_supports(scene, rules, *, output=None, **options):
    """Run just the attachment and clearance rules, without a component pass."""
    return audit_integrity(scene, {**options, "groups": [], "rules": rules}, output=output)
