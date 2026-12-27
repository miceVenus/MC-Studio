"""Local rigid edits. Read the whole selection before writing, even for overlapping moves."""

from __future__ import annotations

from .common import require, resource
from .state import ZERO, add, corners, pos, scale


def transform(builder, node, pose, owner):
    from .compiler import Cell, name

    s = builder.scene
    inv = pose.inverse()
    a, b = pos(node["from"]), pos(node["to"])
    lo, hi = corners(pose.point(a), pose.point(b))
    pivot = pos(node.get("pivot", a))
    shift = pos(node.get("offset", ZERO))
    target = pose.child(add(pivot, shift), node.get("rotate", 0), node.get("mirror", "none"))
    world = target.child(inv.offset, inv.turns * 90, "x" if inv.flip else "none")
    copy = node.get("copy", False)
    require(type(copy) is bool, "copy must be true or false")
    include = node.get("markers", "match" not in node)
    require(type(include) is bool, "markers must be true or false")
    mode = node.get("mode", "error")
    require(mode in ("error", "replace"), "transform supports mode error or replace")
    vacate = node.get("vacate", "omit")
    require(vacate in ("air", "omit"), "vacate must be air or omit")
    match = resource(node["match"]) if "match" in node else None
    only = node.get("group", "")
    require(
        isinstance(only, str) and (not only or only in s.groups),
        f"Unknown source group {only}",
        "unknown_group",
    )
    prefix = ""
    if "name" in node:
        prefix = (owner + "/" if owner else "") + name(node["name"])
        require(prefix not in s.groups, f"Duplicate group {prefix}", "duplicate_group")
    require(not copy or prefix, "Copies require a new group name", "missing_field")

    def contains(p):
        return all(low_value <= v <= h for low_value, v, h in zip(lo, p, hi))

    def member(g):
        return all(not root or g == root or g.startswith(root + "/") for root in (owner, only))

    def dest(p):
        q = target.point(add(inv.point(p), scale(pivot, -1)))
        builder.check_pos(q)
        return q

    selected = {
        p: c
        for p, c in s.grid.items()
        if contains(p) and member(c.group) and (not match or c.state.id == match)
    }
    require(selected, "No blocks matched the selection", "empty_selection")
    for entity in s.entities:
        require(
            not contains(entity["blockPos"]),
            "Move entity records explicitly before transforming this region",
            "entity_transform",
        )
    updates = {}
    for p, cell in selected.items():
        q = dest(p)
        previous = s.grid.get(q)
        if previous and not previous.state.air and (copy or q not in selected) and mode == "error":
            require(
                False,
                f"Destination {q} is occupied by {previous.state}",
                "overlap",
                pos=q,
                hint="Use mode=replace only if the overlap is intentional.",
            )
        state = cell.state
        if world.flip or world.turns:
            defaults = s.catalog.blocks.get(state.id, {}).get("default", {})
            if defaults:
                state = type(state).make(state.id, {**defaults, **dict(state.properties)})
            state = world.state(state)
            builder.check(state)
            if cell.nbt is not None:
                s.warn("opaque_nbt", "Custom NBT is unchanged by rotation. Verify directional fields.", pos=q)
        updates[q] = Cell(state, prefix or cell.group, cell.nbt, builder.current, cell.generated or cell.node)
    markers = {}
    if include:
        for k, m in s.markers.items():
            if "at" in m and contains(m["at"]) and member(k):
                key = prefix + "/" + k.split("/")[-1] if copy else k
                require(
                    not copy or (key not in s.markers and key not in markers),
                    f"Marker collision {key}",
                    "duplicate_marker",
                )
                markers[key] = {**m, "at": dest(m["at"])}
                if copy:
                    # Preserve both the operation and the source marker's stable identity on rename.
                    copy_id = builder.current.removeprefix("@").replace("/@", "/")
                    markers[key].update(group=prefix, uid=copy_id + "/" + m["uid"])
                if "to" in m:
                    markers[key]["to"] = dest(m["to"])
                if "path" in m:
                    markers[key]["path"] = [dest(t) for t in m["path"]]
                if "facing" in m:
                    markers[key]["facing"] = world.facing(m["facing"])
    if not copy:
        if vacate == "air":
            air = builder.recipe("minecraft:air", pose)
            for p, cell in selected.items():
                if p not in updates:
                    builder.put(p, air, cell.group, "replace")
        else:
            for p in selected:
                del s.grid[p]
    if prefix:
        s.groups[prefix] = {
            "at": target.offset,
            "rotate": 90 * target.turns,
            "mirror_x": target.flip,
            "source": s.operations[builder.current]["source"],
            "uid": builder.current.removeprefix("@").replace("/@", "/"),
            "world": s.world(target.offset),
            "operation": builder.current,
            "group": owner,
        }
    for q, c in updates.items():
        previous = s.grid.get(q)
        if previous and not previous.state.air and not c.state.air:
            s.record_overlap(q, previous.group, c.group)
    s.overwrites += sum(q in s.grid for q in updates)
    s.writes += len(updates)
    s.grid.update(updates)
    s.markers.update(markers)
