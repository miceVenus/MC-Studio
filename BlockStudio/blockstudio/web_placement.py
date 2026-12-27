"""Consume the WorldStudio placement file without assuming a plan was applied to a game world."""

from __future__ import annotations

from pathlib import Path

from .common import resource
from .markers import digest
from .state import pos
from .web import _projection, read_bundle
from .web_geometry import sample_path
from .web_grid import SOURCE, TerrainGrid, _seed
from .web_io import check, context, dependency, fail, read_doc, verify_dependencies

FORMAT = "web-placement/1"
ROLES = ("structure", "project", "layout", "markers", "geometry")


def _inputs(source, doc):
    file = source.name
    root = source.parent
    check(file, "space", "world", doc.get("space"))
    check(file, "units", "block", doc.get("units"))
    resource(doc["id"])
    resource(doc["dimension"])
    check(file, "seed", _seed(doc["seed"], file), doc["seed"])
    check(file, "revision", digest({k: v for k, v in doc.items() if k != "revision"}), doc.get("revision"))
    entries = verify_dependencies(root, doc, file)
    pins = {}
    for path, row in entries.items():
        role = row.get("role")
        if not isinstance(role, str) or not role or role in pins:
            fail(file, "dependencies.role", "unique input roles", role)
        pins[role] = row
        if role in ("project", "grid", "receipt"):
            check(file, path + ".revision", row["sha256"], row["revision"])
    for role in ROLES:
        if role not in pins:
            fail(file, "dependencies", role, sorted(pins), code="missing_dependency")
    paths = {k: root / v["path"] for k, v in pins.items()}
    project = read_doc(paths["project"], "world-site/1")
    check(file, "project.id", pins["project"]["id"], project["id"])
    check(file, "id", project["id"] + "/placement", doc["id"])
    for key in ("dimension", "seed"):
        check(file, key, project[key], doc.get(key))
    bundle_path = paths["structure"]
    check(file, "structure.path", "bundle.json", bundle_path.name)
    checked = read_bundle(bundle_path)
    bundle = checked["bundle"]
    for role in ("structure", "markers", "layout", "geometry"):
        check(file, role + ".revision", bundle["revision"], pins[role]["revision"])
        suffix = "" if role == "structure" else "/" + role
        check(file, role + ".id", bundle["id"] + suffix, pins[role]["id"])
        if role != "structure":
            check(
                file,
                role + ".path",
                (bundle_path.parent / (role + ".json")).relative_to(root).as_posix(),
                pins[role]["path"],
            )
    meta = None
    if "source" in paths:
        meta = read_doc(paths["source"], SOURCE)
        for field in ("id", "revision"):
            check(file, "source." + field, pins["source"][field], meta.get(field))
        for field in ("seed", "dimension"):
            check(file, "source." + field, doc[field], meta.get(field))
        check(file, "source.complete", "grid" in paths, meta.get("complete"))
        verify_dependencies(paths["source"].parent, meta, paths["source"].name)
    if "grid" in paths:
        grid_path = paths["grid"]
        if meta is None and grid_path.name == "grid.json" and grid_path.with_name("source.json").exists():
            fail(
                file,
                "dependencies.source",
                "explicitly pinned grid provenance",
                None,
                code="missing_dependency",
            )
        layer = TerrainGrid.read(
            paths["grid"], dimension=doc["dimension"], seed=doc["seed"], provenance=paths.get("source")
        )
        if layer.summary()["source"] == "external" and meta is None:
            fail(file, "dependencies.source", "source for external grid", None, code="missing_dependency")
    return paths, pins, project, checked, meta


def _receipt(file, rec, row, plan, meta, layout_sha, seed):
    if not meta or not meta.get("complete") or not meta.get("session") or not meta.get("world"):
        fail(
            file, "session", "a complete, identified same-world grid source", None, code="missing_dependency"
        )
    check(file, "source", "external", meta.get("source"))
    count = len(plan["pieces"])
    fields = {
        "status": "placed",
        "state": "complete",
        "space": "world",
        "instanceId": row["instanceId"],
        "session": meta["session"],
        "dimension": plan["dimension"],
        "seed": seed,
        "structureId": plan["structureId"],
        "revision": plan["revision"],
        "markerSha256": plan["marker_sha256"],
        "layoutSha256": layout_sha,
        "origin": plan["origin"],
        "size": plan["size"],
        "total": count,
        "placed": count,
        "verified": count,
        "remaining": [],
    }
    for k, v in fields.items():
        check(file, k, v, rec.get(k))
    frame = rec["context"]
    for key in ("session", "dimension", "world"):
        check(file, "context." + key, meta[key], frame.get(key))
    signature = {k: frame[k] for k in ("session", "world", "gameTime")}
    check(file, "receipt", signature, row.get("receipt"))
    ids = sorted(p["id"] for p in plan["pieces"])
    check(file, "completed", ids, sorted(rec["completed"]))
    check(file, "coordinates", ids, sorted(p["id"] for p in rec["coordinates"]))
    coords = {r["id"]: r for r in rec["coordinates"]}
    for p in plan["pieces"]:
        value = coords[p["id"]]
        for k, v in (("origin", p["at"]), ("size", p["size"])):
            check(file, f"coordinates[{p['id']}].{k}", v, value.get(k))
    resolved = rec["resolved"]
    check(file, "resolved", sorted(plan["markers"]), sorted(resolved))
    for name, m in plan["markers"].items():
        for k in ("uid", "at", "to", "path", "facing", "kind", "feet"):
            if k == "feet" and k not in m:
                continue
            check(file, f"resolved[{name}].{k}", m.get(k), resolved[name].get(k))
    return signature


