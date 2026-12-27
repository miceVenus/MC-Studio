"""Python authoring API. Save a scene to review, diff or compile without running its author."""

from __future__ import annotations

from copy import deepcopy
from pathlib import Path

from .common import FORMAT, MAX_VOLUME, require, save
from .state import ZERO, Pos


class Group:
    def __init__(self, nodes: list | None = None):
        self.nodes = nodes if nodes is not None else []

    def append(self, op: str, **fields) -> Group:
        self.nodes.append({"op": op, **fields})
        return self

    def group(
        self,
        name: str,
        at: Pos = ZERO,
        *,
        rotate=0,
        mirror="none",
        count=1,
        step=ZERO,
        mode=None,
        enabled=True,
        **options,
    ) -> Group:
        """Return a local frame. A repeat's step is in the parent's coordinates."""
        spec = {"name": name, "nodes": []}
        if at != ZERO:
            spec["at"] = at
        if rotate:
            spec["rotate"] = rotate
        if mirror != "none":
            spec["mirror"] = mirror
        if count != 1:
            spec["repeat"] = {"count": count, "step": step}
        if mode:
            spec["mode"] = mode
        if not enabled:
            spec["enabled"] = False
        self.append("group", **spec, **options)
        return Group(spec["nodes"])

    def block(self, at: Pos, block: str, *, nbt=None, **options) -> Group:
        if nbt is not None:
            options["nbt"] = nbt
        return self.append("block", at=at, block=block, **options)

    def _shape(self, op, a, b, material, options):
        return self.append(op, **{"from": a, "to": b}, block=material, **options)

    def box(self, a: Pos, b: Pos, block: str, **options) -> Group:
        return self._shape("box", a, b, block, options)

    def line(self, a: Pos, b: Pos, block: str, **options) -> Group:
        return self._shape("line", a, b, block, options)

    def cylinder(self, a: Pos, b: Pos, block: str, **options) -> Group:
        return self._shape("cylinder", a, b, block, options)

    def ellipsoid(self, a: Pos, b: Pos, block: str, **options) -> Group:
        return self._shape("ellipsoid", a, b, block, options)

    def curve(self, points, block: str, *, radius=0, kind="catmull", **options) -> Group:
        """Catmull-Rom, Bezier or polyline. Radius can vary at each control point."""
        return self.append("curve", points=points, block=block, radius=radius, kind=kind, **options)

    def bezier(self, points, block: str, *, radius=0, **options) -> Group:
        """Solid voxel tube along a Bezier curve. Supply a radius per control point to taper it."""
        return self.curve(points, block, radius=radius, kind="bezier", **options)

    def petal(self, left, spine, right, block, *, edge=1, ridge=(1, 3, 1), **options) -> Group:
        """Three Bezier rails from root to tip. Edge/ridge thickness can each be a number or a ramp."""
        return self.loft([left, spine, right], block, thickness=[edge, ridge, edge], **options)

    def surface(self, grid, block: str, *, radius=0, **options) -> Group:
        """A tensor-product Bezier patch, given a rectangular grid of [x,y,z] controls."""
        return self.append("surface", grid=grid, block=block, radius=radius, **options)

    def loft(self, rails, block, *, thickness=1, **options):
        return self.append("loft", rails=rails, block=block, thickness=thickness, **options)

    def sweep(self, points, profile, block, **options):
        return self.append("sweep", points=points, profile=profile, block=block, **options)

    def radial(self, name, count, at=ZERO, *, start=0, sweep=360, radius=0, **options):
        return self.group(
            name, at, radial={"count": count, "start": start, "sweep": sweep, "radius": radius}, **options
        )

    def parametric(self, fn, block, *, steps=(64, 64), radius=0, **options):
        from .sculpt import sample_patch

        rows = [[*p, 0] for p in sample_patch(fn, *steps, radius)]
        return self.stamp([block], rows, **options)

    def volume(self, a, b, fn, **options):
        """Bake fn(x,y,z) -> state or None. Useful for implicit surfaces and custom terrain."""
        import math

        from .state import corners, pos

        low, high = corners(pos(a), pos(b))
        require(
            math.prod(h - low_value + 1 for low_value, h in zip(low, high)) <= MAX_VOLUME,
            "Volume too large",
            "limit",
        )
        indices, rows = {}, []
        for y in range(low[1], high[1] + 1):
            for z in range(low[2], high[2] + 1):
                for x in range(low[0], high[0] + 1):
                    value = fn(x, y, z)
                    if value is not None:
                        rows.append([x, y, z, indices.setdefault(value, len(indices))])
        return self.stamp(list(indices), rows, **options)

    def terrain(self, a, b, block, **options):
        return self._shape("terrain", a, b, block, options)

    def instance(self, prefab, name, at=ZERO, *, count=1, step=ZERO, **options):
        if count != 1:
            options["repeat"] = {"count": count, "step": step}
        return self.append("instance", prefab=prefab, name=name, at=at, **options)

    def reference(self, filename, name, at=ZERO, **options):
        return self.append("reference", file=str(filename), name=name, at=at, **options)

    def select(self, a, b):
        return Selection(self, a, b)

    def boolean(self, operation, left, right, **options):
        """Combine independent Group objects, node lists or prefab references."""

        def operand(value):
            return value.nodes if isinstance(value, Group) else value

        return self.append(
            "boolean", operation=operation, left=operand(left), right=operand(right), **options
        )

    def carve(self, cutter, *, cut="air"):
        """Cut occupied cells only. Explicit air also removes terrain at placement time."""
        return self.boolean("difference", "current", cutter, cut=cut)

    def weather(self, a, b, rules, **options):
        """Weather existing exposed blocks with deterministic patches and optional erosion."""
        return self.append("weather", **{"from": a, "to": b}, rules=rules, **options)

    def dress(self, a, b, rules, **options):
        return self.append("dress", **{"from": a, "to": b}, rules=rules, **options)

    def scatter(self, a, b, block, **options):
        return self._shape("scatter", a, b, block, options)

    def clear(self, a: Pos, b: Pos) -> Group:
        """Write explicit air. This carves out existing terrain during placement."""
        return self.box(a, b, "minecraft:air")

    def omit(self, a: Pos, b: Pos) -> Group:
        """Omit cells from the NBT entirely, preserving existing terrain."""
        return self.append("omit", **{"from": a, "to": b})

    def marker(
        self,
        name: str,
        kind: str,
        at: Pos | None = None,
        *,
        facing=None,
        to=None,
        path=None,
        uid=None,
        **data,
    ) -> Group:
        """Attach passive metadata. An explicit node UID survives name and coordinate changes."""
        kwargs = {"facing": facing} if facing else {}
        if uid is not None:
            kwargs["uid"] = uid
        if to is not None:
            kwargs["to"] = to
        if path is not None:
            kwargs["path"] = path
        if at is None:
            require(
                kind == "vfx" and "pathUid" in data,
                "Only a path-bound VFX marker can omit its cell.",
                "marker",
            )
            return self.append("marker", name=name, kind=kind, data=data, **kwargs)
        return self.append("marker", name=name, kind=kind, at=at, data=data, **kwargs)

    def stamp(self, palette, blocks, **options):
        """Compact sparse data. Rows are [x,y,z,palette_index,optional_block_entity]."""
        return self.append("stamp", palette=palette, blocks=blocks, **options)


