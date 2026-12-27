"""Mapping between Java structure templates and editable sparse scenes."""

from __future__ import annotations

from . import nbt
from .common import FORMAT, VERSION, integer, items, keys, mapping, number, require, resource
from .state import State, pos, within


def _list(data):
    if isinstance(data, dict) and data.get("$type") == "list":
        return items(data["value"])
    return items(data)


def check_entities(entities, size):
    for entry in items(entities, "entities"):
        keys(entry, "pos blockPos nbt", "pos blockPos nbt")
        require(within(pos(entry["blockPos"]), size), "Entity blockPos outside template", "invalid_entity")
        p = items(entry["pos"])
        require(
            len(p) == 3 and all(type(x) is float and 0 <= number(x) <= end for x, end in zip(p, size)),
            "Entity pos must contain three in-bounds doubles",
            "invalid_entity",
        )
        data = mapping(entry["nbt"])
        resource(data.get("id"))
        nbt.encode(data, compress=False)


def import_template(
    data: bytes, id: str, *, title=None, split="none", palette_index=None, assume_version=None
) -> dict:
    doc = nbt.decode(data)
    if "palettes" in doc:
        choices = _list(doc.pop("palettes"))
        require(
            palette_index is not None,
            "Select --palette-index explicitly for multi-palette data.",
            "multi_palette",
            count=len(choices),
        )
        doc["palette"] = choices[integer(palette_index, 0, len(choices) - 1)]
    require(
        "DataVersion" in doc or assume_version is not None,
        "Missing DataVersion, provide --assume-version",
        "version",
    )
    version = doc.get("DataVersion", assume_version)
    require(type(version) is int and 0 < version <= VERSION, f"Unsupported DataVersion {version}", "version")
    size = pos(doc["size"], lo=1, hi=1024)
    palette = []
    for row in _list(doc["palette"]):
        keys(row, "Name Properties", "Name")
        state = State.make(row["Name"], mapping(row.get("Properties", {})))
        palette.append(str(state))
    blocks = []
    seen = set()
    for entry in _list(doc["blocks"]):
        keys(entry, "pos state nbt", "pos state")
        p = pos(entry["pos"])
        require(within(p, size), f"Out-of-bounds template position {p}", "out_of_bounds")
        require(p not in seen, f"Duplicate template position {p}", "overlap")
        seen.add(p)
        row = [*p, integer(entry["state"], 0, len(palette) - 1)]
        if "nbt" in entry:
            row.append(mapping(entry["nbt"]))
        blocks.append(row)
    entities = _list(doc.get("entities", []))
    check_entities(entities, size)
    source = {
        "format": FORMAT,
        "id": resource(id),
        "title": title or id,
        "size": size,
        "data_version": version,
        "nodes": _decompose(palette, blocks, split),
        "entities": entities,
    }
    extra = {
        k: v for k, v in doc.items() if k not in ("DataVersion", "size", "palette", "blocks", "entities")
    }
    if extra:
        source["nbt_metadata"] = extra
    return source


def _decompose(palette, blocks, split):
    """Deterministically nested, local-coordinate components, each with its own palette."""
    import re
    from collections import defaultdict

    from .state import AIR, STEPS, add

    require(split in ("none", "material", "component", "layer", "island"), "Invalid decomposition mode")
    if split == "none":
        return [{"op": "stamp", "palette": palette, "blocks": blocks}]
    names = [s.split("[", 1)[0] for s in palette]
    buckets = defaultdict(list)
    remaining = {}
    for row in blocks:
        rid = names[row[3]]
        if rid in AIR:
            buckets["excavation"].append(row)
        elif split == "layer":
            buckets[f"y_{row[1]:04d}"].append(row)
        elif split == "material":
            buckets[rid].append(row)
        else:
            remaining[tuple(row[:3])] = row
    for p in sorted(remaining):
        if p not in remaining:
            continue
        rid = names[remaining[p][3]]
        key = (rid if split == "component" else "island") + "_" + "_".join(map(str, p))
        queue = [p]
        buckets[key].append(remaining.pop(p))
        while queue:
            a = queue.pop()
            for step in (*STEPS, (0, 1, 0), (0, -1, 0)):
                b = add(a, step)
                if b in remaining and (split == "island" or names[remaining[b][3]] == rid):
                    buckets[key].append(remaining.pop(b))
                    queue.append(b)
    result = []
    used = set()
    for key, rows in sorted(buckets.items()):
        label = re.sub(r"[^\w.-]", "_", key)[:84]
        if label in used:
            import hashlib

            label += "_" + hashlib.sha256(key.encode()).hexdigest()[:10]
        used.add(label)
        x, y, z = (min(row[i] for row in rows) for i in range(3))
        ids = sorted({row[3] for row in rows})
        slots = {id: i for i, id in enumerate(ids)}
        local = [[r[0] - x, r[1] - y, r[2] - z, slots[r[3]], *r[4:]] for r in rows]
        result.append(
            {
                "op": "group",
                "name": label,
                "at": [x, y, z],
                "nodes": [{"op": "stamp", "palette": [palette[i] for i in ids], "blocks": local}],
            }
        )
    return result


def template(scene) -> dict:
    states = sorted({c.state for c in scene.grid.values()}, key=str)
    indices = {state: i for i, state in enumerate(states)}
    blocks = []
    for p in sorted(scene.grid, key=lambda v: (v[1], v[2], v[0])):
        cell = scene.grid[p]
        record = {"pos": list(p), "state": indices[cell.state]}
        if cell.nbt is not None:
            record["nbt"] = cell.nbt
        blocks.append(record)
    return {
        **scene.source.get("nbt_metadata", {}),
        "DataVersion": scene.source.get("data_version", VERSION),
        "size": list(scene.size),
        "palette": [state.nbt() for state in states],
        "blocks": blocks,
        "entities": scene.entities or {"$type": "list", "value": [], "element": "compound"},
    }


def export_template(scene):
    return nbt.encode(template(scene))
