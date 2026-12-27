"""Expand the small declarative scene language into a sparse, inspectable grid."""

from __future__ import annotations

import hashlib
import math
import re
from collections import Counter
from dataclasses import dataclass, field
from functools import lru_cache

from . import nbt
from .catalog import Catalog
from .common import (
    FORMAT,
    MAX_VOLUME,
    VERSION,
    StudioError,
    integer,
    items,
    keys,
    mapping,
    number,
    require,
    resource,
)
from .geometry import PRIMITIVES, points
from .materials import OPS, dress, scatter
from .modifiers import MODIFIERS, boolean, weather
from .modifiers import field as noise_field
from .parameters import expand, node_values, scope
from .sculpt import SCULPT, organic, terrain
from .selection import transform
from .state import DIRECTIONS, ZERO, Pos, Pose, State, add, corners, parse, pos, scale, within

NAME = re.compile(r"[\w.-]{1,100}")
TOP_FIELDS = "format id size title seed materials nodes checks routes worldgen entities appearance data_version prefabs cameras nbt_metadata origin space params marker_records"
NODE_FIELDS = {
    "group": (
        "name nodes",
        "at rotate mirror repeat radial mode enabled params replace overrides elements only",
    ),
    "instance": (
        "name prefab",
        "at rotate mirror repeat radial mode enabled params replace overrides elements only",
    ),
    "reference": ("name file", "at rotate mirror mode enabled params replace revision patches"),
    "transform": ("from to", "pivot offset rotate mirror mode copy name group match vacate markers"),
    **SCULPT,
    **MODIFIERS,
    **OPS,
    "marker": ("name kind at", "data facing to path"),
    "stamp": ("palette blocks", "mode"),
    "paint": ("from to match block", "chance"),
    "retouch": ("at value", "component generator enabled"),
    **{op: (required, options + " mode") for op, (required, options) in PRIMITIVES.items()},
}


def name(value):
    require(
        isinstance(value, str) and NAME.fullmatch(value) and value not in (".", ".."),
        f"Expected a name without whitespace or slashes, got {value!r}",
        "invalid_name",
    )
    return value


@dataclass(frozen=True, slots=True)
class Cell:
    state: State
    group: str
    nbt: dict | None = None
    node: str = ""
    generated: str = ""


@dataclass
class Compiled:
    source: dict
    size: Pos
    catalog: Catalog
    grid: dict[Pos, Cell] = field(default_factory=dict)
    markers: dict[str, dict] = field(default_factory=dict)
    groups: dict[str, dict] = field(default_factory=dict)
    operations: dict[str, dict] = field(default_factory=dict)
    definitions: dict[str, tuple] = field(default_factory=dict, repr=False)
    overlaps: dict[tuple[str, str], dict] = field(default_factory=dict)
    dependencies: dict[str, str] = field(default_factory=dict)
    entities: list[dict] = field(default_factory=list)
    incremental: dict = field(default_factory=dict)
    warnings: list[dict] = field(default_factory=list)
    checks: list[dict] = field(default_factory=list)
    unverified: set[str] = field(default_factory=set)
    overwrites: int = 0
    writes: int = 0

    @property
    def id(self):
        return self.source["id"]

    @property
    def title(self):
        return self.source.get("title", self.id)

    @property
    def origin(self):
        return tuple(self.source.get("origin", ZERO))

    def world(self, p):
        return add(p, self.origin)

    def local(self, p):
        return add(p, scale(self.origin, -1))

    @property
    def project_revision(self):
        from .history import History

        revision = History.digest(self.source)
        if not self.dependencies:
            return revision
        return History.digest([revision, sorted(self.dependencies.items())])

    def record_overlap(self, p, first, second):
        if first == second:
            return
        record = self.overlaps.setdefault(
            (first, second), {"from": first, "to": second, "count": 0, "examples": []}
        )
        record["count"] += 1
        if len(record["examples"]) < 8:
            record["examples"].append(p)

    def summary(self):
        counts = Counter(cell.state.id for cell in self.grid.values() if not cell.state.air)
        return {
            "id": self.id,
            "title": self.title,
            "size": self.size,
            "origin": self.origin,
            "data_version": self.source.get("data_version", VERSION),
            "blocks": sum(counts.values()),
            "air": len(self.grid) - sum(counts.values()),
            "untouched": math.prod(self.size) - len(self.grid),
            "states": len({c.state for c in self.grid.values()}),
            "block_types": len(counts),
            "block_entities": sum(c.nbt is not None for c in self.grid.values()),
            "entities": len(self.entities),
            **({"incremental": self.incremental} if self.incremental else {}),
            "namespaces": sorted({key.partition(":")[0] for key in counts}),
            "groups": len(self.groups),
            "markers": len(self.markers),
            "overwrites": self.overwrites,
            "checks": self.checks,
            "warnings": self.warnings,
        }

    def inspect(self, p: Pos):
        require(within(p, self.size), f"{p} is outside {self.size}", "out_of_bounds")
        cell = self.grid.get(p)
        return {
            "pos": p,
            "world": self.world(p),
            "state": str(cell.state) if cell else None,
            "group": cell.group if cell else None,
            "kind": ("air" if cell.state.air else "block") if cell else "untouched",
            "node": self.operations.get(cell.node) if cell else None,
            "generated_by": self.operations.get(cell.generated or cell.node) if cell else None,
            "nbt": cell.nbt if cell else None,
            "markers": [k for k, m in self.markers.items() if tuple(m["at"]) == p],
        }

    def group_stats(self):
        counts = Counter(cell.group for cell in self.grid.values() if not cell.state.air)
        return {k: {**g, "blocks": counts[k]} for k, g in self.groups.items()}

    def warn(self, code, message, **extra):
        entry = {"code": code, "message": message, **extra}
        if len(self.warnings) < 64 and entry not in self.warnings:
            self.warnings.append(entry)