class Selection:
    def __init__(self, parent, a, b):
        self.parent, self.bounds = parent, {"from": a, "to": b}

    def transform(self, *, offset=ZERO, rotate=0, mirror="none", **options):
        return self.parent.append(
            "transform", **self.bounds, offset=offset, rotate=rotate, mirror=mirror, **options
        )

    def copy(self, name, offset=ZERO, **options):
        return self.transform(name=name, copy=True, offset=offset, **options)

    def paint(self, match, block, *, chance=100):
        return self.parent.append("paint", **self.bounds, match=match, block=block, chance=chance)


class Scene(Group):
    def __init__(self, id: str, size: Pos, *, title="", seed=0, origin=ZERO, space="local", params=None):
        self.data = {
            "format": FORMAT,
            "id": id,
            "size": size,
            "title": title or id,
            "seed": seed,
            "materials": {},
            "nodes": [],
            "checks": [],
        }
        if origin != ZERO or space != "local":
            self.data.update(origin=origin, space=space)
        if params is not None:
            self.data["params"] = params
        super().__init__(self.data["nodes"])

    def material(self, name, choices, *, scale=None, detail=0.14, seed=None):
        """Define a block state or weighted list of [state, int] pairs. Return its $reference."""
        if scale is not None:
            choices = {"choices": choices, "scale": scale, "detail": detail}
            if seed is not None:
                choices["seed"] = seed
        self.data["materials"][name] = choices
        return "$" + name

    def prefab(self, name):
        table = self.data.setdefault("prefabs", {})
        require(name not in table, f"Prefab {name} already exists", "duplicate_prefab")
        table[name] = []
        return Group(table[name])

    def camera(self, name, eye, target, *, fov=68, ortho_height=None):
        obj = {"eye": eye, "target": target, "fov": fov}
        if ortho_height is not None:
            obj.update(projection="ortho", ortho_height=ortho_height)
        self.data.setdefault("cameras", {})[name] = obj
        return self

    def retouch(self, at, value, *, component="", **options):
        """Override one existing voxel in its component frame. Use a block or omit=true."""
        return self.append("retouch", at=at, value=value, component=component, **options)

    def check(self, kind: str, **fields):
        if "from_" in fields:
            fields["from"] = fields.pop("from_")
        self.data["checks"].append({"kind": kind, **fields})
        return self

    def route(self, id, start, goal, **options):
        """Persist a monitored route. Compile and build report any failures and detours without editing the source."""
        tests = self.data.setdefault("routes", {"routes": []})
        tests["routes"].append({"id": id, "from": start, "to": goal, **options})
        return self

    def worldgen(self, biomes, **options):
        self.data["worldgen"] = {"biomes": biomes, **options}
        return self

    def save(self, filename) -> Path:
        return save(filename, self.data)

    def compile(self, **kwargs):
        from .compiler import compile_scene

        # Later edits to this authoring object must not change the revision or
        # origin of a previously compiled grid used for route comparisons.
        return compile_scene(deepcopy(self.data), **kwargs)

    def build(self, output, **kwargs):
        from .build import build

        return build(self.data, output, **kwargs)
