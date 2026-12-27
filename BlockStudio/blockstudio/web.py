"""Publish and verify a self-contained WEB exchange without changing the native export formats."""

from __future__ import annotations

import hashlib
from dataclasses import replace
from pathlib import Path

from .build import MANIFEST, _build_compiled
from .chunks import LAYOUT, assemble, split
from .common import mapping, resource, save
from .markers import export_markers
from .state import add, pos
from .templates import export_template
from .web_geometry import GEOMETRY, sample_path, validate_geometry, web_geometry
from .web_io import (
    HEX,
    check,
    context,
    dependency,
    fail,
    publish,
    read_doc,
    sha256,
    verify_dependencies,
    verify_hash,
)
from .web_markers import MARKERS, check_markers, require_valid, validate_web

BUNDLE = "web-structure/1"
REFS = "web-marker-index/1"
FILES = {
    "structure.nbt": "template",
    "markers.json": "markers",
    "layout.json": "layout",
    "manifest.json": "manifest",
    "geometry.json": "geometry",
    "references.json": "references",
}


def _native(id):
    ns, key = id.split(":")
    return f"resources/data/{ns}/structure/{key}.nbt", f"resources/data/{ns}/blockstudio/markers/{key}.json"


def _pins(root, source, paths):
    return [dependency(root, key, source["id"] + "/" + FILES[key], source["revision"]) for key in paths]


def _verify_pins(root, doc, file, paths):
    by_path = verify_dependencies(root, doc, file, required=paths)
    check(file, "dependencies.paths", sorted(paths), sorted(by_path))
    for i, d in enumerate(doc["dependencies"]):
        check(file, f"dependencies[{i}].revision", doc["revision"], d["revision"])
        check(file, f"dependencies[{i}].id", doc["id"] + "/" + FILES[d["path"]], d["id"])


def _summary(data):
    bundle, layout, geo, refs = data["bundle"], data["layout"], data["geometry"], data["references"]
    return {
        "verified": True,
        "id": bundle["id"],
        "revision": bundle["revision"],
        "origin": bundle["origin"],
        "size": bundle["size"],
        "marker_sha256": bundle["marker_sha256"],
        "records": layout["records"],
        "chunks": len(layout["chunks"]),
        "fingerprint": layout["fingerprint"],
        "markers": len(refs["references"]),
        "counts": refs["counts"],
        "paths": len(geo["paths"]),
        "surfaces": len(geo["surfaces"]),
        "columns": len(geo["foundation"]["columns"]),
        "entrances": len(geo["entrances"]),
        "invalidated": len(refs["invalidated"]),
        "renamed": len(refs["renamed"]),
        "warnings": len(refs["warnings"]),
        "verifiedStates": data["manifest"]["verified_states"],
    }


def _for_worldstudio(scene, references):
    """Resolve only documented relative bindings on a delivery copy, without changing the authoring scene."""
    markers = scene.markers.copy()
    for ref in references:
        name = ref["path"]
        marker = markers[name]
        for field, key in (("target", "targetUid"), ("pathUid", "pathUid")):
            if key in ref and marker["data"][field] != ref[key]:
                markers[name] = {**marker, "data": {**marker["data"], field: ref[key]}}
    return replace(scene, markers=markers)


def web_export(scene, output, *, previous=None, height=16, resolution=8, worldstudio=False):
    """Write one fresh, verified folder. The original build files and chunk files are byte-compatible."""
    report = validate_web(scene, previous=previous, worldstudio=worldstudio)
    require_valid(report)
    if worldstudio:
        scene = _for_worldstudio(scene, report["references"])
    header = {
        "id": scene.id,
        "revision": scene.project_revision,
        "space": "structure",
        "units": "block",
        "size": list(scene.size),
    }
    with publish(output) as root:
        split(scene, root, height=height)
        # Cache hits and misses describe this invocation, not the structure revision.
        _build_compiled(replace(scene, incremental={}), root)
        nbt, markers = _native(scene.id)
        save(root / "structure.nbt", (root / nbt).read_bytes())
        if scene.markers:
            save(root / "markers.json", (root / markers).read_bytes())
        else:
            export_markers(scene, root / "markers.json")
        marker_hash = read_doc(root / "markers.json", MARKERS)["sha256"]
        geom = web_geometry(
            scene,
            dependencies=_pins(root, header, ("markers.json", "layout.json", "structure.nbt")),
            resolution=resolution,
        )
        save(root / "geometry.json", geom)
        refs = {
            "format": REFS,
            **header,
            "dependencies": _pins(root, header, ("markers.json", "geometry.json")),
            "marker_sha256": marker_hash,
            **{
                k: report[k]
                for k in (
                    "counts",
                    "references",
                    "invalidated",
                    "renamed",
                    "warnings",
                    "collisionApproximation",
                )
            },
        }
        save(root / "references.json", refs)
        bundle = {
            "format": BUNDLE,
            **header,
            "dependencies": _pins(root, header, FILES),
            "origin": list(scene.origin),
            "marker_sha256": marker_hash,
        }
        save(root / "bundle.json", bundle)
        result = web_verify(root, worldstudio=worldstudio)
    return {**result, "bundle": str(Path(output) / "bundle.json")}


