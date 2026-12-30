"""Nested scene documents and repeatable, revision-checked project edits."""

from __future__ import annotations

import copy
import fnmatch
import re
from pathlib import Path

from .cache import CompileCache
from .common import VERSION, StudioError, integer, items, keys, load, mapping, require
from .history import History
from .state import ZERO, add, pos


class Document(dict):
    """A plain scene plus the local resolution context, excluded from serialized JSON."""

    def __init__(self, source, base_dir, *, root=None, chain=()):
        super().__init__(source)
        self.folder = Path(base_dir).resolve()
        self.root = Path(root or self.folder).resolve()
        self.chain = chain

    @classmethod
    def read(cls, filename, *, root=None, chain=()):
        path = Path(filename).resolve()
        require(path.is_file(), "Project file not found", "reference", file=str(path))
        require(path not in chain, "Cyclic project reference", "reference_cycle", file=str(path))
        require(len(chain) < 24, "Project nesting limit", "limit")
        if root is not None:
            require(
                path.is_relative_to(root), "Reference escapes the project folder", "reference", file=str(path)
            )
        return cls(mapping(load(path), "scene"), path.parent, root=root, chain=(*chain, path))

    def context(self, doc):
        return type(self)(doc, self.folder, root=self.root, chain=self.chain)

    def open_reference(self, filename):
        """Allow an embedding application to restrict references to a snapshot."""
        return Document.read(self.folder / filename, root=self.root, chain=self.chain)


