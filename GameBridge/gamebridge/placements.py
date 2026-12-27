"""Placement coordinates and immutable input checks shared by the arena and layout adapters."""

from __future__ import annotations

import hashlib
import json
import uuid
from pathlib import Path


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def marker_digest(markers):
    body = json.dumps(
        markers,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )
    return digest(body.encode())


def expect(value, expected, field):
    if expected is not None and expected != value:
        raise ValueError(
            f"{field}: expected {expected}, got {value}. Restore files from the same build or refresh the reference."
        )


def point(p, field, *, size=None):
    if (
        not isinstance(p, (list, tuple))
        or len(p) != 3
        or any(type(n) is not int for n in p)
    ):
        raise ValueError(
            f"{field}: expected three integer block coordinates, got {p!r}. Check coordinate space."
        )
    if size and not all(0 <= v < s for v, s in zip(p, size, strict=True)):
        raise ValueError(
            f"{field}: {p} outside structure {size}. Check the marker origin."
        )
    return list(p)


def add(p, q):
    return [a + b for a, b in zip(p, q, strict=True)]


def translate(markers, origin, *, size=None):
    points = {}
    uids = set()
    for key, m in markers.items():
        field = f"markers.{key}"
        if "uid" in m:
            if m["uid"] in uids:
                raise ValueError(field + ".uid duplicate " + str(m["uid"]))
            uids.add(m["uid"])
        record = {**m}
        for k in ("at", "to"):
            if k in m:
                record[k] = add(point(m[k], field + "." + k, size=size), origin)
        if "path" in m:
            record["path"] = [
                add(point(p, field + f".path[{i}]", size=size), origin)
                for i, p in enumerate(m["path"])
            ]
        if not record.keys() & {"at", "path"}:
            raise ValueError(field + " missing at or path")
        points[key] = record
    return points


def resolved(markers, world):
    result = {}
    for name, m in translate(markers, world).items():
        loc = {k: m[k] for k in ("uid", "at", "to", "path", "kind", "facing") if k in m}
        if "at" in loc:
            loc["feet"] = add(loc["at"], [0.5, 0, 0.5])
        result[name] = loc
    return result


def paste(
    bridge,
    template,
    pos,
    markers=None,
    *,
    revision=None,
    templateSha256=None,
    markersSha256=None,
):
    path = Path(template).resolve()
    pos = point(pos, "paste.pos")
    if path.suffix != ".nbt" or not path.is_file() or path.stat().st_size >= 2_097_152:
        raise ValueError("Expected a local .nbt template smaller than 2 MiB")
    payload = path.read_bytes()
    sha = digest(payload)
    expect(sha, templateSha256, path.name + ".sha256")
    args = {"sha256": sha}
    if revision is not None:
        if not isinstance(revision, str) or not revision:
            raise ValueError("Expected a non-empty input revision")
        args["revision"] = revision
    local = {}
    points = {}
    files = {"template": sha}
    if markers:
        marker_path = Path(markers)
        raw = marker_path.read_bytes()
        files["markers"] = digest(raw)
        expect(files["markers"], markersSha256, marker_path.name + ".fileSha256")
        source = json.loads(raw)
        expect(
            source.get("format"), "blockstudio.markers/1", marker_path.name + ".format"
        )
        local = source["markers"]
        expect(len(local), source.get("count"), marker_path.name + ".count")
        semantic = marker_digest(local)
        expect(semantic, source.get("sha256"), marker_path.name + ".sha256")
        if "revision" in source:
            expect(source["revision"], revision, marker_path.name + ".revision")
            args["revision"] = source["revision"]
        if "size" in source:
            args["size"] = point(source["size"], marker_path.name + ".size")
        args["markerSha256"] = semantic
        if "id" in source:
            args["structureId"] = source["id"]
        points = translate(local, pos, size=source.get("size"))
    elif markersSha256 is not None:
        raise ValueError("markersSha256 requires a markers file")
    name = "stage" + uuid.uuid4().hex
    transfer = bridge.io / (name + ".nbt")
    try:
        transfer.write_bytes(payload)
        result = bridge.call("region", action="paste", name=name, pos=pos, **args)
    finally:
        transfer.unlink(missing_ok=True)
    receipt = {
        **result,
        "file": path.name,
        "markers": points,
        "files": files,
        "spaces": {
            "origin": "arena",
            "worldOrigin": "world",
            "markers.at/to/path": "arena",
            "markers.world/world_to/world_path": "original project",
            "resolved.at/to/path": "world",
            "resolved.feet": "world, bottom center in blocks",
        },
    }
    if "worldOrigin" in result:
        receipt["resolved"] = resolved(
            local, point(result["worldOrigin"], "worldOrigin")
        )
    else:
        receipt["warnings"] = [
            "Legacy server did not confirm world origin. No world positions resolved."
        ]
    return receipt
