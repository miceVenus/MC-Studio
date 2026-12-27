"""Opt-in WEB semantics over the existing, deliberately open-ended BlockStudio marker table."""

from __future__ import annotations

import math
from collections import Counter
from pathlib import Path

from .common import StudioError, mapping, resource
from .markers import digest
from .physics import Physics
from .state import DIRECTIONS, add, pos, within
from .web_geometry import CENTER, ROLES, bound_generators, finite, vector
from .web_io import check, context, fail, read_doc

MARKERS = "blockstudio.markers/1"
FEET = (0.5, 0, 0.5)
KINDS = {
    "spawn": "feet",
    "region": "inclusiveBox",
    "trigger": "inclusiveBox",
    "path": "polyline",
    "camera": "eye",
    "loot": "block",
    "socket": "block",
    "vfx": "block",
}
CONTAINERS = {
    "minecraft:chest",
    "minecraft:trapped_chest",
    "minecraft:barrel",
    "minecraft:ender_chest",
    "minecraft:hopper",
    "minecraft:dropper",
    "minecraft:dispenser",
}


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _resource(value):
    try:
        resource(value)
        return True
    except StudioError:
        return False


def _uid(value, owner):
    if _text(value) and value.startswith("./"):
        prefix = owner.rpartition("/")[0]
        return (prefix + "/" if prefix else "") + value[2:]
    return value


def resolve_anchors(scene):
    """Resolve path-only VFX after expansion. Native exports always retain an integral compatibility cell."""
    starts = {
        m["uid"]: tuple(m["path"][0]) for m in scene.markers.values() if m["kind"] == "path" and m.get("path")
    }
    for uid, node, pose in bound_generators(scene):
        if node["op"] == "curve":
            point = pose.point(node["points"][0])
            starts[uid] = tuple(math.floor(x + 0.5) for x in point)
    for name, m in scene.markers.items():
        if "at" in m:
            continue
        path = _uid(m["data"].get("pathUid"), m["uid"])
        if not _text(path) or path not in starts:
            fail(
                "scene.json",
                f"markers[{name}].data.pathUid",
                "a path or named curve UID",
                path,
                "Restore the referenced path or specify a valid stable UID.",
                "missing_reference",
            )
        if not within(starts[path], scene.size):
            fail("scene.json", f"markers[{name}].at", "path start in the template", starts[path])
        m["at"] = starts[path]


def check_markers(doc, file="markers.json"):
    """Verify even flattened or externally supplied original-project world coordinates before translating."""
    with context(file):
        check(file, "format", MARKERS, doc.get("format"))
        resource(doc["id"])
        size = pos(doc["size"], lo=1, hi=1024)
        origin = pos(doc["origin"])
        markers = mapping(doc["markers"])
        check(file, "count", len(markers), doc.get("count"))
        check(file, "sha256", digest(markers), doc.get("sha256"))
        seen = set()
        for name, m in markers.items():
            field = f"markers[{name}]"
            with context(file, field):
                mapping(m)
                uid = m.get("uid")
                if not _text(uid) or uid in seen:
                    fail(file, field + ".uid", "a unique stable UID", uid)
                seen.add(uid)
                check(file, field + ".group", name.rpartition("/")[0], m.get("group"))
                if not _text(m.get("kind")):
                    fail(file, field + ".kind", "nonempty kind", m.get("kind"))
                if "facing" in m and m["facing"] not in (*DIRECTIONS, "up", "down"):
                    fail(file, field + ".facing", "a cardinal direction, up or down", m["facing"])
                mapping(m["data"])
                for key, wkey in (("at", "world"), ("to", "world_to"), ("path", "world_path")):
                    if key != "at" and key not in m and wkey not in m:
                        continue
                    coords = m.get(key)
                    if key == "path":
                        if not isinstance(coords, (list, tuple)) or not coords:
                            fail(file, field + ".path", "nonempty array", coords)
                    else:
                        coords = [coords]
                    expected = []
                    for i, p in enumerate(coords):
                        place = field + "." + key + (f"[{i}]" if key == "path" else "")
                        if not vector(p) or any(type(x) is not int for x in p) or not within(p, size):
                            fail(
                                file,
                                place,
                                {"localCellInside": list(size)},
                                p,
                                "Keep external spawn points in the world plan. Never clamp them into the template.",
                            )
                        expected.append(list(add(p, origin)))
                    actual = m.get(wkey)
                    absolute = actual if key == "path" else [actual]
                    if not isinstance(absolute, (tuple, list)) or not all(
                        vector(p) and all(type(x) is int for x in p) for p in absolute
                    ):
                        fail(file, field + "." + wkey, "integer source world coordinates", actual)
                    if key == "path" and isinstance(actual, (tuple, list)):
                        actual = [list(p) if isinstance(p, tuple) else p for p in actual]
                    elif isinstance(actual, tuple):
                        actual = list(actual)
                    check(
                        file,
                        field + "." + wkey,
                        expected if key == "path" else expected[0],
                        actual,
                        "Regenerate original world coordinates from the local cells and original origin.",
                    )