def read_placement(source, *, instance_id=None, dimension=None, seed=None):
    """Read a WorldStudio placement, its pinned local template and any paired live receipt. No server calls."""
    source = Path(source)
    file = source.name
    doc = read_doc(source, FORMAT)
    with context(file):
        if dimension is not None:
            check(file, "dimension", dimension, doc.get("dimension"))
        if seed is not None:
            check(file, "seed", _seed(seed, file), doc.get("seed"))
        paths, pins, project, checked, meta = _inputs(source, doc)
        bundle = checked["bundle"]
        rows = doc.get("instances")
        if not isinstance(rows, list) or not rows or len(rows) > 128:
            fail(
                file,
                "instances",
                "1..128 WorldStudio instances",
                len(rows) if isinstance(rows, list) else None,
            )
        check(file, "instances.length", len(project["instances"]), len(rows))
        receipt = read_doc(paths["receipt"]) if "receipt" in paths else None
        placed = []
        seen = set()
        selected = None
        for i, (record, design) in enumerate(zip(rows, project["instances"])):
            at = f"instances[{i}]"
            uid = record.get("instanceId")
            if not isinstance(uid, str) or not uid.strip() or uid in seen:
                fail(file, at + ".instanceId", "distinct instance ID", uid)
            seen.add(uid)
            origin = list(pos(design["origin"]))
            end = list(pos([a + b - 1 for a, b in zip(origin, bundle["size"])]))
            for k, v in (
                ("instanceId", uid),
                ("structureId", bundle["id"]),
                ("structureRevision", bundle["revision"]),
                ("rotation", 0),
                ("mirror", "none"),
                ("origin", origin),
            ):
                check(
                    paths["project"].name,
                    at + "." + k,
                    v,
                    design.get(k, v) if k in ("rotation", "mirror") else design.get(k),
                )
                check(file, at + "." + k, v, record.get(k))
            check(paths["project"].name, at + ".status", "planned", design.get("status", "planned"))
            for k, v in (
                ("dimension", doc["dimension"]),
                ("size", bundle["size"]),
                ("markerSha256", bundle["marker_sha256"]),
                ("maxInclusive", end),
            ):
                check(file, at + "." + k, v, record.get(k))
            is_placed = receipt is not None and receipt.get("instanceId") == uid
            check(
                file,
                at + ".status",
                "placed" if is_placed else "planned",
                record.get("status"),
                "Use a matching WorldStudio project and complete GameBridge receipt. A plan alone cannot establish placement.",
            )
            if not is_placed and "receipt" in record:
                fail(file, at + ".receipt", "absent on a plan", record["receipt"])
            keep = uid == instance_id or (instance_id is None and len(rows) == 1)
            if not (keep or is_placed):
                continue
            plan, _ = _projection(
                paths["structure"], origin, dimension=doc["dimension"], instance_id=uid, checked=checked
            )
            if is_placed:
                placed.append(uid)
                plan["receipt"] = _receipt(
                    paths["receipt"].name, receipt, record, plan, meta, pins["layout"]["sha256"], doc["seed"]
                )
                plan["status"] = "placed"
            if keep:
                selected = plan
        if receipt is not None:
            check(file, "receipt.instanceId", [receipt["instanceId"]], placed)
        if selected is None:
            fail(
                file,
                "instanceId",
                sorted(seen),
                instance_id,
                "Select one exact --instance-id from this placement.",
                "missing_reference",
            )
        selected["dependencies"] = [dependency(source.parent, file, doc["id"], doc["revision"])]
        selected.update(
            placementId=doc["id"],
            placementRevision=doc["revision"],
            seed=doc["seed"],
            terrain="sampled" if "grid" in paths else "incomplete" if meta else "absent",
        )
        return selected


def placement_path(plan, uid, distance):
    """Paths in read_placement are already in world space. Never add the origin again."""
    for p in plan["paths"]:
        if p["uid"] == uid:
            return {"uid": uid, "distance": distance, "point": sample_path(p, distance)}
    fail(
        "geometry.json",
        "paths[].uid",
        "a published path UID",
        uid,
        "Use an exact path UID from geometry.json.",
        "missing_reference",
    )


def projection_query(plan, uid, distance=None):
    """Return one binding with provenance but without unrelated mesh, column or marker data."""
    if uid is None:
        if distance is not None:
            fail(
                "geometry.json",
                "uid",
                "path UID for distance query",
                None,
                "Provide --uid with --distance.",
                "usage",
            )
        return plan
    header = {
        k: v
        for k, v in plan.items()
        if k not in ("markers", "pieces", "surfaces", "paths", "entrances", "foundation")
    }
    if distance is not None:
        return {**header, **placement_path(plan, uid, distance)}
    for key, marker in plan["markers"].items():
        if marker["uid"] == uid:
            return {**header, "markers": {key: marker}}
    fail(
        "markers.json",
        "markers[].uid",
        "a published marker UID",
        uid,
        "Look up references.json and use the exact UID.",
        "missing_reference",
    )
