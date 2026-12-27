"""Partition sparse templates on Minecraft world chunk boundaries, with exact verification."""

from __future__ import annotations

import copy
import hashlib
import struct
from collections import defaultdict
from pathlib import Path

from . import nbt
from .catalog import Catalog
from .common import FORMAT, VERSION, integer, items, load, require, resource, save
from .compiler import Compiled, compile_scene
from .markers import digest as marker_digest
from .state import add, pos, scale, within
from .templates import check_entities, export_template, import_template

LAYOUT = "blockstudio.chunks/1"


def fingerprint(scene):
    """Canonical content, including untouched extent, typed NBT and ordered entities."""
    h = hashlib.sha256()
    h.update(
        nbt.encode(
            {
                "size": scene.size,
                "origin": scene.origin,
                "DataVersion": scene.source.get("data_version", VERSION),
                "entities": scene.entities,
                "metadata": scene.source.get("nbt_metadata", {}),
            },
            compress=False,
        )
    )
    states = sorted({c.state for c in scene.grid.values()}, key=str)
    slots = {s: i for i, s in enumerate(states)}
    h.update(nbt.encode({"palette": [s.nbt() for s in states]}, compress=False))
    for p in sorted(scene.grid):
        cell = scene.grid[p]
        h.update(struct.pack(">3H I ?", *p, slots[cell.state], cell.nbt is not None))
        if cell.nbt is not None:
            h.update(nbt.encode(cell.nbt, compress=False))
    return h.hexdigest()


def _translate(entry, offset):
    return {**entry, "pos": list(add(entry["pos"], offset)), "blockPos": list(add(entry["blockPos"], offset))}


def _part_id(rid, key):
    return resource(rid + "/parts/" + ("_".join(str(v) for v in key)))


def _part_path(part):
    ns, path = resource(part).split(":")
    return f"resources/data/{ns}/structure/{path}.nbt"


def _bounds(origin, size, key, height):
    lo = tuple(max(a, k * s) if s else a for k, a, s in zip(key, origin, (16, height, 16)))
    hi = tuple(min(b, (k + 1) * s) if s else b for k, b, s in zip(key, add(origin, size), (16, height, 16)))
    require(all(b > a for a, b in zip(lo, hi)), "Chunk lies outside layout", "chunk", chunk=key)
    return add(lo, scale(origin, -1)), add(hi, scale(lo, -1))


