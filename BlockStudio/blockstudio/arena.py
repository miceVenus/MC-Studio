"""Deterministic cover fixtures, local marker frames and cast-relative ray queries."""

from __future__ import annotations

import math
from functools import cached_property
from pathlib import Path

try:
    from studio_common import arena as placement
except ModuleNotFoundError as exc:
    if exc.name != "studio_common":
        raise
    from ._standalone import arena as placement

from .common import integer, items, keys, load, mapping, number, require, resource
from .markers import digest
from .physics import Physics
from .scene import Scene
from .state import Pose, add, corners, pos, scale
from .web_io import check, context, fail, read_doc

FORMAT = "blockstudio.arena/1"
STATIC = ("empty", "wall", "slit")
VARIANTS = (*STATIC, "dynamic")
STONE, AIR = "minecraft:stone", "minecraft:air"
# Default, lower and upper inclusive limits, unit. Whole blocks for discrete dimensions.
PARAMS = {
    "distance": (20, 3, 128, "blocks"),
    "sidestep": (4, -16, 16, "blocks"),
    "wall_distance": (10, 1, 127, "blocks"),
    "width": (3, 3, 31, "blocks"),
    "height": (4, 1, 32, "blocks"),
    "gap": (1, 1, 29, "blocks"),
    "ray_forward": (3.14, 0, 32, "blocks"),
    "ray_height": (3.52, 0.01, 32, "blocks"),
    "aim_height": (1.02, 0.01, 32, "blocks"),
    "range": (65.0, 0.01, 512, "blocks"),
    "player_height": (1.8, 0.1, 16, "blocks"),
    "player_width": (0.6, 0.1, 8, "blocks"),
    "lock_tick": (13, 0, 36000, "cast ticks"),
    "wall_tick": (85, 1, 36000, "cast ticks"),
}


def arena_schema():
    """Describe the offline arena case, including limits and default units."""
    props = {
        "format": {"const": FORMAT},
        "id": {"type": "string", "description": "namespace:path"},
        "seed": {"type": "integer", "default": 0, "minimum": -(2**63), "maximum": 2**63 - 1},
        "dimension": {"type": "string", "default": "minecraft:overworld"},
        "origin": {
            "type": "array",
            "items": {"type": "integer"},
            "minItems": 3,
            "maxItems": 3,
            "default": [0, 0, 0],
            "description": "Minimum world block of the rotated template",
        },
        "rotation": {"enum": [0, 90, 180, 270], "default": 0, "description": "Clockwise degrees from +Z"},
        "floor": {"enum": ["stone", "preserve"], "default": "stone"},
        "remove_tick": {
            "type": "integer",
            "minimum": 2,
            "maximum": 36000,
            "description": "Optional exclusive wall end",
        },
        "ticks": {
            "type": "array",
            "minItems": 1,
            "maxItems": 256,
            "items": {"type": "integer", "minimum": 0, "maximum": 36000},
        },
    }
    props["ray_ticks"] = {
        **props["ticks"],
        "description": "Optional ticks requiring measured ray endpoints after lock",
    }
    for name, (default, lo, hi, unit) in PARAMS.items():
        props[name] = {
            "type": "integer" if type(default) is int else "number",
            "default": default,
            "minimum": lo,
            "maximum": hi,
            "description": unit,
        }
    return {"type": "object", "required": ["id"], "additionalProperties": False, "properties": props}


def _expect(ok, key, expected, actual):
    if not ok:
        fail(
            "arena case",
            key,
            expected,
            actual,
            "Check guide --topic arena and correct the case field.",
            "arena_case",
        )


def _ticks(values):
    values = items(values)
    _expect(1 <= len(values) <= 256, "ticks", "1 to 256 cast ticks", len(values))
    return [integer(t, 0, 36000) for t in values]