def reference(builder, node, pose, owner, mode):
    from .compiler import Cell, compile_scene, name

    scene = builder.scene
    key = name(node["name"])
    require(type(node.get("enabled", True)) is bool, "enabled must be a boolean")
    if not node.get("enabled", True):
        return
    require(
        isinstance(scene.source, Document),
        "File references need a document or compile_scene(...,base_dir=...)",
        "reference",
    )
    filename = node["file"]
    require(
        isinstance(filename, str)
        and not Path(filename).is_absolute()
        and Path(filename).suffix.lower() == ".json",
        "Expected a project-relative .json reference",
        "reference",
    )
    doc = scene.source.open_reference(filename)
    relative = doc.chain[-1].relative_to(doc.root).as_posix()
    revision = History.digest(doc)
    require(
        node.get("revision", revision) == revision,
        "Referenced scene changed",
        "stale_revision",
        file=relative,
        actual=revision,
    )
    require(
        doc.get("data_version", VERSION) == scene.source.get("data_version", VERSION),
        "Migrate projects to the same DataVersion before assembling them",
        "version",
        file=filename,
    )
    if "params" in node:
        from .parameters import expand

        doc["params"] = {**doc.get("params", {}), **expand(mapping(node["params"]), builder.params)}
    try:
        patches = items(node.get("patches", []))
        require(len(patches) <= 256, "Too many reference edit transactions", "limit")
        cache = builder.cache
        sub = None
        start = 0
        if cache is not None:
            context = (
                doc.chain,
                doc.root,
                History.digest(doc),
                scene.catalog if scene.catalog.blocks else None,
                builder.strict,
            )
            stages = [context]
            for changes in patches:
                stages.append((*context, History.digest([stages[-1][-1], changes])))
            for i in reversed(range(len(stages))):
                sub = cache.project(stages[i])
                if sub is not None:
                    doc, start = sub.source, i
                    break
        if sub is None:
            sub = compile_scene(doc, catalog=scene.catalog, strict=builder.strict, cache=cache)
            if cache is not None:
                cache.store_project(stages[0], sub)
        for i, changes in enumerate(patches[start:], start + 1):
            doc = patch_scene(doc, changes, compiled=sub)
            sub = compile_scene(doc, catalog=scene.catalog, strict=builder.strict, cache=cache)
            if cache is not None:
                cache.store_project(stages[i], sub)
    except StudioError as exc:
        exc.details.setdefault("file", relative)
        raise
    group = f"{owner}/{key}" if owner else key
    uid = builder.current.removeprefix("@").replace("/@", "/")
    placement = pose.child(pos(node.get("at", ZERO)), node.get("rotate", 0), node.get("mirror", "none"))
    require(group not in scene.groups, f"Duplicate reference {group}", "duplicate_group")
    for dep, value in {relative: revision, **sub.dependencies}.items():
        require(
            scene.dependencies.get(dep, value) == value,
            "Reference changed during compilation",
            "stale_revision",
            file=dep,
        )
        scene.dependencies[dep] = value
    scene.unverified.update(sub.unverified)
    scene.groups[group] = {
        "uid": uid,
        "at": placement.offset,
        "world": scene.world(placement.offset),
        "rotate": 90 * placement.turns,
        "mirror_x": placement.flip,
        "file": relative,
        "source": scene.operations[builder.current]["source"],
        "revision": revision,
        "operation": builder.current,
        "group": owner,
        "params": doc.get("params", {}),
    }
    for path, g in sub.groups.items():
        child = placement.child(g["at"], g["rotate"], "x" if g["mirror_x"] else "none")
        scene.groups[f"{group}/{path}"] = {
            **g,
            "at": child.offset,
            "world": scene.world(child.offset),
            "rotate": 90 * child.turns,
            "mirror_x": child.flip,
            "uid": uid + "/" + g["uid"],
            "file": g.get("file", relative),
            "mount": builder.current,
            "source_uid": g["uid"],
            "group": group + ("/" + g["group"] if g.get("group") else ""),
            "operation": uid + "/" + g["operation"] if g.get("operation") else None,
        }
    require(len(scene.groups) <= 50000, "Too many groups", "limit")

    def nested(g):
        return group + ("/" + g if g else "")

    def nested_id(identifier):
        return uid + "/" + identifier if identifier else ""

    for op, origin in sub.operations.items():
        new = nested_id(op)
        scene.operations[new] = {
            **origin,
            "group": nested(origin["group"]),
            "file": origin.get("file", relative),
            "uid": new,
            "source_uid": op,
            "mount": builder.current,
        }
        if op in sub.definitions:
            original, resolved, params, frame = sub.definitions[op]
            local = placement.child(frame.offset, frame.turns * 90, "x" if frame.flip else "none")
            scene.definitions[new] = (original, resolved, params, local)
    for (a, b), entry in sub.overlaps.items():
        first, second = nested(a), nested(b)
        scene.overlaps[first, second] = {
            **entry,
            "from": first,
            "to": second,
            "examples": [placement.point(p) for p in entry["examples"]],
        }
    old = builder.replacements
    builder.replacements = {**old, **mapping(node.get("replace", {}))}
    try:
        recipes = {s: builder.recipe(str(s), placement) for s in {c.state for c in sub.grid.values()}}
        for p, c in sub.grid.items():
            world = placement.point(p)
            before = scene.writes
            builder.put(world, recipes[c.state], nested(c.group), mode, c.nbt)
            if scene.writes > before:
                cell = scene.grid[world]
                scene.grid[world] = Cell(
                    cell.state, cell.group, cell.nbt, nested_id(c.node), nested_id(c.generated)
                )
    finally:
        builder.replacements = old
    for path, marker in sub.markers.items():
        m = {
            **marker,
            "group": nested(marker["group"]),
            "uid": nested_id(marker["uid"]),
            "at": placement.point(marker["at"]),
        }
        builder.check_pos(m["at"])
        if "to" in marker:
            m["to"] = placement.point(marker["to"])
            builder.check_pos(m["to"])
        if "path" in marker:
            m["path"] = [placement.point(q) for q in marker["path"]]
            for q in m["path"]:
                builder.check_pos(q)
        if "facing" in marker:
            m["facing"] = placement.facing(marker["facing"])
        require(
            nested(path) not in scene.markers,
            "Duplicate referenced marker",
            "duplicate_marker",
            marker=nested(path),
        )
        scene.markers[nested(path)] = m
    for entry in sub.entities:
        # Rotate around voxel centres, not the corner at (0, 0, 0).
        p = placement.point(add(entry["pos"], (-0.5, 0, -0.5)))
        scene.entities.append(
            {
                **entry,
                "pos": list(add(p, (0.5, 0, 0.5))),
                "blockPos": list(placement.point(entry["blockPos"])),
            }
        )
    if (placement.turns or placement.flip) and (sub.entities or any(c.nbt for c in sub.grid.values())):
        scene.warn("opaque_nbt", "Check custom directional NBT after transforming a reference", group=group)
    for warning in sub.warnings:
        if warning["code"] != "unverified_states":
            scene.warn(**{**warning, "file": relative})