def _identities(table, geometry=None):
    refs = {m["uid"]: (path, m["kind"]) for path, m in table.items()}
    if geometry:
        for key, kind in (("paths", "curve"), ("surfaces", "surface")):
            for item in geometry[key]:
                refs.setdefault(item["uid"], (None, kind))
    return refs


def _changes(scene, previous, current):
    invalid = []
    renamed = []
    if previous is not None:
        source = Path(previous)
        if source.is_dir() or source.name == "bundle.json":
            from .web import read_bundle

            old = read_bundle(source)
            doc = old["markers"]
            geometry = old["geometry"]
        else:
            doc = read_doc(source, MARKERS)
            check_markers(doc, source.name)
            geometry = None
        check(source.name, "id", scene.id, doc["id"], "Compare revisions of the same structure ID.")
        for uid, (path, kind) in sorted(_identities(doc["markers"], geometry).items()):
            base = {"structureId": scene.id, "uid": uid, "previousPath": path, "previousKind": kind}
            if uid not in current:
                invalid.append({**base, "reason": "missing"})
            elif kind != current[uid][1]:
                invalid.append({**base, "reason": "kindChanged", "kind": current[uid][1]})
            elif path != current[uid][0]:
                renamed.append({**base, "path": current[uid][0]})
    return invalid, renamed