def normalize(source):
    spec = load(source) if isinstance(source, (str, Path)) else mapping(source)
    schema = arena_schema()["properties"]
    with context("arena case", hint="Use the arena schema in guide --topic arena."):
        keys(spec, " ".join(schema), "id")
    cfg = {"format": FORMAT}
    _expect(spec.get("format", FORMAT) == FORMAT, "format", FORMAT, spec.get("format"))
    for key, rule in schema.items():
        if key in ("ticks", "ray_ticks", "format", "remove_tick"):
            continue
        value = spec.get(key, rule.get("default"))
        with context("arena case", key, "Check the units and limits in guide --topic arena."):
            if key in ("dimension", "id"):
                resource(value)
            elif key == "origin":
                value = list(pos(value))
            elif "enum" in rule:
                _expect(
                    value in rule["enum"] and type(value) is type(rule["default"]), key, rule["enum"], value
                )
            elif key == "seed":
                integer(value, -(2**63), 2**63 - 1)
            else:
                lo, hi = rule["minimum"], rule["maximum"]
                valid = type(value) is int or (rule["type"] == "number" and type(value) is float)
                _expect(valid and lo <= value <= hi, key, rule, value)
                if rule["type"] == "number":
                    value = float(number(value))
        cfg[key] = value
    for key in ("width", "gap"):
        _expect(cfg[key] % 2 == 1, key, "odd number of blocks", cfg[key])
    _expect(cfg["gap"] < cfg["width"], "gap", "narrower than the wall", cfg["gap"])
    _expect(cfg["sidestep"] != 0, "sidestep", "nonzero lateral distance", cfg["sidestep"])
    _expect(
        cfg["ray_forward"] + 0.5 < cfg["wall_distance"] < cfg["distance"],
        "wall_distance",
        "wall front strictly between ray origin and player",
        cfg["wall_distance"],
    )
    t, lock = cfg["wall_tick"], cfg["lock_tick"]
    _expect(t > lock, "wall_tick", "after lock_tick", t)
    ticks = [0, lock, t - 1, t, t + 1]
    if "remove_tick" in spec:
        end = spec["remove_tick"]
        _expect(type(end) is int and t < end <= 36000, "remove_tick", "wall_tick < remove_tick <= 36000", end)
        cfg["remove_tick"] = end
        ticks.extend([end - 1, end])
    with context("arena case", "ticks", "Supply a bounded list of integer cast ticks."):
        cfg["ticks"] = sorted(set(_ticks(spec.get("ticks", [n for n in ticks if n <= 36000]))))
    if "ray_ticks" in spec:
        with context("arena case", "ray_ticks", "Select ticks at or after lock."):
            cfg["ray_ticks"] = sorted(set(_ticks(spec["ray_ticks"])))
            _expect(cfg["ray_ticks"][0] >= lock, "ray_ticks", "ticks at or after lock", cfg["ray_ticks"])
    return cfg


def _feet(cell):
    return add(cell, (0.5, 0, 0.5))


def _box(a, b):
    """Continuous min and max corners of an inclusive pair of cells."""
    return [*a, *add(b, (1, 1, 1))]


def _v(p):
    return [round(x, 9) for x in p]


def _axis(boss, player, cfg):
    # Local model of a locked direction. Do not re-aim when the player sidesteps.
    forward = tuple((p - b) / cfg["distance"] if i != 1 else 0 for i, (p, b) in enumerate(zip(player, boss)))
    start = add(add(boss, scale(forward, cfg["ray_forward"])), (0, cfg["ray_height"], 0))
    target = add(player, (0, cfg["aim_height"], 0))
    delta = add(target, scale(start, -1))
    direction = scale(delta, 1 / math.hypot(*delta))
    return start, target, direction