def _hash(seed, p):
    """Position-addressed randomness. Editing one wall cannot reroll another."""
    x, y, z = p
    n = (seed ^ (x * 73856093) ^ (y * 19349663) ^ (z * 83492791)) & 0xFFFFFFFF
    n = ((n ^ (n >> 16)) * 0x7FEB352D) & 0xFFFFFFFF
    n = ((n ^ (n >> 15)) * 0x846CA68B) & 0xFFFFFFFF
    return n ^ (n >> 16)


class _Builder:
    def __init__(self, scene: Compiled, strict, cache=None):
        self.scene = scene
        self.strict = strict
        self.params = scope({}, scene.source.get("params", {}))
        self.materials = mapping(expand(scene.source.get("materials", {}), self.params), "materials")
        self.replacements = {}
        self.current = ""
        self.cache = cache
        self.stream = None
        self.seed = integer(scene.source.get("seed", 0))
        self.verified = set()
        self.ops = 0
        self.work = 0
        # Per-build caching only, so a long-lived MCP process does not retain scenes.
        self.palette = lru_cache(8192)(self._palette)

    def check(self, state):
        if state in self.verified:
            return
        self.verified.add(state)
        catalog = self.scene.catalog
        if not catalog.blocks or not catalog.check(state):
            if self.strict:
                raise StudioError(
                    "unverified_state",
                    f"Missing state definitions for {state.id}",
                    hint="Supply a registry bridge catalogue with properties.",
                )
            self.scene.unverified.add(state.id)

    def _palette(self, text, turns, flip):
        entries = []
        overrides = {}
        if text.startswith("$"):
            key, bracket, props = text[1:].partition("[")
            require(key in self.materials, f"Unknown material {key}", "unknown_material")
            if bracket:
                overrides = dict(parse("minecraft:air[" + props).properties)
            source = self.materials[key]
        else:
            source = text
        noise = None
        if isinstance(source, dict):
            keys(source, "choices scale detail seed", "choices scale")
            frequency = number(source["scale"])
            detail = number(source.get("detail", 0.14))
            require(0.25 <= frequency <= 2048 and 0 <= detail <= 1, "Invalid material scale or detail")
            noise = frequency, detail, integer(source.get("seed", self.seed))
            source = source["choices"]
        choices = [(source, 1)] if isinstance(source, str) else items(source, "material")
        require(0 < len(choices) <= 256, "A material requires 1–256 weighted states")
        total = 0
        for row in choices:
            require(len(items(row, "choice")) == 2 and isinstance(row[0], str), "Expected [state, weight]")
            weight = integer(row[1], 1, 1_000_000)
            state = parse(row[0])
            if overrides:
                state = State.make(state.id, {**dict(state.properties), **overrides})
            self.check(state)
            if turns or flip:
                defaults = self.scene.catalog.blocks.get(state.id, {}).get("default", {})
                if defaults:
                    state = State.make(state.id, {**defaults, **dict(state.properties)})
                state = Pose(ZERO, turns, flip).state(state)
                self.check(state)
            total += weight
            entries.append((state, total))
        salt = int.from_bytes(hashlib.blake2s(text.encode(), digest_size=4).digest(), "big")
        return entries, total, salt ^ self.seed, noise

    def recipe(self, text, pose):
        require(isinstance(text, str), f"Expected block state or material, got {text!r}", "invalid_state")
        if self.replacements:
            key, sep, rest = text.partition("[")
            if text in self.replacements:
                text = self.replacements[text]
            elif key in self.replacements:
                text = self.replacements[key] + sep + rest
        recipe = self.palette(text, pose.turns, pose.flip)
        if self.stream is not None:
            self.stream[1].update(s.id for s, _ in recipe[0] if s.id in self.scene.unverified)
        return recipe

    def check_pos(self, p):
        self.work += 1
        require(self.work <= MAX_VOLUME * 6, "Scene write budget exceeded", "limit")
        if not within(p, self.scene.size):
            raise StudioError("out_of_bounds", f"{p} is outside the scene", pos=p, size=self.scene.size)

    def put(self, p, recipe, owner, mode, entity=None):
        self.check_pos(p)
        scene = self.scene
        if p in scene.grid:
            if mode == "keep" or (mode == "if_air" and not scene.grid[p].state.air):
                return
            if mode == "error":
                raise StudioError("overlap", f"Occupied cell {p}", pos=p, previous=scene.grid[p].group)
            scene.overwrites += 1
        entries, total, salt, noise = recipe
        if len(entries) == 1:
            state = entries[0][0]
        else:
            if noise is None:
                roll = _hash(salt, p) % total
            else:
                scale, detail, seed = noise
                mixed = (1 - detail) * noise_field(p, scale, seed) + detail * _hash(salt ^ seed, p) / 2**32
                roll = min(0.999999999, mixed) * total
            state = next(state for state, end in entries if roll < end)
        if entity is not None:
            mapping(entity, "block entity NBT")
            require(not state.air, "Air cannot have a block entity", "invalid_entity")
            require(
                scene.catalog.blocks.get(state.id, {}).get("entity", True),
                f"{state.id} has no block entity",
                "invalid_entity",
            )
            nbt.encode(entity, compress=False)
        old = scene.grid.get(p)
        generated = ""
        if old:
            if not state.air and not old.state.air:
                scene.record_overlap(p, old.group, owner)
            if scene.operations.get(self.current, {}).get("op") in ("paint", "weather", "dress", "retouch"):
                generated = old.generated or old.node
        scene.grid[p] = Cell(state, owner, entity, self.current, generated)
        if self.stream is not None:
            self.stream[0].append((p, scene.grid[p]))
        scene.writes += 1

    def replay(self, stream):
        scene = self.scene
        scene.unverified.update(stream[1])
        for p, cell in stream[0]:
            self.check_pos(p)
            old = scene.grid.get(p)
            if old:
                scene.overwrites += 1
                if not cell.state.air and not old.state.air:
                    scene.record_overlap(p, old.group, cell.group)
            scene.grid[p] = cell
            scene.writes += 1

    def run(self, nodes, pose, owner="", inherited="replace", path="nodes", depth=0, residual=0):
        require(depth < 32, "Group depth exceeds 32", "limit")
        for i, node in enumerate(items(nodes, path)):
            location = f"{path}[{i}]"
            before = self.current
            recording = self.stream
            token = None
            try:
                self.ops += 1
                require(self.ops <= 250_000, "Expanded node budget exceeded", "limit")
                original = mapping(node)
                node = node_values(original, self.params)
                if residual:
                    from .loft import rotate_control

                    node = rotate_control(node, residual)
                op = node.get("op")
                require(
                    isinstance(op, str) and op in NODE_FIELDS,
                    f"Unknown operation {op!r}",
                    "unknown_op",
                    allowed=sorted(NODE_FIELDS),
                )
                required, options = NODE_FIELDS[op]
                if op == "marker" and node.get("kind") == "vfx" and "at" not in node:
                    required = "name kind data"
                keys(node, f"op uid {required} {options}", required)
                segment = name(node.get("uid", node.get("name", str(i))))
                base = self.scene.groups.get(owner, {}).get("uid", owner)
                self.current = (base + "/" if base else "") + "@" + segment
                require(
                    self.current not in self.scene.operations,
                    f"Duplicate node ID {self.current}",
                    "duplicate_node",
                )
                self.scene.operations[self.current] = {
                    "uid": self.current,
                    "op": op,
                    "source": location,
                    "group": owner,
                }
                self.scene.definitions[self.current] = (original, node, self.params, pose)
                mode = node.get("mode", inherited)
                require(
                    mode in ("replace", "keep", "if_air", "error"),
                    "mode must be replace, keep, if_air or error",
                )
                if (
                    self.cache is not None
                    and mode == "replace"
                    and (op in SCULPT or op == "stamp" or (op in PRIMITIVES and op != "omit"))
                ):
                    token = self.cache.key(self, node, owner, pose)
                    hit = self.cache.get(token)
                    if hit is not None:
                        self.replay(hit)
                        continue
                    self.stream = ([], set())
                if op == "boolean":
                    boolean(self, node, pose, owner, mode, depth, location)
                elif op == "weather":
                    weather(self, node, pose, owner)
                elif op in ("dress", "scatter"):
                    (dress if op == "dress" else scatter)(self, node, pose, owner)
                elif op == "reference":
                    from .project import reference

                    reference(self, node, pose, owner, mode)
                elif op == "instance":
                    prefab = name(node["prefab"])
                    defs = self.scene.source.get("prefabs", {})
                    require(prefab in defs, f"Unknown prefab {prefab}", "unknown_prefab")
                    self.group({**node, "nodes": defs[prefab]}, pose, owner, mode, location, depth)
                elif op == "group":
                    self.group(node, pose, owner, mode, location, depth)
                elif op == "transform":
                    transform(self, node, pose, owner)
                elif op == "terrain":
                    recipes = {k: self.recipe(node[k], pose) for k in ("block", "top", "soil") if k in node}
                    for q, layer in terrain(node, self.seed):
                        self.put(pose.point(q), recipes[layer], owner, mode)
                elif op in ("curve", "surface", "loft", "sweep"):
                    recipe = self.recipe(node["block"], pose)
                    for q in organic(node):
                        self.put(pose.point(q), recipe, owner, mode)
                elif op == "marker":
                    self.marker(node, pose, owner)
                elif op == "stamp":
                    recipes = [self.recipe(ref, pose) for ref in items(node["palette"])]
                    for j, row in enumerate(items(node["blocks"])):
                        try:
                            require(len(items(row, "block")) in (4, 5), "Expected [x,y,z,index,nbt?]")
                            p = pose.point(pos(row[:3]))
                            r = recipes[integer(row[3], 0, len(recipes) - 1)]
                            self.put(p, r, owner, mode, row[4] if len(row) == 5 else None)
                        except StudioError as exc:
                            exc.at = f"{location}.blocks[{j}]"
                            raise
                elif op == "omit":
                    require("mode" not in node, "omit has no mode")
                    for p in self.occupied(node, pose):
                        del self.scene.grid[p]
                elif op == "retouch":
                    from .retouch import apply

                    apply(self, node, depth)
                elif op == "paint":
                    self.paint(node, pose, owner)
                else:
                    recipe = self.recipe(node["block"], pose)
                    for q in points(node):
                        self.put(pose.point(q), recipe, owner, mode, node.get("nbt"))
                if token is not None:
                    self.cache.put(token, *self.stream)
            except StudioError as exc:
                exc.at = exc.at or location
                if self.current and self.current != before:
                    exc.details.setdefault("node", self.current)
                if owner:
                    exc.details.setdefault("group", owner)
                if "pos" in exc.details:
                    exc.details.setdefault("world", self.scene.world(exc.details["pos"]))
                raise
            finally:
                self.current = before
                self.stream = recording

    def group(self, node, pose, owner, mode, location, depth):
        key = name(node["name"])
        require(type(node.get("enabled", True)) is bool, "enabled must be true or false")
        if not node.get("enabled", True):
            return
        origin = pos(node.get("at", ZERO))
        repeat = node.get("repeat", {"count": 1, "step": ZERO})
        keys(repeat, "count step", "count step")
        count = integer(repeat["count"], 1, 4096)
        step = pos(repeat["step"])
        radial = node.get("radial")
        if radial is not None:
            require("repeat" not in node, "Choose repeat or radial")
            keys(radial, "count start sweep radius", "count")
            count = integer(radial["count"], 1, 4096)
        elements = mapping(node.get("elements", {}))
        require(all(k.isdigit() and 0 <= int(k) < count for k in elements), "Invalid element index")
        selected = (integer(node["only"], 0, count - 1),) if "only" in node else range(count)
        indexed = count > 1 and "only" not in node
        for i in selected:
            entry = elements.get(str(i), {})
            keys(entry, "enabled offset rotate mirror params replace overrides")
            if not entry.get("enabled", True):
                continue
            at = add(origin, scale(step, i))
            theta = 0
            if radial:
                theta = number(radial.get("start", 0)) + i * number(radial.get("sweep", 360)) / count
                radius = number(radial.get("radius", 0))
                at = add(
                    at,
                    (
                        round(math.cos(math.radians(theta)) * radius),
                        0,
                        round(math.sin(math.radians(theta)) * radius),
                    ),
                )
            turns = round(theta / 90) * 90
            mirror = entry.get("mirror", node.get("mirror", "none"))
            at = add(at, pos(entry.get("offset", ZERO)))
            child = pose.child(at, node.get("rotate", 0) + entry.get("rotate", 0) + turns, mirror)
            residual = (theta - turns) * (-1 if mirror != "none" else 1)
            label = f"{key}[{i}]" if indexed else key
            gid = f"{owner}/{label}" if owner else label
            require(gid not in self.scene.groups, f"Duplicate group {gid}", "duplicate_group")
            require(len(self.scene.groups) < 50_000, "Too many groups", "limit")
            uid = self.current.removeprefix("@").replace("/@", "/") + (f"[{i}]" if indexed else "")
            self.scene.groups[gid] = {
                "at": child.offset,
                "rotate": 90 * child.turns,
                "mirror_x": child.flip,
                "source": location,
                "uid": uid,
                "world": self.scene.world(child.offset),
                "group": owner,
                "operation": self.current,
            }
            oldparams, oldreplacements = self.params, self.replacements
            inherited = (
                {**oldparams, "index": i, "count": count, "angle": theta}
                if count > 1 or radial
                else oldparams
            )
            self.params = scope(scope(inherited, node.get("params", {})), entry.get("params", {}))
            self.replacements = {
                **oldreplacements,
                **mapping(node.get("replace", {})),
                **mapping(entry.get("replace", {})),
            }
            if indexed:
                self.scene.groups[gid]["element"] = i
            if radial:
                self.scene.groups[gid]["angle"] = theta
            if self.params:
                self.scene.groups[gid]["params"] = self.params
            nested = "prefabs." + node["prefab"] if "prefab" in node else location + ".nodes"
            try:
                children = node["nodes"]
                if "overrides" in node or "overrides" in entry:
                    overrides = {**mapping(node.get("overrides", {})), **mapping(entry.get("overrides", {}))}
                    segments = [str(c.get("uid", c.get("name", j))) for j, c in enumerate(items(children))]
                    require(
                        not overrides.keys() - set(segments),
                        "Unknown overridden child",
                        "unknown_node",
                        allowed=segments,
                    )
                    children = [
                        {**c, **mapping(overrides.get(segment, {}))} for c, segment in zip(children, segments)
                    ]
                self.run(children, child, gid, mode, nested, depth + 1, residual)
            finally:
                self.params, self.replacements = oldparams, oldreplacements

    def marker(self, node, pose, owner):
        label = name(node["name"])
        key = f"{owner}/{label}" if owner else label
        require(key not in self.scene.markers, f"Duplicate marker {key}", "duplicate_marker")
        data = mapping(node.get("data", {}))
        marker = {}
        if "at" in node:
            marker["at"] = pose.point(pos(node["at"]))
            self.check_pos(marker["at"])
        else:
            require("pathUid" in data, "A VFX marker without a cell needs data.pathUid", "marker")
        marker.update(kind=name(node["kind"]), data=data, uid=self.current, group=owner)
        if "to" in node:
            marker["to"] = pose.point(pos(node["to"]))
            self.check_pos(marker["to"])
        if "path" in node:
            marker["path"] = [pose.point(pos(q)) for q in items(node["path"])]
            require(marker["path"], "Marker path cannot be empty")
            for point in marker["path"]:
                self.check_pos(point)
        if "facing" in node:
            require(node["facing"] in (*DIRECTIONS, "up", "down"), "Invalid marker facing")
            marker["facing"] = pose.facing(node["facing"])
        self.scene.markers[key] = marker

    def occupied(self, node, pose):
        """Snapshot a sparse selection. Orthogonal poses keep its bounds axis-aligned."""
        lo, hi = corners(pose.point(pos(node["from"])), pose.point(pos(node["to"])))
        self.check_pos(lo)
        self.check_pos(hi)
        volume = math.prod(b - a + 1 for a, b in zip(lo, hi))
        if volume > len(self.scene.grid) or volume > MAX_VOLUME:
            selected = [p for p in self.scene.grid if all(a <= v <= b for a, v, b in zip(lo, p, hi))]
            for p in selected:
                self.check_pos(p)
                yield p
        else:
            for p in points({"op": "omit", "from": lo, "to": hi}):
                self.check_pos(p)
                if p in self.scene.grid:
                    yield p

    def paint(self, node, pose, owner):
        match = resource(node["match"])
        chance = integer(node.get("chance", 100), 0, 100)
        recipe = self.recipe(node["block"], pose)
        for p in self.occupied(node, pose):
            cell = self.scene.grid[p]
            if (
                cell
                and cell.state.id == match
                and _hash(self.seed, p) % 100 < chance
                and (not owner or cell.group == owner or cell.group.startswith(owner + "/"))
            ):
                require(cell.nbt is None, f"Refusing to paint over block entity at {p}", "invalid_entity")
                self.put(p, recipe, cell.group, "replace")