def _locate(doc, path):
    # Source locations are generated internally. Only follow lists of declared nodes.
    if path.startswith("prefabs."):
        head, rest = path[8:].split("[", 1)
        current = doc["prefabs"][head]
        rest = "[" + rest
    else:
        require(path.startswith("nodes["), "Cannot edit this node in the parent", "patch", source=path)
        current = doc["nodes"]
        rest = path[5:]
    while rest:
        match = re.match(r"^\[(\d+)\]", rest)
        require(match, "Invalid node location", "patch", source=path)
        node = current[int(match.group(1))]
        rest = rest[len(match.group(0)) :]
        if not rest:
            return current, node
        require(rest.startswith(".nodes["), "Edit this node in its definition", "patch", source=path)
        current = node["nodes"]
        rest = rest[6:]
    raise StudioError("patch", "Missing node location")


def _assign(obj, key, value):
    parts = key.split(".")
    for part in parts[:-1]:
        if isinstance(obj, list):
            obj = obj[integer(int(part), 0, len(obj) - 1)]
        else:
            obj = mapping(obj).setdefault(part, {})
    if isinstance(obj, list):
        obj[integer(int(parts[-1]), 0, len(obj) - 1)] = value
    else:
        mapping(obj)[parts[-1]] = value


def _editable(result, scene, record, *, copying=False):
    """Find the closest private override for a shared prefab or repeated ancestor."""
    path = record["source"]
    siblings, base = _locate(result, path)
    obj = base
    parent = scene.groups.get(record.get("group"))
    if parent:
        # Does this node live below an array instance or imported definition?
        cursor = parent
        shared = path.startswith("prefabs.")
        while cursor:
            if "element" in cursor or cursor["source"].startswith("prefabs."):
                shared = True
                break
            cursor = scene.groups.get(cursor.get("group"))
        if shared or record.get("uid") and "overrides" in _locate(result, parent["source"])[1]:
            _, container, _ = _editable(result, scene, parent)
            segment = record.get("operation") or record["uid"]
            segment = segment.rsplit("@", 1)[-1]
            obj = container.setdefault("overrides", {}).setdefault(segment, {})
            siblings = None
    if "element" in record and not copying:
        obj = obj.setdefault("elements", {}).setdefault(str(record["element"]), {})
        siblings = None
        base = {}
    return siblings, obj, base


def pixel_change(scene, image, x, y, change, *, target="component"):
    """Resolve a pixel against the exact source graph it was rendered from."""
    from .picking import PickMap

    with PickMap(image) as index:
        return _pixel_change(scene, index, x, y, change, target, scene.project_revision)


def _pixel_change(scene, index, x, y, change, target, actual):
    hit = index.pick(x, y, radius=0)
    require(
        scene.id == hit["scene"] and actual == hit["project_revision"],
        "This image was rendered from another revision. Render again before editing.",
        "stale_image",
        actual=actual,
        expected=hit["project_revision"],
        scene=scene.id,
        changed_files=sorted(
            k
            for k in set(scene.dependencies) | set(index.doc.get("dependencies", {}))
            if scene.dependencies.get(k) != index.doc.get("dependencies", {}).get(k)
        ),
    )
    require(hit["hit"], "This pixel is background", "no_hit", pixel=[x, y])
    live = scene.inspect(tuple(hit["pos"]))
    require(
        live["state"] == hit["state"]
        and live["group"] == hit["group"]
        and live["node"]
        and live["node"]["uid"] == hit["node"]["uid"],
        "The block under this pixel has changed. Check the profile or re-render.",
        "stale_image",
        pos=hit["pos"],
    )
    if target == "voxel":
        from .retouch import correction

        return hit, correction(scene, hit, change)
    require(
        target in ("component", "node", "generated_by"),
        "Choose component, node, generated_by or voxel",
        "patch",
    )
    selected = hit[target]
    require(
        selected and selected.get("uid"),
        "No target here. Choose a node or group this block first.",
        "patch",
        pos=hit["pos"],
    )
    keys(change, "set move copy append")
    require(change, "Empty pixel edit", "patch")
    return hit, {"target": selected["uid"], **change}