def validate_web(
    scene, *, previous=None, geometry=None, inspect_blocks=True, file="markers.json", worldstudio=False
):
    """Validate known WEB kinds. Custom kinds pass through. Compare a previous marker file or WEB directory."""
    identities = _identities(scene.markers, geometry)
    if geometry is None:
        for uid, node, _ in bound_generators(scene):
            identities[uid] = (None, node["op"])
    invalid, renamed = _changes(scene, previous, identities)
    issues = []
    warnings = []
    refs = []
    targets = {m["uid"]: m for m in scene.markers.values()}
    paths = {
        k for k, (name, kind) in identities.items() if kind == "path" or (kind == "curve" and name is None)
    }
    loot = {}
    containers = {}
    physics = None

    def inspect_marker(name, m):
        nonlocal physics
        uid, kind, at, data = m["uid"], m["kind"], m["at"], m["data"]
        ref = {
            "structureId": scene.id,
            "uid": uid,
            "path": name,
            "kind": kind,
            "target": KINDS.get(kind, "block"),
        }
        refs.append(ref)

        def issue(
            key,
            expected,
            actual,
            hint="Correct this marker in the source scene and export it again.",
            *,
            warning=False,
        ):
            (warnings if warning else issues).append(
                {
                    "file": str(file),
                    "at": f"markers[{name}].{key}",
                    "uid": uid,
                    "cell": list(at),
                    "world": list(scene.world(at)),
                    "expected": expected,
                    "actual": actual,
                    "hint": hint,
                }
            )

        def text_field(key):
            if not _text(data.get(key)):
                issue("data." + key, "nonempty text", data.get(key))

        def nonnegative(key, default=None):
            value = data.get(key, default)
            if type(value) is not int or not 0 <= value <= 1024:
                issue("data." + key, "integer in [0,1024]", value)

        if kind == "spawn":
            ref["feet"] = list(add(at, FEET))
            if "entity" in data and not _resource(data["entity"]):
                issue("data.entity", "namespace:path", data["entity"])
            if "entity" not in data and not _text(data.get("role")):
                issue("data.role", "role or a namespaced data.entity", data.get("role"))
        elif kind in ("region", "trigger"):
            text_field("purpose")
            if "to" not in m:
                issue("to", "inclusive opposite corner", None)
            shape = data.get("shape", "box")
            if shape not in ("box", "cylinder", "sphere"):
                issue("data.shape", "box, cylinder or sphere", shape)
            elif shape != "box":
                if not finite(data.get("radius")) or data["radius"] <= 0:
                    issue("data.radius", "positive radius in blocks", data.get("radius"))
                ref["shape"] = shape
            if data.get("purpose") in ("foundation", "entrance"):
                if kind != "region" or shape != "box":
                    issue(
                        "kind", "box-shaped region for foundation or entrance", {"kind": kind, "shape": shape}
                    )
                if data["purpose"] == "foundation":
                    if data.get("role") not in ROLES:
                        issue("data.role", list(ROLES), data.get("role"))
                    nonnegative("maxDrop", 0)
                else:
                    nonnegative("maxStep")
                    step = data.get("maxStep")
                    if type(step) is int and 64 < step <= 1024:
                        issue(
                            "data.maxStep",
                            "0..64 for WorldStudio",
                            step,
                            "Use an entrance step of at most 64 blocks for WorldStudio.",
                            warning=not worldstudio,
                        )
                    if "to" in m:
                        volume = math.prod(abs(b - a) + 1 for a, b in zip(at, m["to"]))
                        if volume > 262144:
                            issue(
                                "to",
                                "at most 262144 entrance cells for WorldStudio",
                                volume,
                                "Split this clearance box into smaller named entrances.",
                                warning=not worldstudio,
                            )
        elif kind == "path":
            text_field("purpose")
            if len({tuple(p) for p in m.get("path", ())}) < 2:
                issue("path", "at least two distinct ordered positions", m.get("path"))
            if type(data.get("closed", False)) is not bool:
                issue("data.closed", "boolean", data["closed"])
            offset = data.get("pointOffset", (0, 0, 0))
            if not vector(offset) or not all(0 <= x <= 1 for x in offset):
                issue("data.pointOffset", "three offsets within [0,1]", offset)
        elif kind == "camera":
            offset = data.get("eyeOffset")
            if not vector(offset):
                issue("data.eyeOffset", "explicit XYZ offset from the cell corner, in blocks", offset)
            else:
                eye = add(at, offset)
                ref["eye"] = list(eye)
                if not within(eye, scene.size):
                    issue("data.eyeOffset", "eye inside template", list(eye))
                elif inspect_blocks:
                    if physics is None:
                        physics = Physics(scene)
                    hit = physics.obstruction(
                        (*[x - 0.001 for x in eye], *[x + 0.001 for x in eye]), fluids=True
                    )
                    if hit:
                        issue(
                            "data.eyeOffset",
                            "unobstructed eye",
                            hit,
                            "Move the camera above the floor and away from solids.",
                        )
            point = _uid(data.get("target"), uid)
            if "to" in m and point is not None:
                issue("data.target", "choose to or data.target, not both", point)
            elif "to" in m:
                ref["look"] = list(add(m["to"], CENTER))
            elif vector(point):
                ref["look"] = list(point)
            elif _text(point) and point in targets and point != uid:
                ref["targetUid"] = point
                ref["look"] = list(add(targets[point]["at"], CENTER))
            else:
                issue("data.target", "a local point, another marker UID or marker.to", point)
            if "look" in ref and "targetUid" not in ref:
                issue(
                    "data.target",
                    "another marker UID for WorldStudio",
                    point if point is not None else m.get("to"),
                    "Give the target a stable marker UID, set data.target to it and remove to. Generic WEB cameras also accept points.",
                    warning=not worldstudio,
                )
            if ref.get("eye") and ref["eye"] == ref.get("look"):
                issue("data.target", "point distinct from the camera eye", ref["eye"])
            if not finite(data.get("fov")) or not 0 < data["fov"] < 180:
                issue("data.fov", "degrees in (0,180)", data.get("fov"))
        elif kind == "loot":
            text_field("purpose")
            text_field("lootId")
            label = data.get("lootId")
            if _text(label):
                if label in loot:
                    issue("data.lootId", "unique container ID", {"value": label, "other": loot[label]})
                loot[label] = uid
            if tuple(at) in containers:
                issue("at", "one marker per container", {"other": containers[tuple(at)]})
            containers[tuple(at)] = uid
            if inspect_blocks:
                cell = scene.grid.get(tuple(at))
                state = cell.state.id if cell else None
                declared = data.get("container")
                if declared is not None and (not _resource(declared) or declared != state):
                    issue("data.container", state, declared)
                if (
                    not cell
                    or cell.state.air
                    or (
                        state not in CONTAINERS
                        and not state.endswith("shulker_box")
                        and (state.startswith("minecraft:") or state != declared)
                    )
                ):
                    issue(
                        "at",
                        "a placed container",
                        state,
                        "For mod containers supply the actual data.container block ID.",
                    )
                if state and state.endswith("chest"):
                    above = add(at, (0, 1, 0))
                    lid = scene.grid.get(above)
                    if not lid:
                        issue(
                            "at",
                            "verified clearance above the lid",
                            {"unwritten": above},
                            "Specify explicit air or verify the terrain above this container in the game.",
                            warning=True,
                        )
                    elif not lid.state.air:
                        issue(
                            "at",
                            "an air cell above the lid",
                            {"cell": above, "state": str(lid.state)},
                            "Leave a free cell above the lid or test a custom container separately.",
                        )
        elif kind == "socket":
            text_field("connection")
            if "facing" not in m:
                issue("facing", "required structure connector orientation", None)
        elif kind == "vfx":
            if not _resource(data.get("effect")):
                issue("data.effect", "namespace:path", data.get("effect"))
            if not finite(data.get("range")) or data["range"] < 0:
                issue("data.range", "nonnegative distance in blocks", data.get("range"))
            if "pathUid" in data:
                path = _uid(data["pathUid"], uid)
                if not _text(path) or path not in paths:
                    issue(
                        "data.pathUid",
                        "an exported path UID",
                        path,
                        "Restore the referenced path or update the binding to an existing UID.",
                    )
                else:
                    ref.update(target="path", pathUid=path)

        # The shared geometry reader resolves only full UIDs from the native marker table.
        # Authoring may use relative UIDs. An already-published package cannot be rewritten on verify.
        if not worldstudio or geometry is not None:
            for key, resolved in (("pathUid", "pathUid"), ("target", "targetUid")):
                if resolved in ref and data.get(key) != ref[resolved]:
                    issue(
                        "data." + key,
                        ref[resolved],
                        data.get(key),
                        "Export with --worldstudio to expand the relative UID in the delivery copy.",
                        warning=not worldstudio,
                    )
        if worldstudio and kind != "vfx" and data.get("pathUid"):
            custom_path = data["pathUid"]
            if not _text(custom_path) or custom_path not in paths:
                issue(
                    "data.pathUid",
                    "published path UID",
                    custom_path,
                    "WorldStudio resolves pathUid for all marker kinds. Rename the custom payload field or reference an exported path.",
                )

    for name, m in sorted(scene.markers.items()):
        inspect_marker(name, m)
    return {
        "valid": not issues,
        "id": scene.id,
        "revision": scene.project_revision,
        "count": len(refs),
        "counts": dict(sorted(Counter(r["kind"] for r in refs).items())),
        "references": refs,
        "invalidated": invalid,
        "renamed": renamed,
        "issues": issues,
        "warnings": warnings,
        "collisionApproximation": sorted(physics.approximate) if physics else [],
    }


def require_valid(report):
    if report["issues"]:
        err = report["issues"][0]
        raise StudioError(
            "web_marker", "WEB marker validation failed", **err, issueCount=len(report["issues"])
        )
