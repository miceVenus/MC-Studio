"""Deterministic constructive solid geometry and exposed-surface weathering."""

from __future__ import annotations

import math

from .common import integer, items, mapping, number, require, resource
from .sculpt import _value
from .state import STEPS, State, add, corners, pos

MODIFIERS = {
    "boolean": ("operation left right", "material cut prefer mode"),
    "weather": ("from to rules", "intensity wetness scale seed erosion protect group"),
}
NEIGHBORS = (*STEPS, (0, 1, 0), (0, -1, 0))


def _solid(builder, operand, pose, depth, path):
    from .compiler import Compiled, name

    source = builder.scene
    if isinstance(operand, str):
        defs = source.source.get("prefabs", {})
        require(name(operand) in defs, f"Unknown solid {operand}", "unknown_prefab")
        operand = defs[operand]
    temp = Compiled(source.source, source.size, source.catalog)
    temp.unverified = source.unverified
    builder.scene = temp
    try:
        builder.run(operand, pose=pose, path=path, depth=depth + 1)
    finally:
        builder.scene = source
    require(not temp.markers, "Declare markers outside boolean operands", "boolean_marker")
    for entry in temp.warnings:
        source.warn(**entry)
    return {p: c for p, c in temp.grid.items() if not c.state.air}


def boolean(builder, node, pose, owner, mode, depth, path):
    """Isolated operands are ordinary node lists or prefabs. 'current' edits the existing grid."""
    op = node["operation"]
    require(
        op in ("union", "difference", "intersection", "xor"),
        "Expected union, difference, intersection or xor",
        "boolean",
    )
    prefer = node.get("prefer", "left")
    require(prefer in ("left", "right"), "prefer must be left or right")
    cut = node.get("cut", "omit")
    require(cut in ("air", "omit"), "cut must be air or omit")
    s = builder.scene
    in_place = node["left"] == "current"
    if in_place:
        require(mode == "replace", "Editing current geometry requires replace mode", "boolean")
        lhs = {p: c for p, c in s.grid.items() if not c.state.air}
    else:
        lhs = _solid(builder, node["left"], pose, depth, path + ".left")
    rhs = _solid(builder, node["right"], pose, depth, path + ".right")
    if op == "difference":
        result = lhs.keys() - rhs.keys()
    elif op == "intersection":
        result = lhs.keys() & rhs.keys()
    elif op == "xor":
        result = lhs.keys() ^ rhs.keys()
    else:
        result = lhs.keys() | rhs.keys()
    coating = builder.recipe(node["material"], pose) if "material" in node else None
    for p in result:
        chosen = (lhs.get(p) or rhs[p]) if prefer == "left" else (rhs.get(p) or lhs[p])
        if in_place and chosen is lhs.get(p) and not coating:
            continue
        if coating:
            require(chosen.nbt is None, "Cannot coat a block entity", "invalid_entity")
            recipe = coating
        else:
            recipe = ([(chosen.state, 1)], 1, 0, None)
        dest = chosen.group if in_place and chosen is lhs.get(p) else owner
        builder.put(p, recipe, dest, mode, chosen.nbt)
    if in_place or cut == "air":
        air = builder.recipe("minecraft:air", pose) if cut == "air" else None
        for p in lhs.keys() - result:
            if air:
                builder.put(p, air, owner, mode)
            else:
                s.grid.pop(p, None)


def field(p, scale, seed):
    """Smooth trilinear value noise. Y uses a different seed slice for each layer."""
    x, y, z = (v / scale for v in p)
    layer = math.floor(y)
    t = y - layer
    t *= t * (3 - 2 * t)
    base = seed + layer * 1531
    return (1 - t) * _value(x, z, base) + t * _value(x, z, base + 1531)


def _protected(spec, scene):
    for region in items(spec, "protect"):
        if isinstance(region, str):
            require(region in scene.markers, f"Unknown protected marker {region}", "unknown_marker")
            p = scene.markers[region]["at"]
            yield p, p
        else:
            require(len(items(region)) == 2, "protect entries are marker paths or [from,to] pairs")
            yield corners(pos(region[0]), pos(region[1]))


def _inside(p, lo, hi):
    return all(low_value <= v <= h for low_value, v, h in zip(lo, p, hi))


def weather(builder, node, pose, owner):
    from .compiler import _hash

    s = builder.scene
    intensity = number(node.get("intensity", 0.45))
    wetness = number(node.get("wetness", 0.45))
    erosion = number(node.get("erosion", 0))
    scale = number(node.get("scale", 4))
    seed = integer(node.get("seed", builder.seed))
    require(
        all(0 <= v <= 1 for v in (intensity, wetness, erosion)),
        "intensity, wetness and erosion must be in [0,1]",
    )
    require(0.25 <= scale <= 2048, "Weathering scale must be in [0.25,2048]")
    rules = {resource(key): builder.recipe(value, pose) for key, value in mapping(node["rules"]).items()}
    require(rules, "Specify at least one weathering rule")
    lo, hi = corners(pose.point(pos(node["from"])), pose.point(pos(node["to"])))
    builder.check_pos(lo)
    builder.check_pos(hi)
    group = node.get("group", owner)
    require(isinstance(group, str) and (not group or group in s.groups), "Unknown weathering group")
    protect = list(_protected(node.get("protect", []), s))
    # Always leave marked gameplay blocks, loaded block entities and buried material alone.
    reserved = {m["at"] for m in s.markers.values()}
    water = {
        p
        for p, c in s.grid.items()
        if c.state.id == "minecraft:water" or ("waterlogged", "true") in c.state.properties
    }
    air = builder.recipe("minecraft:air", pose) if erosion else None
    changes = {}
    for p, cell in s.grid.items():
        if cell.state.id not in rules or cell.nbt is not None or p in reserved or not _inside(p, lo, hi):
            continue
        if group and not (cell.group == group or cell.group.startswith(group + "/")):
            continue
        if any(_inside(p, a, b) for a, b in protect):
            continue
        exposed = 0
        damp = 0.0
        for delta in NEIGHBORS:
            q = add(p, delta)
            neighbor = s.grid.get(q)
            if not neighbor or neighbor.state.air or q in water:
                exposed += 1
            if q in water:
                damp = 1.0
            elif water and add(q, delta) in water:
                damp = max(0.55, damp)
        if not exposed:
            continue
        if erosion and exposed >= 3 and _hash(seed ^ 783, p) / 2**32 < erosion:
            changes[p] = air
            continue
        threshold = intensity + (1 - intensity) * wetness * damp * min(1.0, intensity * 5)
        noise = 0.72 * field(p, scale, seed) + 0.28 * _hash(seed ^ 249, p) / 2**32
        if noise < threshold:
            changes[p] = rules[cell.state.id]
    for p, recipe in changes.items():
        original = s.grid[p]
        builder.put(p, recipe, original.group, "replace")
        result = s.grid[p]
        allowed = s.catalog.blocks.get(result.state.id, {}).get("properties", {})
        inherited = {k: v for k, v in original.state.properties if v in allowed.get(k, ())}
        if inherited:
            state = State.make(result.state.id, {**inherited, **dict(result.state.properties)})
            builder.check(state)
            s.grid[p] = type(original)(state, original.group, None, result.node, result.generated)
