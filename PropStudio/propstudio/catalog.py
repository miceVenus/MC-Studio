"""Generate BlockStudio catalogs and compare them to a registry readback, independent of AABB partitioning."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from .templates import FULL, combinations, selector
from .validation import PropError, require


def _catalog_types():
    try:
        from blockstudio import Catalog
        from blockstudio.state import State
    except ModuleNotFoundError as exc:
        if exc.name != "blockstudio":
            raise
        raise PropError(
            "Catalog queries and comparison need BlockStudio. Install the MC Studio package."
        ) from exc
    return Catalog, State


@lru_cache(maxsize=8192)
def _union(bounds):
    """Canonical piecewise-constant slices. Use every boundary, including fractional ones."""
    if not bounds:
        return ()
    if len(bounds[0]) == 2:
        merged = []
        for a, b in sorted(bounds):
            if merged and merged[-1][1] >= a:
                merged[-1] = (merged[-1][0], max(merged[-1][1], b))
            else:
                merged.append((a, b))
        return tuple(merged)
    half = len(bounds[0]) // 2
    events = sorted({v for row in bounds for v in (row[0], row[half])})
    rows = []
    for a, b in zip(events, events[1:]):
        section = _union(
            tuple(sorted({row[1:half] + row[half + 1 :] for row in bounds if row[0] <= a and row[half] >= b}))
        )
        if not section:
            continue
        if rows and rows[-1][1] == a and rows[-1][2] == section:
            rows[-1] = rows[-1][0], b, section
        else:
            rows.append((a, b, section))
    return tuple(rows)


def volume(bounds):
    return _union(tuple(sorted(tuple(round(c, 6) for c in b) for b in bounds)))


def physical(collision, outline, light):
    return {
        "collision": collision,
        "boxes": outline,
        "passable": not collision,
        "solid": volume(collision) == volume([FULL]),
        "light": light,
    }


def entry(block):
    defaults = block.defaults
    base = block.physical(defaults)
    result = {
        "properties": {k: sorted(v) for k, v in sorted(block.domains.items())},
        "default": defaults,
        "name": block.zh,
        "zh_cn": block.zh,
        "en_us": block.en,
        "color": block.color,
        "entity": block.has_entity,
        "translation": "block." + block.id.replace(":", "."),
        "source": "propstudio",
        **base,
    }
    variants, lookup = [], {}
    for state in combinations(block.domains):
        changes = {k: v for k, v in block.physical(state).items() if v != base[k]}
        if changes:
            if changes not in variants:
                variants.append(changes)
            lookup[",".join(state.values())] = variants.index(changes)
    if variants:
        result.update(variants=variants, lookup=lookup)
    return result


def catalog_document(pack):
    """Serialize the versioned interchange data without loading the registry query engine."""
    return {
        "game": "1.21.1",
        "data_version": 3955,
        "shape_format": "sixteenths-f64",
        "propstudio": {"namespace": pack.ns, "revision": pack.revision, "source": "compiled"},
        "format": "blockstudio.catalog/1",
        "blocks": {b.id: entry(b) for b in sorted(pack.blocks.values(), key=lambda b: b.id)},
    }


def catalog(pack):
    Catalog, _ = _catalog_types()
    return Catalog(catalog_document(pack))


def compare(expected, actual, *, limit=50):
    Catalog, State = _catalog_types()
    if isinstance(expected, (str, Path)):
        expected = Catalog.read(expected)
    if isinstance(actual, (str, Path)):
        actual = Catalog.read(actual)
    require(
        expected.version_ok()
        and actual.version_ok()
        and all(c.meta.get("shape_format") == "sixteenths-f64" for c in (expected, actual)),
        "Expected 1.21.1 registry snapshots in sixteenths-f64",
    )
    diff = []
    count = checked = 0

    def mismatch(rid, key, a, b):
        nonlocal count
        count += 1
        if len(diff) < limit:
            diff.append({"block": rid, "field": key, "expected": a, "actual": b})

    for rid, reference in expected.blocks.items():
        probe = actual.blocks.get(rid)
        if probe is None:
            mismatch(rid, "registered", True, False)
            continue
        for field in ("default", "properties", "entity"):
            if reference.get(field) != probe.get(field):
                mismatch(rid, field, reference.get(field), probe.get(field))
        if probe.get("dynamic") or reference.get("properties") != probe.get("properties"):
            if probe.get("dynamic"):
                mismatch(rid, "dynamic", False, True)
            continue
        for props in combinations(reference["properties"]):
            state = State.make(rid, props)
            a, b = expected.physical(state), actual.physical(state)
            checked += 1
            for field in ("collision", "boxes", "passable", "solid", "light"):
                x, y = a.get(field), b.get(field)
                if field in ("collision", "boxes") and x is not None and y is not None:
                    if volume(x) == volume(y):
                        continue
                if x != y:
                    mismatch(f"{rid}[{selector(props)}]", field, x, y)
    return {
        "ok": count == 0,
        "blocks": len(expected.blocks),
        "states": checked,
        "mismatches": count,
        "details": diff,
    }
