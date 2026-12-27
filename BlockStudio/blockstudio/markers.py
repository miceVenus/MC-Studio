"""Separate gameplay annotations. A flattened chunk join may retain a marker's original owner."""

from __future__ import annotations

import hashlib
import json

from .common import integer, items, keys, mapping, require, save
from .state import DIRECTIONS, pos


def digest(markers):
    value = json.dumps(markers, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(value.encode("utf8")).hexdigest()


def restore_records(builder, records):
    from .compiler import name

    used = set()
    for path, data in mapping(records, "marker_records").items():
        keys(data, "uid group at kind data to path facing world world_to world_path", "uid group at kind")
        uid = data["uid"]
        require(
            isinstance(uid, str) and uid and uid not in used,
            "Duplicate or invalid marker ID",
            "duplicate_marker",
            uid=uid,
        )
        used.add(uid)
        group = data["group"]
        require(
            isinstance(group, str) and path.rpartition("/")[0] == group,
            "Marker group mismatch",
            "marker",
            marker=path,
        )
        name(path.rsplit("/", 1)[-1])
        item = {"uid": uid, "group": group, "kind": name(data["kind"]), "data": mapping(data.get("data", {}))}
        for field in ("at", "to"):
            if field in data:
                item[field] = pos(data[field])
                builder.check_pos(item[field])
        if "path" in data:
            item["path"] = [pos(p) for p in items(data["path"])]
            require(item["path"], "Empty marker path")
            for p in item["path"]:
                builder.check_pos(p)
        if "facing" in data:
            require(data["facing"] in (*DIRECTIONS, "up", "down"), "Invalid marker facing", "marker")
            item["facing"] = data["facing"]
        builder.scene.markers[path] = item


def export_markers(scene, output=None, *, group=None, limit=None, offset=0):
    """Export all matching records to a file. Only the optional response is paginated."""
    selected = {
        key: m
        for key, m in sorted(scene.markers.items())
        if not group or m["group"] == group or m["group"].startswith(group + "/")
    }
    if group:
        require(group in scene.groups or selected, "No matching marker group", "unknown_group", group=group)
    doc = {
        "format": "blockstudio.markers/1",
        "id": scene.id,
        "size": scene.size,
        "origin": scene.origin,
        "markers": selected,
        "count": len(selected),
        "sha256": digest(selected),
    }
    if output is not None:
        save(output, doc)
        doc["output"] = str(output)
    if limit is not None:
        integer(limit, 0, 256)
        integer(offset, 0)
        doc.update(
            markers=dict(list(selected.items())[offset : offset + limit]),
            offset=offset,
            next_offset=offset + limit if limit and offset + limit < len(selected) else None,
        )
    return doc