def compile_scene(
    source: dict, *, catalog: Catalog | None = None, strict=False, cache=None, base_dir=None
) -> Compiled:
    if base_dir is not None:
        from .project import Document

        source = Document(source, base_dir)
    baseline = cache.stats() if cache is not None else None
    keys(source, TOP_FIELDS, "format id size nodes")
    require(source["format"] == FORMAT, f"Expected {FORMAT}", "version")
    resource(source["id"])
    require(isinstance(source.get("title", ""), str), "Scene title must be text")
    version = integer(source.get("data_version", VERSION), 1, VERSION)
    if "nbt_metadata" in source:
        extra = mapping(source["nbt_metadata"])
        require(
            not set(extra).intersection({"palettes", "palette", "blocks", "entities", "size", "DataVersion"}),
            "Unexpected structure field in metadata",
            "nbt",
        )
        nbt.encode(extra, compress=False)
    size = pos(source["size"], lo=1, hi=1024)
    pos(source.get("origin", ZERO))
    require(source.get("space", "local") in ("world", "local"), "space must be local or world")
    scene = Compiled(source, size, catalog or Catalog())
    if version < VERSION:
        scene.warn(
            "legacy_version",
            "Original DataVersion preserved. Use migrate to run Minecraft's DataFixer before adding modern states.",
            data_version=version,
        )
    require(scene.catalog.version_ok(), "Catalogue is for a different game version", "version")
    if strict:
        require(scene.catalog.blocks, "Strict verification needs --catalog", "catalog")
    scene.entities = list(items(source.get("entities", []), "entities"))
    builder = _Builder(scene, strict, cache)
    if "marker_records" in source:
        from .markers import restore_records

        restore_records(builder, source["marker_records"])
    for key, nodes in mapping(source.get("prefabs", {}), "prefabs").items():
        items(nodes, name(key))
    for key in builder.materials:
        try:
            builder.recipe("$" + name(key), Pose())
        except StudioError as exc:
            exc.at = f"materials.{key}"
            raise
    pose = Pose(scale(scene.origin, -1)) if source.get("space") == "world" else Pose()
    builder.run(source["nodes"], pose=pose)
    if any("at" not in m for m in scene.markers.values()):
        from .web_markers import resolve_anchors

        resolve_anchors(scene)
    marker_ids = {m["uid"] for m in scene.markers.values()}
    require(len(marker_ids) == len(scene.markers), "Duplicate marker UID", "duplicate_marker")
    for marker in scene.markers.values():
        marker["world"] = scene.world(marker["at"])
        if "to" in marker:
            marker["world_to"] = scene.world(marker["to"])
        if "path" in marker:
            marker["world_path"] = [scene.world(q) for q in marker["path"]]
    if not scene.grid:
        require(
            scene.operations or scene.entities or scene.markers,
            "The scene contains no records",
            "empty_scene",
        )
        scene.warn("empty_scene", "No placed blocks. The template leaves terrain untouched.")
    if scene.unverified:
        scene.warn(
            "unverified_states",
            "No property definitions for some blocks. Use a runtime catalogue.",
            count=len(scene.unverified),
            examples=sorted(scene.unverified)[:8],
        )
    from .checks import check_scene

    check_scene(scene)
    if cache is not None:
        scene.incremental = cache.delta(baseline)
    return scene