class Arena:
    """Bake yaw once in a local structure, then project continuous coordinates by translation only."""

    def __init__(self, source):
        self.spec = cfg = normalize(source)
        self.revision = digest(cfg)
        self.origin = tuple(cfg["origin"])
        half = max(abs(cfg["sidestep"]) + 1, cfg["width"] // 2 + 1)
        ground = 1
        boss = (half, ground, 2)
        player = add(boss, (0, 0, cfg["distance"]))
        side = add(player, (cfg["sidestep"], 0, 0))
        high = math.ceil(max(cfg["height"], cfg["ray_height"], cfg["aim_height"], cfg["player_height"])) + 2
        # Include a short apron past the target. A descending beam may hit the floor behind it.
        extent = (2 * half, high, player[2] + 10)
        yaw = Pose().child(rotate=cfg["rotation"])
        lo, hi = corners((0, 0, 0), yaw.vector(extent))
        pose = Pose(scale(lo, -1), yaw.turns)
        self.size = add(add(hi, pose.offset), (1, 1, 1))
        pos(add(self.origin, add(self.size, (-1, -1, -1))))
        self.facing = pose.facing("south")
        self.stands = {k: pose.point(p) for k, p in (("boss", boss), ("player", player), ("side", side))}
        self.slot = []
        for y in range(cfg["height"]):
            for x in range(-(cfg["width"] // 2), cfg["width"] // 2 + 1):
                p = pose.point(add(boss, (x, y, cfg["wall_distance"])))
                self.slot.append((p, abs(x) <= cfg["gap"] // 2))
        self.low, self.high = corners(self.slot[0][0], self.slot[-1][0])
        self.root, self.aim, self.direction = _axis(
            _feet(self.stands["boss"]), _feet(self.stands["player"]), cfg
        )
        self.scenes = {key: self._scene(key).compile() for key in STATIC}

    def world(self, p):
        return _v(add(self.origin, p))

    def _scene(self, key):
        cfg = self.spec
        # A Minecraft world seed is independent of the procedural material seed.
        s = Scene(cfg["id"] + "/" + key, self.size)
        if cfg["floor"] == "stone":
            s.box((0, 0, 0), (self.size[0] - 1, 0, self.size[2] - 1), STONE, uid="floor")
        for i, (p, gap) in enumerate(self.slot):
            solid = key == "wall" or (key == "slit" and not gap)
            s.block(p, STONE if solid else AIR, uid=f"cover_{i:03d}")
        for k, p in self.stands.items():
            s.marker(
                k,
                "spawn",
                p,
                uid=k,
                role=k,
                facing=self.facing if k == "boss" else Pose(turns=2).facing(self.facing),
            )
        s.marker("slot", "region", self.low, to=self.high, uid="slot", purpose="cover")
        center = add(_feet(self.stands["player"]), (0, cfg["player_height"] / 2, 0))

        def cell(v):
            return tuple(map(math.floor, v))

        def offset(v):
            return _v([x - math.floor(x) for x in v])

        s.marker("center", "point", cell(center), uid="center", pointOffset=offset(center))
        s.marker(
            "axis",
            "ray",
            cell(self.root),
            uid="axis",
            to=cell(self.aim),
            facing=self.facing,
            startOffset=offset(self.root),
            aimOffset=offset(self.aim),
            maxDistance=cfg["range"],
        )
        return s

    def patch(self, insert):
        """An isolated oriented wall or an explicit-air reset. No floor or actor edits."""
        name = "insert" if insert else "clear"
        size = add(add(self.high, scale(self.low, -1)), (1, 1, 1))
        s = Scene(self.spec["id"] + "/" + name, size)
        s.box((0, 0, 0), add(size, (-1, -1, -1)), STONE if insert else AIR, uid="patch")
        return s.compile()

    @cached_property
    def anchors(self):
        cfg = self.spec
        result = {}
        for k, p in self.stands.items():
            feet = _feet(p)
            center = add(feet, (0, cfg["player_height"] / 2, 0))
            m = self.scenes["empty"].markers[k]
            row = {"uid": m["uid"], "cell": self.world(p), "feet": self.world(feet), "facing": m["facing"]}
            if k != "boss":
                r = cfg["player_width"] / 2
                row.update(
                    center=self.world(center),
                    bounds=[
                        *self.world(add(feet, (-r, 0, -r))),
                        *self.world(add(feet, (r, cfg["player_height"], r))),
                    ],
                )
            result[k] = row
        result["axis"] = {
            "uid": "@axis",
            "origin": self.world(self.root),
            "aim": self.world(self.aim),
            "direction": _v(self.direction),
            "range": cfg["range"],
        }
        result["center"] = {"uid": "@center", "point": result["player"]["center"]}
        result["slot"] = {
            "uid": "@slot",
            "min": self.world(self.low),
            "maxInclusive": self.world(self.high),
            "bounds": _box(self.world(self.low), self.world(self.high)),
        }
        return result

    def _cast(self, scene, physics, end):
        hit = physics.ray(self.root, end, glass=False, ignore_target=False, hit_point=True)
        if not hit:
            return {
                "endpoint": self.world(end),
                "first": None,
                "distance": round(math.dist(self.root, end), 9),
            }
        local = hit["at"]
        cell = self.world(local)
        return {
            "endpoint": self.world(hit["point"]),
            "distance": round(math.dist(self.root, hit["point"]), 9),
            "first": {
                "cell": cell,
                "local": list(local),
                "state": hit["state"],
                "node": scene.grid[local].node,
                "bounds": _box(cell, cell),
            },
        }

    @cached_property
    def predictions(self):
        cfg = self.spec
        end = add(self.root, scale(self.direction, cfg["range"]))
        center = add(_feet(self.stands["player"]), (0, cfg["player_height"] / 2, 0))
        result = {}
        for k, scene in self.scenes.items():
            physics = Physics(scene, movement_only=True)
            ray = self._cast(scene, physics, end)
            sight = self._cast(scene, physics, center)
            first = ray["first"]
            ray["wall_hit"] = bool(first and first["node"].startswith("@cover_"))
            ray["reaches_player_plane"] = ray["distance"] + 1e-8 >= math.dist(self.root, self.aim)
            result[k] = {"ray": ray, "center_sight": sight, "center_clear": sight["first"] is None}
        return result

    def state(self, variant, tick):
        require(
            variant in VARIANTS,
            "Unknown cover variant",
            "arena_variant",
            actual=variant,
            expected=list(VARIANTS),
        )
        if variant != "dynamic":
            return variant
        return "wall" if self.spec["wall_tick"] <= tick < self.spec.get("remove_tick", 36001) else "empty"

    def frame(self, variant, tick):
        key = self.state(variant, tick)
        locked = tick >= self.spec["lock_tick"]
        return {
            "tick": tick,
            "structure": key,
            "locked": locked,
            **(
                self.predictions[key] if locked else {"ray": None, "center_sight": None, "center_clear": None}
            ),
        }

    def sample(self, variant, ticks):
        values = _ticks(ticks) if ticks is not None else self.spec["ticks"]
        frames = [self.frame(variant, t) for t in values]
        return {
            "format": "blockstudio.arena-sample/1",
            "id": self.spec["id"],
            "revision": self.revision,
            "dimension": self.spec["dimension"],
            "variant": variant,
            "space": "world",
            "units": "block",
            "origin": list(self.origin),
            "rotation": self.spec["rotation"],
            "anchors": self.anchors,
            "evidence": "prediction",
            "frames": frames,
        }


def _world_arena(a, doc, variant, ticks):
    """WorldStudio arena origins pivot around a block centre. Use the resolved template minimum."""
    file = "placement.json"
    with context(file, hint="Use a matching WorldStudio --cover plan for this orientation."):
        check(file, "revision", placement.placement_revision(doc), doc["revision"])
        if "cameras" in doc or "rays" in doc:
            check(file, "anchorRevision", placement.anchor_revision(doc), doc["anchorRevision"])
        check(file, "case", "flat" if variant == "empty" else variant, doc["case"])
        check(file, "dimension", a.spec["dimension"], doc["dimension"])
        check(file, "seed", str(a.spec["seed"]), doc["seed"])
        cover = doc["cover"]
        check(file, "cover.base", a.state(variant, 0), cover["base"])
        check(file, "cover.templateRotation", 0, cover["templateRotation"])
        check(file, "transform.rotation", a.spec["rotation"], doc["transform"]["rotation"])
        placed = Arena({**a.spec, "origin": cover["placedOrigin"]})
        check(file, "cover.placedRevision", placed.revision, cover["placedRevision"])
        check(file, "cover.placedCase", placed.revision, digest(cover["placedCase"]))
        check(file, "cover.anchors", digest(placed.anchors), digest(cover["anchors"]))
        anchors = placed.anchors
        points = placement.cover_points(anchors, include_slot="wallSlot" in doc["anchors"])
        for name, point in points.items():
            got = doc["anchors"][name]
            if math.dist(point, got) > 1e-6:
                fail(
                    file,
                    "anchors." + name,
                    point,
                    got,
                    "Check the block-centre pivot and baked rotation.",
                    "arena_anchor",
                )
        if variant == "dynamic":
            check(file, "cover.schedule.clock", "cast_tick", cover["schedule"]["clock"])
            check(file, "cover.schedule.origin", placed.world(placed.low), cover["schedule"]["origin"])
            events = [(a.spec["wall_tick"], "insert")]
            if "remove_tick" in a.spec:
                events.append((a.spec["remove_tick"], "clear"))
            check(
                file,
                "cover.schedule.operations",
                events,
                [(op["tick"], op["patch"]) for op in cover["schedule"]["operations"]],
            )
        result = placed.sample(variant, ticks)
        result["case"] = placed.spec
        result["placement"] = {
            "placementId": doc["id"],
            "placementRevision": doc["revision"],
            "status": "planned",
            "format": doc["format"],
            "anchorRevision": doc["anchorRevision"],
        }
        return result


def sample_arena(source, variant="dynamic", ticks=None, *, placement=None, instance_id=None):
    """Sample arbitrary cast ticks in request order. Positions are world-space predictions, never damage."""
    from .web_placement import read_placement

    a = Arena(source)
    if placement is None:
        require(instance_id is None, "instance_id requires placement", "arena_placement")
        return a.sample(variant, ticks)
    doc = read_doc(placement)
    if doc.get("format") == "world-arena-placement/1":
        require(instance_id is None, "world-arena-placement/1 contains one scene", "arena_placement")
        return _world_arena(a, doc, variant, ticks)
    plan = read_placement(
        placement, instance_id=instance_id, dimension=a.spec["dimension"], seed=str(a.spec["seed"])
    )
    base = a.scenes[a.state(variant, 0)]
    check("placement.json", "structureId", base.id, plan["structureId"])
    check("placement.json", "revision", base.project_revision, plan["revision"])
    placed = Arena({**a.spec, "origin": plan["origin"]})
    for key, m in base.markers.items():
        for k in ("at", "to"):
            if k in m:
                check(
                    "placement.json", f"markers.{key}.{k}", placed.world(m[k]), list(plan["markers"][key][k])
                )
    result = placed.sample(variant, ticks)
    result["placement"] = {
        k: plan[k] for k in ("placementId", "placementRevision", "instanceId", "status", "terrain")
    }
    result["case"] = placed.spec
    return result