def _root(source):
    path = Path(source)
    return path.parent if path.name == "bundle.json" and not path.is_dir() else path


def read_bundle(source):
    """Fail closed on dependency errors, mixed revisions, changed offsets or an inconsistent native join."""
    root = _root(source)
    file = "bundle.json"
    bundle = read_doc(root / file, BUNDLE)
    with context(file):
        rid = resource(bundle["id"])
        revision = bundle.get("revision")
        if not isinstance(revision, str) or not HEX.fullmatch(revision):
            fail(file, "revision", "project revision (SHA-256)", revision)
        check(file, "space", "structure", bundle.get("space"))
        check(file, "units", "block", bundle.get("units"))
        pos(bundle["size"], lo=1, hi=1024)
        pos(bundle["origin"])
        _verify_pins(root, bundle, file, FILES)
    docs = {"bundle": bundle}
    for stem, fmt in (
        ("markers", MARKERS),
        ("layout", LAYOUT),
        ("manifest", MANIFEST),
        ("geometry", GEOMETRY),
        ("references", REFS),
    ):
        name = stem + ".json"
        doc = docs[stem] = read_doc(root / name, fmt)
        for key in (
            ("id", "size", "origin")
            if stem in ("markers", "layout", "manifest")
            else ("id", "size", "revision", "space", "units")
        ):
            check(name, key, bundle[key], doc.get(key))
    markers, layout, manifest, geo, refs = (
        docs[s] for s in ("markers", "layout", "manifest", "geometry", "references")
    )
    check_markers(markers)
    for name, doc in (("bundle.json", bundle), ("layout.json", layout), ("references.json", refs)):
        check(name, "marker_sha256", markers["sha256"], doc.get("marker_sha256"))
    check("manifest.json", "project_revision", revision, manifest.get("project_revision"))
    check("manifest.json", "points", markers["markers"], manifest.get("points"))
    check("manifest.json", "markers", markers["count"], manifest.get("markers"))
    check("layout.json", "markers", markers["markers"], layout.get("markers"))
    check("layout.json", "data_version", manifest["data_version"], layout.get("data_version"))
    _verify_pins(root, geo, "geometry.json", ("markers.json", "layout.json", "structure.nbt"))
    _verify_pins(root, refs, "references.json", ("markers.json", "geometry.json"))
    nbt, table = _native(rid)
    with context("manifest.json", "files"):
        files = mapping(manifest["files"])
        for rel, digest in files.items():
            verify_hash(root, rel, digest, "manifest.json", f"files[{rel}]")
        check("manifest.json", "files." + nbt, sha256(root / "structure.nbt"), files.get(nbt))
        if markers["count"]:
            check("manifest.json", "files." + table, sha256(root / "markers.json"), files.get(table))
    with context("layout.json", "chunks"):
        for i, part in enumerate(layout["chunks"]):
            verify_hash(root, part["path"], part["sha256"], "layout.json", f"chunks[{i}]")
            if "markers" in part:
                fail(
                    "layout.json",
                    f"chunks[{i}].markers",
                    "one shared marker table only",
                    "duplicated markers",
                )
        scene = assemble(root / "layout.json")
        count = scene.summary()
        for k in ("blocks", "air", "untouched", "entities", "block_entities", "states", "block_types"):
            check("manifest.json", k, count[k], manifest.get(k))
        check(
            "structure.nbt",
            "sha256",
            sha256(root / "structure.nbt"),
            hashlib.sha256(export_template(scene)).hexdigest(),
            "The chunk join and the single-template export must agree. Restore the corresponding NBT parts.",
        )
    with context("references.json"):
        report = validate_web(scene, geometry=geo, inspect_blocks=False)
        require_valid(report)
        for k in ("counts", "references"):
            check("references.json", k, report[k], refs.get(k))
        for k in ("invalidated", "renamed", "warnings", "collisionApproximation"):
            if not isinstance(refs.get(k), list):
                fail("references.json", k, "list", refs.get(k))
    validate_geometry(geo, scene)
    docs["compiled"] = scene
    return docs


def web_verify(source, *, worldstudio=False):
    """Read all native and WEB files, validate geometry and compare the reassembled template byte for byte."""
    with context("bundle.json"):
        docs = read_bundle(source)
        if worldstudio:
            geom = docs["geometry"]
            require_valid(
                validate_web(docs["compiled"], geometry=geom, inspect_blocks=False, worldstudio=True)
            )
            for i, path in enumerate(geom["paths"]):
                if len(path["points"]) > 100_000:
                    fail(
                        "geometry.json",
                        f"paths[{i}].points",
                        "at most 100000 samples for WorldStudio",
                        len(path["points"]),
                        "Split the path into shorter segments and export the sources again.",
                        "web_path",
                    )
        return _summary(docs)


