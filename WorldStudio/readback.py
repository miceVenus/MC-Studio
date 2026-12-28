"""Compare a frozen game readback with the matching seed's designs. No game access during analysis."""

import gzip
import io
import json
import re
from collections import Counter, deque
from functools import lru_cache
from itertools import pairwise
from pathlib import Path

from studio_common.exchange import local, signed_seed
from studio_common.notice import licensed_html
from studio_common.project import MB, encode, read, revision, sha

from .fixed import check
from .record import chunks, dump
from .regions import Cache, open_tiles


def block(state):
    return state.partition("[")[0]


@lru_cache(maxsize=65536)
def agrees(before, now):
    """Only compare properties specified in the map, independently of serialization order."""
    if before == now:
        return True
    if block(before) != block(now):
        return False

    def props(s):
        return set(s.partition("[")[2].rstrip("]").split(",")) if "[" in s else set()

    return props(before) <= props(now)


def read_tile(folder, h):
    check(isinstance(h, str) and re.fullmatch("[a-f0-9]{64}", h), "Invalid tile hash")
    f = local(folder, "tiles/" + h + ".json.gz")
    check(f.stat().st_size < 8 * MB, "Tile too large")
    data = f.read_bytes()
    check(sha(data) == h, "Checksum mismatch for " + f.name)
    with gzip.GzipFile(fileobj=io.BytesIO(data)) as stream:
        body = stream.read(16 * MB + 1)
    check(len(body) <= 16 * MB, "Oversized tile")
    return json.loads(body)