def partition(scene, *, height=None):
    if height is not None:
        height = integer(height, 1, 1024)

    def key_for(p):
        x, y, z = scene.world(p)
        return (x // 16, y // height if height else 0, z // 16)

    cells = defaultdict(list)
    entities = defaultdict(list)
    for p in scene.grid:
        cells[key_for(p)].append(p)
    for i, entity in enumerate(scene.entities):
        entities[key_for(entity["blockPos"])].append(i)
    for key in sorted(cells.keys() | entities.keys()):
        offset, extent = _bounds(scene.origin, scene.size, key, height)
        delta = scale(offset, -1)
        rid = _part_id(scene.id, key)
        doc = {
            "format": FORMAT,
            "id": rid,
            "size": extent,
            "origin": scene.world(offset),
            "nodes": [],
            "data_version": scene.source.get("data_version", VERSION),
        }
        tile = Compiled(doc, extent, scene.catalog)
        tile.grid = {add(p, delta): scene.grid[p] for p in cells[key]}
        tile.entities = [_translate(scene.entities[i], delta) for i in entities[key]]
        check_entities(tile.entities, extent)
        blob = export_template(tile)
        air = sum(c.state.air for c in tile.grid.values())
        info = {
            "id": rid,
            "chunk": key,
            "offset": offset,
            "world": tile.origin,
            "size": extent,
            "entities": entities[key],
            "blocks": len(tile.grid) - air,
            "air": air,
            "path": _part_path(rid),
            "sha256": hashlib.sha256(blob).hexdigest(),
        }
        yield info, blob


def split(scene, output, *, height=None):
    root = Path(output)
    require(
        not root.exists() or (root.is_dir() and not any(root.iterdir())),
        "Choose an empty directory for the split",
        "output_conflict",
        path=str(root),
    )
    manifest = {
        "format": LAYOUT,
        "id": scene.id,
        "size": scene.size,
        "origin": scene.origin,
        "data_version": scene.source.get("data_version", VERSION),
        "nbt_metadata": scene.source.get("nbt_metadata", {}),
        "height": height,
        "chunks": [],
        "entity_count": len(scene.entities),
        "records": len(scene.grid),
        "markers": scene.markers,
        "marker_sha256": marker_digest(scene.markers),
        "fingerprint": fingerprint(scene),
    }
    for info, blob in partition(scene, height=height):
        save(root / info["path"], blob)
        manifest["chunks"].append(info)
    index = save(root / "layout.json", manifest)
    # Verify from the actual exported files, independently of the in-memory split.
    assembled = assemble(index)
    require(len(assembled.grid) == len(scene.grid), "Reassembled cell count differs", "chunk_mismatch")
    return {
        "layout": str(index),
        "id": scene.id,
        "count": len(manifest["chunks"]),
        "records": len(scene.grid),
        "fingerprint": manifest["fingerprint"],
        "verified": True,
    }


def assemble(index):
    path = Path(index)
    if path.is_dir():
        path = path / "layout.json"
    root = path.resolve().parent
    doc = load(path)
    require(doc.get("format") == LAYOUT, "Expected a BlockStudio chunk manifest", "version")
    origin = pos(doc["origin"])
    size = pos(doc["size"], lo=1, hi=1024)
    height = doc.get("height")
    if height is not None:
        integer(height, 1, 1024)
    source = {
        "format": FORMAT,
        "id": resource(doc["id"]),
        "nodes": [],
        "size": size,
        "origin": origin,
        "data_version": integer(doc["data_version"], 1, VERSION),
        "nbt_metadata": doc.get("nbt_metadata", {}),
    }
    require(
        not set(source["nbt_metadata"]).intersection(
            {"palette", "palettes", "DataVersion", "blocks", "size", "entities"}
        ),
        "Invalid structure metadata",
        "chunk_mismatch",
    )
    scene = Compiled(source, size, Catalog())
    scene.markers = doc.get("markers", {})
    if "marker_sha256" in doc:
        require(
            marker_digest(scene.markers) == doc["marker_sha256"], "Chunk markers changed", "chunk_mismatch"
        )
    if scene.markers:
        source["marker_records"] = copy.deepcopy(scene.markers)
    scene.entities = [None] * integer(doc["entity_count"], 0, 1_000_000)
    seen = set()
    for piece in items(doc["chunks"]):
        key = pos(piece["chunk"])
        rid = _part_id(scene.id, key)
        require(key not in seen and (height or key[1] == 0), "Duplicate or invalid chunk", "chunk", chunk=key)
        seen.add(key)
        offset, extent = _bounds(origin, size, key, height)
        require(
            pos(piece["offset"]) == offset
            and pos(piece["world"]) == scene.world(offset)
            and pos(piece["size"]) == extent
            and piece["id"] == rid
            and piece["path"] == _part_path(rid),
            "Incorrect chunk placement",
            "chunk_mismatch",
            chunk=key,
        )
        file = (root / piece["path"]).resolve()
        require(file.is_relative_to(root) and file.is_file(), "Missing chunk file", "chunk", chunk=key)
        blob = file.read_bytes()
        require(
            hashlib.sha256(blob).hexdigest() == piece["sha256"],
            "Chunk file changed",
            "chunk_mismatch",
            chunk=key,
        )
        src = import_template(blob, rid)
        require(
            src["data_version"] == source["data_version"] and tuple(src["size"]) == extent,
            "Chunk header changed",
            "chunk_mismatch",
            chunk=key,
        )
        tile = compile_scene(src) if src["nodes"][0]["blocks"] else None
        if tile:
            for p, c in tile.grid.items():
                target = add(p, offset)
                require(
                    target not in scene.grid and within(target, size), "Chunk overlap", "overlap", pos=target
                )
                scene.grid[target] = c
        require(
            len(src["entities"]) == len(piece["entities"]),
            "Wrong chunk entity count",
            "chunk_mismatch",
            chunk=key,
        )
        for i, entry in zip(piece["entities"], src["entities"]):
            integer(i, 0, len(scene.entities) - 1)
            require(scene.entities[i] is None, "Duplicate entity record", "chunk_mismatch", index=i)
            scene.entities[i] = _translate(entry, offset)
    require(all(scene.entities), "Missing entity records", "chunk_mismatch")
    check_entities(scene.entities, scene.size)
    require(
        len(scene.grid) == doc["records"] and fingerprint(scene) == doc["fingerprint"],
        "Reassembled structure does not match its original",
        "chunk_mismatch",
    )
    # Attach a usable stamp source as well, so the assembled result can be edited.
    states = sorted({c.state for c in scene.grid.values()}, key=str)
    indices = {state: i for i, state in enumerate(states)}
    rows = [
        [*p, indices[c.state], *([c.nbt] if c.nbt is not None else [])] for p, c in sorted(scene.grid.items())
    ]
    source["nodes"] = [{"op": "stamp", "palette": list(map(str, states)), "blocks": rows}]
    source["entities"] = copy.deepcopy(scene.entities)
    return scene