def _point(point, origin):
    return list(add(point, origin))


def _box(record, origin):
    return {**record, "at": _point(record["at"], origin), "to": _point(record["to"], origin)}


def project_web(
    source, origin, *, space="world", dimension=None, instance_id=None, rotation=0, mirror="none"
):
    """Translate a verified bundle once. Result is a plan, never a placement receipt or a gameplay action."""
    return _projection(
        source,
        origin,
        space=space,
        dimension=dimension,
        instance_id=instance_id,
        rotation=rotation,
        mirror=mirror,
    )[0]


def _projection(
    source,
    origin,
    *,
    space="world",
    dimension=None,
    instance_id=None,
    rotation=0,
    mirror="none",
    checked=None,
):
    """Return the plan and the exact assembly that was checked for this request."""
    if space not in ("world", "arena"):
        fail("projection", "space", "world or arena", space)
    check("projection", "rotation", 0, rotation, "First-round placements support translation only.")
    check("projection", "mirror", "none", mirror, "First-round placements support translation only.")
    if dimension is not None:
        resource(dimension)
    if instance_id is not None and (not isinstance(instance_id, str) or not instance_id.strip()):
        fail("projection", "instanceId", "nonempty instance ID supplied by the caller", instance_id)
    origin = pos(origin)
    docs = read_bundle(source) if checked is None else checked
    bundle, geom, refs = docs["bundle"], docs["geometry"], docs["references"]
    size = bundle["size"]
    end = [a + b - 1 for a, b in zip(origin, size)]
    pos(end)
    result = {
        "format": "web-projection/1",
        "status": "planned",
        "id": bundle["id"],
        "structureId": bundle["id"],
        "revision": bundle["revision"],
        "marker_sha256": bundle["marker_sha256"],
        "space": space,
        "units": "block",
        "dependencies": [dependency(_root(source), "bundle.json", bundle["id"], bundle["revision"])],
        "sourceOrigin": bundle["origin"],
        "origin": list(origin),
        "size": size,
        "maxInclusive": end,
        "rotation": 0,
        "mirror": "none",
        "markers": {},
    }
    if instance_id is not None:
        result["instanceId"] = instance_id
    if dimension is not None:
        result["dimension"] = dimension
    for ref in refs["references"]:
        path = ref["path"]
        m = docs["markers"]["markers"][path]
        target = {key: m[key] for key in ("uid", "kind", "group", "data", "facing") if key in m}
        for key in ("target", "targetUid", "pathUid"):
            if key in ref:
                target[key] = ref[key]
        for key in ("at", "to", "feet", "eye", "look"):
            record = ref if key in ref else m
            if key in record:
                target[key] = _point(record[key], origin)
        if "path" in m:
            target["path"] = [_point(p, origin) for p in m["path"]]
        result["markers"][path] = target
    for key, field in (("paths", "points"), ("surfaces", "vertices")):
        result[key] = [{**r, field: [_point(p, origin) for p in r[field]]} for r in geom[key]]
    base = geom["foundation"]
    result["foundation"] = {
        "coverage": base["coverage"],
        "zones": [_box(s, origin) for s in base["zones"]],
        "columns": [
            {**c, "x": c["x"] + origin[0], "z": c["z"] + origin[2], "bottom": c["bottom"] + origin[1]}
            for c in base["columns"]
        ],
    }
    result["entrances"] = [_box(b, origin) for b in geom["entrances"]]
    result["pieces"] = [
        {"id": p["id"], "offset": p["offset"], "at": _point(p["offset"], origin), "size": p["size"]}
        for p in docs["layout"]["chunks"]
    ]
    return result, docs["compiled"]


def web_sample(source, uid, distance, *, origin=None, space="world"):
    """Look up a path by exact UID. An optional origin applies one translation after interpolation."""
    docs = read_bundle(source)
    path = next((p for p in docs["geometry"]["paths"] if p["uid"] == uid), None)
    if path is None:
        fail(
            "geometry.json",
            "paths[].uid",
            "a published path UID",
            uid,
            "Read references.json or geometry.json and use the exact UID.",
            "missing_reference",
        )
    if origin is not None and space not in ("world", "arena"):
        fail("projection", "space", "world or arena", space)
    point = sample_path(path, distance)
    return {
        "structureId": docs["bundle"]["id"],
        "revision": docs["bundle"]["revision"],
        "uid": uid,
        "distance": distance,
        "length": path["arcLength"][-1],
        "closed": path["closed"],
        "space": "structure" if origin is None else space,
        "units": "block",
        "point": point if origin is None else _point(point, pos(origin)),
    }