def pixel_changes(scene, edits, *, resolve=None):
    """Resolve each image once, apply coincident identical edits once and reject conflicts."""
    from .picking import PickMap

    require(1 <= len(items(edits)) <= 256, "Use 1–256 pixel edits in a transaction", "limit")
    images = {}
    for i, edit in enumerate(edits):
        keys(edit, "image x y target change", "image x y change")
        image = edit["image"]
        require(isinstance(image, (Path, str)), "Expected an image path", "patch", index=i)
        path = resolve(image) if resolve else Path(image).resolve()
        images.setdefault(path, []).append((i, edit))
    require(len(images) <= 32, "Use at most 32 views per transaction", "limit")
    revision = scene.project_revision
    resolved = {}
    for path, group in images.items():
        with PickMap(path) as index:
            for i, edit in group:
                try:
                    target = edit.get("target", "component")
                    hit, op = _pixel_change(
                        scene, index, edit["x"], edit["y"], edit["change"], target, revision
                    )
                    key = ("voxel", tuple(hit["pos"])) if target == "voxel" else ("source", op["target"])
                    resolved[i] = (
                        key,
                        op,
                        {
                            "index": i,
                            "image": str(path),
                            "pixel": hit["pixel"],
                            "pos": hit["pos"],
                            "world": hit["world"],
                            "group": hit["group"],
                            "uid": hit["node"]["uid"],
                        },
                    )
                except StudioError as exc:
                    exc.at = exc.at or f"edits[{i}]"
                    exc.details.setdefault("image", str(path))
                    raise
    unique = {}
    picks = []
    for i in range(len(edits)):
        key, op, hit = resolved[i]
        if key in unique:
            original, first = unique[key]
            require(
                original == op,
                "Different changes target the same voxel or source. Merge them into one edit.",
                "pixel_conflict",
                first=first,
                index=i,
                pos=hit["pos"],
                node=hit["uid"],
            )
            hit["duplicate_of"] = first
        else:
            unique[key] = (op, i)
        picks.append(hit)
    return {
        "picks": picks,
        "changes": [op for op, _ in unique.values()],
        "requested": len(edits),
        "applied": len(unique),
    }


def patch_scene(source, changes, *, compiled=None):
    """Apply a transaction to a copy. Targets resolve against the pre-edit hierarchy."""
    from .compiler import compile_scene, name

    scene = compiled or compile_scene(source)
    result = copy.deepcopy(source)
    targets = {**scene.operations, **scene.groups}
    targets.update({v["uid"]: v for v in scene.groups.values()})

    def index_hidden(nodes, owner, path):
        for i, node in enumerate(nodes):
            if node["op"] not in ("group", "instance", "reference"):
                continue
            label = node["name"]
            if not isinstance(label, str):
                continue
            group = owner + "/" + label if owner else label
            loc = f"{path}[{i}]"
            record = {"source": loc, "group": owner, "uid": group}
            targets.setdefault(group, record)
            if "uid" in node:
                targets.setdefault((owner + "/" if owner else "") + node["uid"], record)
            repetition = node.get("radial", node.get("repeat", {}))
            if (
                "only" not in node
                and type(repetition.get("count")) is int
                and 1 < repetition["count"] <= 4096
            ):
                for j in range(repetition["count"]):
                    targets.setdefault(f"{group}[{j}]", {**record, "element": j})
            index_hidden(node.get("nodes", []), group, loc + ".nodes")

    index_hidden(source["nodes"], "", "nodes")
    batch = changes if isinstance(changes, list) else [changes]
    require(batch, "Empty patch", "patch")
    mounted = {}
    for i, change in enumerate(batch):
        try:
            keys(change, "target set move copy append", "target")
            require(len(change) > 1, "Empty edit", "patch")
            selector = change["target"]
            require(isinstance(selector, str), "Patch target must be a path or node ID", "patch")
            if selector == "$scene":
                matches = [(selector, None)]
            elif selector in targets:
                matches = [(selector, targets[selector])]
            else:
                matches = [(k, v) for k, v in scene.groups.items() if fnmatch.fnmatchcase(k, selector)]
                if not matches:
                    # A hidden child may now be absent from the expanded hierarchy.
                    for group, g in scene.groups.items():
                        if "revision" not in g or g.get("mount"):
                            continue
                        prefix = next(
                            (s + "/" for s in (group, g["uid"]) if selector.startswith(s + "/")), None
                        )
                        if prefix:
                            matches = [
                                (selector, {"mount": g["operation"], "source_uid": selector[len(prefix) :]})
                            ]
                            break
            require(matches, f"Unknown edit target {selector}", "unknown_group")
            seen = set()
            for _label, record in matches:
                base = {}
                if record is None:
                    obj = result
                    siblings = None
                else:
                    if record.get("mount"):
                        mount = record["mount"]
                        if mount not in mounted:
                            _, ref, _ = _editable(result, scene, scene.operations[mount])
                            mounted[mount] = []
                            ref.setdefault("patches", []).append(mounted[mount])
                        mounted[mount].append({**copy.deepcopy(change), "target": record["source_uid"]})
                        continue
                    siblings, obj, base = _editable(result, scene, record, copying="copy" in change)
                    if id(obj) in seen:
                        continue
                    seen.add(id(obj))
                if "copy" in change:
                    require(
                        siblings is not None
                        and len(matches) == 1
                        and obj["op"] in ("group", "instance", "reference"),
                        "Copy one source group at a time",
                        "patch",
                    )
                    obj = copy.deepcopy(obj)
                    obj["name"] = name(change["copy"])
                    obj.pop("uid", None)
                    if "element" in record:
                        obj["only"] = record["element"]
                    siblings.append(obj)
                if "move" in change:
                    indexed = record is not None and "element" in record and "copy" not in change
                    kind = obj.get("op", base.get("op"))
                    require(
                        indexed or kind in ("group", "instance", "marker", "reference"),
                        "Move a group or marker",
                        "patch",
                    )
                    delta = pos(change["move"])
                    field = "offset" if indexed else "at"
                    obj[field] = list(add(pos(obj.get(field, base.get(field, ZERO))), delta))
                    if kind == "marker":
                        current = {**base, **obj}
                        if "to" in current:
                            obj["to"] = list(add(pos(current["to"]), delta))
                        if "path" in current:
                            obj["path"] = [list(add(pos(v), delta)) for v in current["path"]]
                for field, value in mapping(change.get("set", {})).items():
                    root = field.split(".")[0]
                    if "." in field and root not in obj and root in base:
                        obj[root] = copy.deepcopy(base[root])
                    if field == "name" and "uid" not in obj and "name" in obj:
                        obj["uid"] = obj["name"]
                    _assign(obj, field, copy.deepcopy(value))
                if "append" in change:
                    require(isinstance(obj.get("nodes"), list), "Append to a group or $scene", "patch")
                    obj["nodes"].extend(copy.deepcopy(items(change["append"])))
        except StudioError as exc:
            exc.at = exc.at or f"patch[{i}]"
            raise
    return result