class Snapshot:
    def __init__(self, src):
        self.root = src.parent
        self.meta = m = read(src)
        check(
            m["format"] == "world-readback/1" and signed_seed(m["seed"]) == m["seed"],
            "Invalid world-readback/1 seed",
        )
        self.catalog = {}
        self.cache = Cache(24)
        for t in m["tiles"]:
            k = t["dimension"], t["cx"], t["cz"]
            check(k not in self.catalog and k[0] in m["dimensions"], "Duplicate or unknown chunk")
            self.catalog[k] = t.get("sha256")
        for v in m["dimensions"].values():
            check(1 <= v["maxY"] - v["minY"] + 1 <= 4096, "Invalid build range")

    def get(self, dim, cx, cz):
        key = self.catalog.get((dim, cx, cz))
        if key is None:
            return None

        def load():
            t = read_tile(self.root, key)
            info = self.meta["dimensions"][dim]
            low = info["minY"]
            check(
                len(t["columns"]) == len(t["biomes"]) == 256 and len(t["base"]) in (0, 256),
                "Incomplete chunk",
            )
            check(
                0 < len(t["palette"]) <= 65536
                and all(
                    len(p) == 4
                    and isinstance(p[0], str)
                    and type(p[1]) is bool
                    and type(p[2]) is bool
                    and type(p[3]) is str
                    for p in t["palette"]
                ),
                "Invalid states",
            )
            for line in t["columns"] + t["base"]:
                check(len(line) % 2 == 0, "Truncated run")
                prev = low - 1
                for i in range(0, len(line), 2):
                    stop, k = line[i : i + 2]
                    check(
                        type(stop) is int and stop > prev and type(k) is int and 0 <= k < len(t["palette"]),
                        "Invalid run",
                    )
                    prev = stop
                check(prev == info["maxY"], "Uncovered column")
            return t

        return self.cache.get((dim, key), load)

    def column(self, dim, x, z, layer="columns"):
        tile = self.get(dim, x // 16, z // 16)
        if not tile or not tile[layer]:
            return None
        data = tile[layer][z % 16 * 16 + x % 16]
        cells = []
        y = self.meta["dimensions"][dim]["minY"]
        for i in range(0, len(data), 2):
            last, code = data[i : i + 2]
            cells.extend([tile["palette"][code]] * (last - y + 1))
            y = last + 1
        return cells


def clip_box(box):
    x, y, z, X, Y, Z = box
    check(
        x <= X
        and y <= Y
        and z <= Z
        and (X - x + 1) * (Z - z + 1) <= 262144
        and (X - x + 1) * (Z - z + 1) * (Y - y + 1) <= 32_000_000,
        "Invalid or oversized box",
    )
    return x, y, z, X, Y, Z


def structure(s, t):
    dim = t["dimension"]
    cx, cz = t["chunk"]
    name = t["id"]
    row = {"id": name, "dimension": dim, "chunk": [cx, cz], "status": "unknown"}
    meta = s.meta["dimensions"][dim]
    start = s.get(dim, cx, cz)
    if start is None or not meta["structuresEnabled"]:
        return {**row, "reason": "unread_start" if start is None else "structures_disabled"}
    match = next((b for b in start["starts"] if b["id"] == name), None)
    if not match:
        return {**row, "status": "missing", "reason": "no_valid_start"}
    x, y, z, u, v, w = clip_box(match["box"])
    expected = set(chunks(x, z, u, w))
    absent = []
    links = []
    overlaps = set()
    count = Counter()
    changes = 0
    have_base = True
    markers = []
    for a, b in sorted(expected):
        tile = s.get(dim, a, b)
        if tile is None:
            absent.append([a, b])
            continue
        if [name, cx, cz] not in tile["references"]:
            links.append([a, b])
        for n, i, j in tile["references"]:
            if (n, i, j) != (name, cx, cz):
                overlaps.add((n, i, j))
        for px in range(max(x, a * 16), min(u, a * 16 + 15) + 1):
            for pz in range(max(z, b * 16), min(w, b * 16 + 15) + 1):
                col = s.column(dim, px, pz)
                base = s.column(dim, px, pz, "base")
                if base is None:
                    have_base = False
                for py in range(max(y, meta["minY"]), min(v, meta["maxY"]) + 1):
                    idx = py - meta["minY"]
                    state = col[idx]
                    item = block(state[0])
                    if not state[1] and item != "minecraft:water":
                        count[item] += 1
                    if base and state[0] != base[idx][0]:
                        changes += 1
                        if len(markers) < 6:
                            markers.append([px, py, pz, base[idx][0], state[0]])
    ref = t.get("observed", {})
    common = sorted(set(count) & set(ref))
    missing = sorted(set(ref) - set(count))
    must = {k: q for k, q in t.get("required", {}).items() if count[k] < q}
    partial = absent or y < meta["minY"] or v > meta["maxY"]
    status = (
        "unknown" if partial else "check" if links or must or not count or (ref and not common) else "found"
    )
    return {
        **row,
        "status": status,
        "box": match["box"],
        "pieces": match["pieces"],
        "chunkCount": len(expected),
        "missingChunks": absent,
        "missingLinks": links,
        "neighborStarts": sorted(overlaps),
        "observed": dict(sorted(count.items())),
        "common": common,
        "unseenHistorical": missing,
        "requiredMissing": must,
        "changes": changes if have_base else None,
        "examples": markers,
    }


def reachable(at, start, end, bounds, low, high):
    """Conservative 4-way route, one-block rise/drop, dry floor with 2 clear cells."""
    a, b, c, d = bounds
    unknown = False

    def clear(p):
        nonlocal unknown
        x, y, z = p
        if not (a <= x <= c and b <= z <= d and low < y < high):
            return False
        cells = [at(x, y + k, z) for k in (-1, 0, 1)]
        if any(cell is None for cell in cells):
            unknown = True
            return False
        floor, feet, head = cells
        return floor[2] and not floor[3] and not feet[2] and not feet[3] and not head[2] and not head[3]

    start, end = tuple(start), tuple(end)
    q = deque([start] if clear(start) else [])
    prev = {start: None}
    closest = start

    def dist(p):
        return sum(abs(a - b) for a, b in zip(p, end))

    while q:
        p = q.popleft()
        if p == end:
            path = []
            while p is not None:
                path.append(p)
                p = prev[p]
            return {"status": "connected", "steps": len(path) - 1, "path": path[::-1]}
        if dist(p) < dist(closest):
            closest = p
        if len(prev) > 150000:
            return {"status": "unknown", "reason": "limit"}
        x, y, z = p
        for i, j in [(1, 0), (-1, 0), (0, 1), (0, -1)]:
            for dy in (0, 1, -1):
                n = (x + i, y + dy, z + j)
                if n not in prev and clear(n):
                    if dy:
                        cell = at(x if dy > 0 else x + i, max(y, n[1]) + 1, z if dy > 0 else z + j)
                        if cell is None or cell[2] or cell[3]:
                            continue
                    prev[n] = p
                    q.append(n)
    return {"status": "unknown" if unknown else "disconnected", "nearest": closest}


def site(snapshot, entry, design, spec):
    dim = entry["dimension"]
    meta = snapshot.meta["dimensions"][dim]
    low, high = meta["minY"], meta["maxY"]
    cfg = design.meta["settings"]
    check(design.meta["id"] == dim and design.meta["source"] == entry["sha256"], "Wrong map or dimension")
    x0, z0, x1, z1 = entry["area"]
    clip_box([x0, low, z0, x1, high, z1])
    dx, dy, dz = entry["offset"]
    start = design.origin[1] + dy
    end = start + design.size[1]
    check(low <= start < end <= high + 1, "Design outside build range")

    def move(p):
        return [p[0] + dx, p[1] + dy, p[2] + dz]

    rules = spec.get("replace", {})
    counts = Counter()
    examples = {}
    cols = {}
    view = []
    changed_ids = Counter()
    biomes = Counter()
    for z in range(z0, z1 + 1):
        for x in range(x0, x1 + 1):
            original = design.column(x - dx, z - dz)
            check(original is not None, "Site exceeds design layout")
            col = snapshot.column(dim, x, z)
            if col is None:
                counts["unknownColumns"] += 1
                view.append(None)
                continue
            cols[x, z] = col
            tile = snapshot.get(dim, x // 16, z // 16)
            biomes[tile["biomes"][z % 16 * 16 + x % 16]] += 1
            base = snapshot.column(dim, x, z, "base")
            if not base:
                counts["unknownBaseColumns"] += 1
            change = overlay = liquid = 0
            first = None
            top = next((y for y in range(high, low - 1, -1) if col[y - low][2]), low - 1)
            for i, k in enumerate(original):
                y = start + i
                before = design.palette[k]
                now = col[y - low]
                current = now[0]
                initial = base[y - low][0] if base else None
                if initial is not None and initial != current:
                    overlay += 1
                    if not agrees(before, initial) and not agrees(before, current):
                        counts["bothStages"] += 1
                if before == current:
                    continue
                if not spec.get("strict", False) and agrees(before, current):
                    counts["implicitProperties"] += 1
                    continue
                if block(current) in rules.get(block(before), []):
                    counts["allowed"] += 1
                    continue
                if now[3] and block(before) in ("minecraft:air", "minecraft:cave_air"):
                    liquid += 1
                change += 1
                if block(before) == block(current):
                    counts["stateOnly"] += 1
                changed_ids[before + " → " + current] += 1
                first = [y, before, initial, current]
            counts["voxels"] += len(original)
            counts["delta"] += change
            counts["postBase"] += overlay
            counts["wetAir"] += liquid
            view.append([top, change, overlay if base else None, liquid, first])

    def at(x, y, z):
        col = cols.get((x, z))
        return col[y - low] if col and low <= y <= high else None

    problems = Counter()

    def issue(kind, name, p, actual):
        problems[kind] += 1
        bucket = examples.setdefault(kind, [])
        if len(bucket) < 12:
            bucket.append({"name": name, "point": p, "state": actual})

    def check_empty(name, p, strict):
        data = at(*p)
        if data is None:
            issue("unknown", name, p, None)
        elif data[3]:
            issue("leak", name, p, data[0])
        elif data[2] or strict and not data[1]:
            issue("occupied", name, p, data[0])

    marks = {key: move(p) for key, p in {"spawn": cfg["spawn"], **cfg["portals"]}.items() if p is not None}
    for name, (x, y, z) in marks.items():
        floor = at(x, y - 1, z)
        if not floor:
            issue("unknown", name, [x, y - 1, z], None)
        elif not floor[2] or floor[3]:
            issue("unsupported", name, [x, y - 1, z], floor[0])
        for h in (y, y + 1):
            check_empty(name, [x, h, z], False)
    for name, (a, b) in cfg.get("clearance", {}).items():
        x, y, z, u, v, w = clip_box(move(a) + move(b))
        for i in range(x, u + 1):
            for j in range(z, w + 1):
                for k in range(y, v + 1):
                    check_empty(name, [i, k, j], True)
    for rule in spec.get("buildings", []):
        # A design author supplies the footprint. Floating islands have no generic floor requirement.
        x, y, z, u, v, w = clip_box(move(rule["min"]) + move(rule["max"]))
        for a in range(x, u + 1):
            for b in range(z, w + 1):
                f = at(a, y - 1, b)
                if not f:
                    issue("unknown", rule["id"], [a, y - 1, b], None)
                elif not f[2]:
                    issue("floating", rule["id"], [a, y - 1, b], f[0])
                raw = design.column(a - dx, b - dz)
                for h in range(y, v + 1):
                    state = at(a, h, b)
                    if not state or raw is None or not start <= h < end:
                        issue("unknown", rule["id"], [a, h, b], None)
                    elif not raw[h - start] and (state[2] or state[3]):
                        issue("leak" if state[3] else "buried", rule["id"], [a, h, b], state[0])
                    elif (
                        raw[h - start]
                        and block(design.palette[raw[h - start]]) != block(state[0])
                        and block(state[0]) not in rules.get(block(design.palette[raw[h - start]]), [])
                    ):
                        issue("overwritten", rule["id"], [a, h, b], state[0])
    paths = []
    for target in spec.get("connect", []):
        check("spawn" in marks and target in marks, "Route requires registered spawn and destination")
        paths.append(
            {"target": target, **reachable(at, marks["spawn"], marks[target], entry["area"], low, high)}
        )
    for name, points in spec.get("roads", {}).items():
        for a, b in pairwise(points):
            paths.append({"target": name, **reachable(at, move(a), move(b), entry["area"], low, high)})
    status = (
        "unknown"
        if counts["unknownColumns"] or problems["unknown"] or any(p["status"] == "unknown" for p in paths)
        else "check"
        if problems or any(p["status"] == "disconnected" for p in paths)
        else "ok"
    )
    return {
        **entry,
        "status": status,
        "counts": dict(counts),
        "problems": dict(problems),
        "examples": examples,
        "marks": marks,
        "routes": paths,
        "biomes": dict(biomes),
        "topChanges": changed_ids.most_common(12),
        "cells": view,
    }


def audit(src, out, files):
    s = Snapshot(src)
    meta = s.meta
    plan = read(files["design"]) if "design" in files else {"sites": {}}
    if "design" in files:
        check(plan.get("format") == "world-designs/1", "Expected world-designs/1")
    previous = read(files["previous"]) if "previous" in files else {}
    if previous:
        check(
            previous.get("format") == "world-diff/1"
            and previous["seed"] == meta["seed"]
            and previous["mods"] == meta["mods"],
            "Incompatible previous report",
        )
    cached = {v["key"]: v for v in previous.get("sites", [])}
    reused = 0
    sites = []
    for row in meta.get("sites", []):
        spec = plan["sites"].get(row["name"])
        check(spec is not None, "Missing design for " + row["name"])
        design = open_tiles(local(files["design"].parent, spec["path"]))
        check(
            design.meta["id"] == row["dimension"] and design.meta["source"] == row["sha256"],
            "Wrong map or dimension",
        )
        bounds = row["area"]
        x, z, u, v = bounds
        clip_box([x, 0, z, u, 0, v])
        deps = [s.catalog.get((row["dimension"], i, j)) for i, j in chunks(*bounds)]
        dx, _dy, dz = row["offset"]
        area_chunks = [design.table[i, j] for i, j in chunks(x - dx, z - dz, u - dx, v - dz)]
        localdeps = [[part["sha256"], part.get("refs")] for part in area_chunks]
        # A new revision can change unrelated tiles. Match by local data after validating the full pin.
        scoped = design.meta["format"] == "world-tiles/2"
        key = revision(
            [
                {**row, "sha256": None} if scoped else row,
                {**spec, "path": None} if scoped else spec,
                design.size,
                design.meta["settings"],
                design.palette,
                meta["dimensions"][row["dimension"]],
                deps,
                localdeps,
                sha(Path(__file__).read_bytes()),
            ]
        )
        # Always verify persisted input bytes, even when reusing the previous analysis.
        if key in cached:
            for i, j in chunks(*bounds):
                s.get(row["dimension"], i, j)
            for i, j in chunks(x - dx, z - dz, u - dx, v - dz):
                design.column(max(x - dx, i * 16), max(z - dz, j * 16))
            sites.append({**cached[key], "sha256": row["sha256"]})
            reused += 1
        else:
            sites.append({"key": key, **site(s, row, design, spec)})
    targets = [
        structure(
            s, {**t, "required": {**t.get("required", {}), **plan.get("required", {}).get(t["id"], {})}}
        )
        for t in meta.get("targets", [])
    ]
    conflicts = []
    for i, a in enumerate(targets):
        if "box" not in a:
            continue
        for b in targets[:i]:
            if "box" not in b or b["dimension"] != a["dimension"]:
                continue
            x, y, z, u, v, w = [(max if n < 3 else min)(a["box"][n], b["box"][n]) for n in range(6)]
            if x <= u and y <= v and z <= w:
                conflicts.append(
                    {"ids": [a["id"], b["id"]], "dimension": a["dimension"], "box": [x, y, z, u, v, w]}
                )
    summary = {
        "seed": meta["seed"],
        "chunks": sum(k is not None for k in s.catalog.values()),
        "unread": sum(k is None for k in s.catalog.values()),
        "structures": dict(Counter(r["status"] for r in targets)),
        "sites": dict(Counter(r["status"] for r in sites)),
        "overlap": len(conflicts),
        "reused": reused,
        "compared": sum(r["counts"].get("voxels", 0) for r in sites),
    }
    report = {
        "format": "world-diff/1",
        "policy": meta.get("policy"),
        "source": sha(src.read_bytes()),
        "seed": meta["seed"],
        "mods": meta["mods"],
        "dimensions": meta["dimensions"],
        "summary": summary,
        "sites": sites,
        "structures": targets,
        "conflicts": conflicts,
    }
    out.mkdir(parents=True, exist_ok=False)
    dump(out / "report.json", report)
    template = Path(__file__).with_name("readback.html").read_text("utf8")
    (out / "index.html").write_text(
        licensed_html(template).replace("/*REPORT*/{}", encode(report).replace("<", r"\u003c")),
        encoding="utf8",
    )
    return {"directory": str(out), **summary}
