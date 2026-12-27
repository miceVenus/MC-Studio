"""Seeded spatial material masks and face-attached details over a frozen input field."""

from __future__ import annotations

import math
from collections import defaultdict
from itertools import product

from .common import integer, items, keys, number, require, resource
from .modifiers import _inside, _protected, field
from .state import DIRECTIONS, STEPS, State, add, corners, pos, scale, within

FACES = dict(zip((*DIRECTIONS, "up", "down"), (*STEPS, (0, 1, 0), (0, -1, 0))))
MASK = "match faces exposure corner sky near gradient noise chance seed"
OPS = {
    "dress": ("from to rules", "group protect seed"),
    "scatter": ("from to block", MASK + " group protect spacing length direction align"),
}


def _unit(x):
    require(0 <= number(x) <= 1, "Expected a probability between zero and one", "material")
    return x


def _ids(text):
    return {resource(s) for s in ([text] if isinstance(text, str) else items(text))}


class Environment:
    def __init__(self, scene):
        self.scene = scene
        self.tops = {}
        self.indices = {}
        for (x, y, z), cell in scene.grid.items():
            if not cell.state.air:
                self.tops[x, z] = max(y, self.tops.get((x, z), -1))

    def open(self, p):
        cell = self.scene.grid.get(p)
        return not cell or cell.state.air

    def sky(self, p):
        return self.tops.get((p[0], p[2]), -1) <= p[1]

    def distance(self, p, ids, radius):
        """Exact Euclidean distance to the nearest matching voxel centre inside the search band."""
        key = (frozenset(ids), radius)
        if key not in self.indices:
            groups = defaultdict(list)
            for q, cell in self.scene.grid.items():
                if cell.state.id in ids or (
                    "minecraft:water" in ids and ("waterlogged", "true") in cell.state.properties
                ):
                    groups[tuple(n // radius for n in q)].append(q)
            self.indices[key] = groups
        nearest = math.inf
        groups = self.indices[key]
        chunk = tuple(n // radius for n in p)
        for v in product((-1, 0, 1), repeat=3):
            for q in groups.get(add(chunk, v), ()):
                d = math.dist(p, q)
                if d < nearest:
                    nearest = d
                    if nearest <= 1:
                        return nearest
        return nearest


class Mask:
    def __init__(self, node, pose, seed):
        self.inv = pose.inverse()
        self.seed = integer(node.get("seed", seed))
        self.ids = _ids(node["match"]) if "match" in node else None
        self.chance = _unit(node.get("chance", 1))
        self.exposure = node.get("exposure", "surface")
        require(
            self.exposure in ("surface", "buried", "outside", "sheltered", "any"),
            "Invalid exposure, use surface, outside, buried, sheltered or any",
            "material",
        )
        self.sky = node.get("sky")
        self.corner = node.get("corner")
        for flag in (self.sky, self.corner):
            require(flag is None or type(flag) is bool, "sky and corner must be boolean", "material")
        faces = items(node.get("faces", list(FACES)))
        require(faces and all(f in FACES for f in faces), "Unknown face direction", "material")
        self.faces = [pose.facing(f) for f in faces]
        self.near = node.get("near")
        if self.near is not None:
            keys(self.near, "block distance falloff", "block distance")
            self.targets = _ids(self.near["block"])
            self.radius = integer(self.near["distance"], 1, 128)
        self.gradient = node.get("gradient")
        if self.gradient is not None:
            keys(self.gradient, "axis from to start end", "from to")
            g = self.gradient
            self.axis = "xyz".index(g.get("axis", "y"))
            self.a, self.b = number(g["from"]), number(g["to"])
            require(self.a != self.b, "Gradient needs distinct endpoints", "material")
            self.lo, self.hi = _unit(g.get("start", 1)), _unit(g.get("end", 0))
        self.noise = node.get("noise")
        if self.noise is not None:
            keys(self.noise, "scale detail", "scale")
            self.scale = number(self.noise["scale"])
            require(0.25 <= self.scale <= 2048, "Invalid noise scale")
            self.detail = _unit(self.noise.get("detail", 0.18))

    def accepts(self, env, p, cell, sides):
        from .compiler import _hash

        if self.ids and cell.state.id not in self.ids:
            return False
        if self.exposure == "buried":
            if sides:
                return False
        elif self.exposure != "any":
            if not any(f in sides for f in self.faces):
                return False
            if self.exposure in ("outside", "sheltered"):
                outside = any(env.sky(add(p, FACES[f])) for f in sides)
                if outside != (self.exposure == "outside"):
                    return False
        if self.sky is not None and self.sky != env.sky(p):
            return False
        if self.corner is not None:
            is_corner = any(k in sides for k in ("north", "south")) and any(
                k in sides for k in ("east", "west")
            )
            if is_corner != self.corner:
                return False
        chance = self.chance
        if self.gradient:
            q = self.inv.point(p)[self.axis]
            t = max(0, min(1, (q - self.a) / (self.b - self.a)))
            chance *= self.lo + (self.hi - self.lo) * t
        if self.near:
            d = env.distance(p, self.targets, self.radius)
            if d > self.radius:
                return False
            if self.near.get("falloff", False):
                chance *= 1 - max(0, (d - 1)) / self.radius
        roll = _hash(self.seed, p) / 2**32
        if self.noise:
            roll = roll * self.detail + (1 - self.detail) * field(p, self.scale, self.seed)
        return roll < chance


def _targets(builder, node, pose, owner):
    scene = builder.scene
    a, b = corners(pose.point(pos(node["from"])), pose.point(pos(node["to"])))
    builder.check_pos(a)
    builder.check_pos(b)
    group = node.get("group", owner)
    require(not group or group in scene.groups, "Unknown material group", "unknown_group", group=group)
    protected = list(_protected(node.get("protect", []), scene))
    reserved = {m["at"] for m in scene.markers.values()}
    for p, c in sorted(scene.grid.items()):
        if not _inside(p, a, b) or c.state.air or c.nbt is not None or p in reserved:
            continue
        if group and not (c.group == group or c.group.startswith(group + "/")):
            continue
        if any(_inside(p, lo, hi) for lo, hi in protected):
            continue
        yield p, c


def dress(builder, node, pose, owner):
    env = Environment(builder.scene)
    seed = integer(node.get("seed", builder.seed))
    rules = []
    for i, spec in enumerate(items(node["rules"])):
        keys(spec, MASK + " block", "block")
        rules.append((Mask(spec, pose, seed + i * 157), builder.recipe(spec["block"], pose)))
    require(1 <= len(rules) <= 128, "Use 1–128 ordered material rules", "material")
    changes = []
    for p, c in _targets(builder, node, pose, owner):
        sides = {key for key, d in FACES.items() if env.open(add(p, d))}
        for mask, recipe in rules:
            if mask.accepts(env, p, c, sides):
                changes.append((p, c, recipe))
                break
    for p, original, recipe in changes:
        builder.put(p, recipe, original.group, "replace")
        result = builder.scene.grid[p]
        props = builder.scene.catalog.blocks.get(result.state.id, {}).get("properties", {})
        keep = {k: v for k, v in original.state.properties if v in props.get(k, ())}
        if keep:
            state = State.make(result.state.id, {**keep, **dict(result.state.properties)})
            builder.check(state)
            builder.scene.grid[p] = type(result)(state, result.group, None, result.node, result.generated)


def scatter(builder, node, pose, owner):
    from .compiler import _hash

    env = Environment(builder.scene)
    mask = Mask({"faces": ["up"], **node}, pose, builder.seed)
    direction = node.get("direction", "normal")
    require(direction == "normal" or direction in FACES, "Unknown scatter direction", "material")
    spacing = integer(node.get("spacing", 1), 1, 32)
    length = node.get("length", 1)
    if type(length) is int:
        length = (length, length)
    require(len(items(length)) == 2, "Supply length or [min,max] length")
    lo = integer(length[0], 1, 128)
    hi = integer(length[1], lo, 128)
    recipe = builder.recipe(node["block"], pose)
    align = node.get("align", False)
    require(type(align) is bool, "align must be boolean")
    candidates = []
    reserved = {m["at"] for m in builder.scene.markers.values()}
    protected = list(_protected(node.get("protect", []), builder.scene))
    for p, c in _targets(builder, node, pose, owner):
        sides = {key for key, d in FACES.items() if env.open(add(p, d))}
        if mask.accepts(env, p, c, sides):
            for side in mask.faces:
                if side in sides:
                    root = add(p, FACES[side])
                    candidates.append((_hash(mask.seed ^ 719, root), root, side))
    occupied = set()
    buckets = defaultdict(list)
    for roll, p, side in sorted(candidates):
        key = tuple(n // spacing for n in p)
        if spacing > 1 and any(
            math.dist(p, q) < spacing
            for v in product((-1, 0, 1), repeat=3)
            for q in buckets.get(add(key, v), ())
        ):
            continue
        step = FACES[side if direction == "normal" else pose.facing(direction)]
        for i in range(lo + roll % (hi - lo + 1)):
            q = add(p, scale(step, i))
            if (
                not within(q, builder.scene.size)
                or q in occupied
                or not env.open(q)
                or q in reserved
                or any(_inside(q, a, b) for a, b in protected)
            ):
                break
            if not i:
                buckets[key].append(q)
            occupied.add(q)
            builder.put(q, recipe, owner, "replace")
            if align:
                cell = builder.scene.grid[q]
                props = builder.scene.catalog.blocks.get(cell.state.id, {}).get("properties", {})
                facing = dict(cell.state.properties)
                back = next(k for k, v in FACES.items() if v == scale(FACES[side], -1))
                if "true" in props.get(back, []):
                    facing[back] = "true"
                elif side in props.get("facing", []):
                    facing["facing"] = side
                else:
                    require(
                        False,
                        "Cannot infer attachment direction from this registry",
                        "material",
                        pos=q,
                        side=side,
                    )
                result = State.make(cell.state.id, facing)
                builder.check(result)
                builder.scene.grid[q] = type(cell)(result, owner, None, cell.node)