class Project:
    """Keep one object alive for incremental generate → inspect → patch cycles."""

    def __init__(self, source, *, catalog=None, strict=False):
        self.path = Path(source) if isinstance(source, (str, Path)) else None
        self.source = Document.read(source) if self.path else source
        self.options = dict(catalog=catalog, strict=strict, cache=CompileCache())
        from .compiler import compile_scene

        self.scene = compile_scene(self.source, **self.options)

    def node(self, uid, *, limit=16, offset=0):
        from .inspect import describe_node

        return describe_node(self.scene, uid, limit=limit, offset=offset)

    def patch_pixel(self, image, x, y, change, *, target="component", **options):
        hit, op = pixel_change(self.scene, image, x, y, change, target=target)
        return {"pick": hit, "change": op, **self.patch(op, **options)}

    def patch_pixels(self, edits, **options):
        """Edit up to 256 pixels across fixed views of one revision in a single undoable transaction."""
        batch = pixel_changes(self.scene, edits)
        return {**batch, **self.patch(batch["changes"], **options)}

    def patch(self, changes, *, expect=None, dry_run=False, note="patch"):
        from .compiler import compile_scene
        from .inspect import diff

        before = History.digest(self.source)
        require(
            expect is None
            or (
                len(expect) >= 8
                and (before.startswith(expect) or self.scene.project_revision.startswith(expect))
            ),
            "Stale edit target",
            "stale_revision",
            actual=before,
            project_revision=self.scene.project_revision,
        )
        new = patch_scene(self.source, changes, compiled=self.scene)
        updated = compile_scene(new, **self.options)
        for dep, rev in self.scene.dependencies.items():
            if dep in updated.dependencies:
                require(
                    updated.dependencies[dep] == rev,
                    "Dependency changed during edit",
                    "stale_revision",
                    file=dep,
                )
        result = {
            "before": before,
            "after": History.digest(new),
            "dry_run": dry_run,
            "project_revision": updated.project_revision,
            "delta": diff(self.scene, updated),
            **updated.summary(),
        }
        if not dry_run:
            if self.path:
                result.update(History(self.path).replace(new, note, before))
            self.source, self.scene = new, updated
        return result
