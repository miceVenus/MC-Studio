"""Deterministic, data-only placement for controlled terrain and sight-line comparisons."""

import math
import re

from studio_common.arena import Transform, anchor_revision, angles, inside, placement_revision
from studio_common.exchange import signed_seed
from studio_common.project import StudioError, revision

from .arena_shapes import rotate_state, supported
from .atlas_checks import point
from .atlas_edit import STATE, points
from .fixed import xyz
from .record import chunks

NAME = re.compile(r"[a-zA-Z0-9_.-]{1,64}")
ID = re.compile(r"[a-z0-9_.-]+:[a-z0-9_./-]+")
ANCHORS = {"boss", "player", "sidestep", "focus", "beamOrigin", "aim"}


def require(ok, field, expected, actual, code="arena.invalid"):
    if not ok:
        error = StudioError(f"{field} expects {expected}", field)
        error.details = {
            "code": code,
            "field": field,
            "expected": expected,
            "actual": actual,
            "hint": "检查场地源文件及回读版本，修正该字段后重新生成。",
        }
        raise error


def fields(obj, path, keys):
    require(isinstance(obj, dict), path, "an object", type(obj).__name__)
    require(obj.keys() == keys, path, sorted(keys), sorted(obj))


def number(v, low, high):
    return type(v) in (int, float) and low <= v <= high


def validate(doc):
    fields(
        doc,
        "/",
        {
            "format",
            "id",
            "dimension",
            "seed",
            "origin",
            "rotation",
            "floor",
            "height",
            "dayTime",
            "weather",
            "anchors",
            "eyeHeight",
            "range",
            "cameras",
            "variants",
        },
    )
    require(doc["format"] == "world-arena/1", "/format", "world-arena/1", doc["format"])
    for field in ("id", "dimension"):
        v = doc[field]
        require(isinstance(v, str) and len(v) <= 160 and ID.fullmatch(v), "/" + field, "namespace:name", v)
    seed = doc["seed"]
    require(
        isinstance(seed, str)
        and re.fullmatch("-?[0-9]{1,19}", seed)
        and str(int(seed)) == seed
        and -(1 << 63) <= int(seed) < (1 << 63),
        "/seed",
        "signed 64-bit decimal string",
        seed,
    )
    rot = doc["rotation"]
    require(type(rot) is int and rot in (0, 90, 180, 270), "/rotation", "0, 90, 180 or 270", rot)
    require(xyz(doc["origin"]), "/origin", "world XYZ integers", doc["origin"])
    h = doc["height"]
    require(type(h) is int and 3 <= h <= 64, "/height", "3..64 clear layers", h)
    floor = doc["floor"]
    require(
        isinstance(floor, list) and len(floor) == 4 and all(type(v) is int and abs(v) <= 2048 for v in floor),
        "/floor",
        "local [x,z,X,Z] integer bounds",
        floor,
    )
    x, z, u, w = floor
    require(
        1 <= u - x < 256 and 1 <= w - z < 256 and (u - x + 1) * (w - z + 1) * (h + 1) <= 65536,
        "/floor",
        "up to 256x256 and 65,536 cells including the floor",
        floor,
    )
    area = [x, 0, z, u, h - 1, w]
    require(
        type(doc["dayTime"]) is int and 0 <= doc["dayTime"] < 24000, "/dayTime", "0..23999", doc["dayTime"]
    )
    require(
        doc["weather"] in ("clear", "rain", "thunder"), "/weather", "clear, rain or thunder", doc["weather"]
    )
    anchors = doc["anchors"]
    require(
        isinstance(anchors, dict)
        and ANCHORS <= anchors.keys()
        and len(anchors) <= 128
        and "eye" not in anchors,
        "/anchors",
        sorted(ANCHORS),
        list(anchors)[:128] if isinstance(anchors, dict) else None,
    )
    for key, p in anchors.items():
        require(
            NAME.fullmatch(key) and point(p) and inside(p, area),
            "/anchors/" + key,
            "local XYZ inside the arena",
            p,
        )
    require(number(doc["eyeHeight"], 0.1, 4), "/eyeHeight", "0.1..4 blocks", doc["eyeHeight"])
    require(number(doc["range"], 1, 256), "/range", "1..256 blocks", doc["range"])
    cams = doc["cameras"]
    fields(cams, "/cameras", {"distances", "height", "fov"})
    ds = cams["distances"]
    require(
        isinstance(ds, list)
        and 1 <= len(ds) <= 16
        and all(type(d) is int and 1 <= d <= 256 for d in ds)
        and len(set(ds)) == len(ds),
        "/cameras/distances",
        "unique integer block distances",
        ds,
    )
    require(
        number(cams["height"], 0.1, h), "/cameras/height", "positive height above boss feet", cams["height"]
    )
    require(
        type(cams["fov"]) is int and 30 <= cams["fov"] <= 110, "/cameras/fov", "30..110 degrees", cams["fov"]
    )
    cases = doc["variants"]
    require(
        isinstance(cases, dict) and "flat" not in cases and len(cases) <= 64,
        "/variants",
        "up to 64 named cases; flat is reserved",
        list(cases)[:64] if isinstance(cases, dict) else None,
    )
    for case, rows in cases.items():
        path = "/variants/" + case
        require(
            re.fullmatch("[a-z][a-z0-9_-]{0,63}", case)
            and not re.fullmatch("inputs|con|prn|aux|nul|com[1-9]|lpt[1-9]", case),
            path,
            "lowercase case ID without path separators",
            case,
        )
        require(isinstance(rows, list) and 1 <= len(rows) <= 256, path, "1..256 local fills", case)
        count = 0
        for i, row in enumerate(rows):
            at = f"{path}/{i}"
            fields(row, at, {"box", "state"})
            b = row["box"]
            require(
                isinstance(b, list)
                and xyz(b[:3])
                and xyz(b[3:])
                and inside(b[:3], area)
                and inside(b[3:], area)
                and all(a <= v for a, v in zip(b, b[3:])),
                at + "/box",
                "inclusive integer XYZ box inside the clear layers",
                b,
            )
            count += math.prod(v - a + 1 for a, v in zip(b, b[3:]))
            require(count <= 131072, at + "/box", "at most 131072 fill cells per case", count)
            state = row["state"]
            require(
                isinstance(state, str) and len(state) <= 256 and STATE.fullmatch(state) and supported(state),
                at + "/state",
                "supported vanilla collision state with explicit shape",
                state,
            )
    return area


def compile_arena(doc, case="flat", *, cover=None):
    area = validate(doc)
    cases = ["flat", "wall", "slit", "dynamic"] if cover is not None else ["flat", *doc["variants"]]
    require(case in cases, "/case", cases, case)
    transform = Transform(tuple(doc["origin"]), doc["rotation"] // 90)
    bounds = transform.box([area[0], -1, *area[2:]])
    require(all(abs(v) < 29999968 for v in bounds), "/origin", "arena inside world limits", bounds)
    floor = [area[0], -1, area[2], area[3], -1, area[5]]
    fills = [
        {"box": floor, "state": "minecraft:stone"},
        {"box": area, "state": "minecraft:air"},
        *(doc["variants"].get(case, []) if cover is None else []),
    ]
    anchors = {k: transform.point(v) for k, v in doc["anchors"].items()}
    for name in ("boss", "player", "sidestep"):
        y = anchors[name][1]
        require(
            y == math.floor(y) and y + 1 <= bounds[4],
            "/anchors/" + name,
            "integer feet Y with two clear layers inside the arena",
            y,
        )
    boss, player = anchors["boss"], anchors["player"]
    eye = anchors["eye"] = [player[0], round(player[1] + doc["eyeHeight"], 8), player[2]]
    require(inside(eye, bounds), "/eyeHeight", "eye inside arena", eye)
    dx, dz = player[0] - boss[0], player[2] - boss[2]
    radius = math.hypot(dx, dz)
    require(radius > 1e-6, "/anchors/player", "different horizontal position from boss", player)
    origin, aim = anchors["beamOrigin"], anchors["aim"]
    length = math.dist(origin, aim)
    require(1e-6 < length <= doc["range"], "/anchors/aim", "aim on a nonempty ray within range", aim)
    stop = [round(a + (b - a) * doc["range"] / length, 8) for a, b in zip(origin, aim)]
    require(
        inside([stop[0], bounds[1], stop[2]], bounds), "/floor", "full beam XZ footprint inside arena", stop
    )
    rays = {"beam": {"start": origin, "end": stop}, "player": {"start": eye, "end": anchors["focus"]}}
    cameras = []
    cs = doc["cameras"]
    for d in cs["distances"]:
        p = [
            round(boss[0] + dx * d / radius, 8),
            round(boss[1] + cs["height"], 8),
            round(boss[2] + dz * d / radius, 8),
        ]
        require(inside(p, bounds), "/cameras/distances", "camera in arena", p)
        name = f"camera.{d}"
        rays[name] = {"start": p, "end": anchors["focus"]}
        camera = {
            "mode": "free",
            "worldPos": p,
            **angles(p, anchors["focus"]),
            "fov": cs["fov"],
            "hud": False,
        }
        cameras.append(
            {
                "id": name,
                "distance": d,
                "eye": p,
                "target": anchors["focus"],
                "observer": {"pos": [p[0], boss[1], p[2]], "anchor": False},
                "camera": camera,
            }
        )
    for name, r in rays.items():
        require(math.dist(r["start"], r["end"]) > 1e-6, "/anchors/focus", "nonzero ray", name)
    scene = {
        "format": "world-arena-placement/1",
        "id": doc["id"],
        "case": case,
        "sourceRevision": revision(doc),
        "group": "control" if case == "flat" else "terrain",
        "dimension": doc["dimension"],
        "seed": signed_seed(doc["seed"]),
        "dayTime": doc["dayTime"],
        "weather": doc["weather"],
        "transform": {
            "origin": doc["origin"],
            "rotation": doc["rotation"],
            "pivot": [0.5, 0, 0.5],
            "units": "block",
            "space": "world",
        },
        "bounds": bounds,
        "groundY": doc["origin"][1] - 1,
        "height": doc["height"],
        "fills": [
            {"box": transform.box(r["box"]), "state": rotate_state(r["state"], transform.turns)}
            for r in fills
        ],
        "chunks": [list(k) for k in chunks(bounds[0], bounds[2], bounds[3], bounds[5])],
        "anchors": anchors,
        "cameras": cameras,
        "rays": rays,
        "playerView": {
            "teleport": {"pos": player, "anchor": False, **angles(eye, anchors["focus"])},
            "camera": {"mode": "first", "fov": cs["fov"], "hud": False},
        },
        "bossYaw": angles(boss, player)["yaw"],
    }
    scene["anchorRevision"] = anchor_revision(scene)
    if cover is not None:
        from .arena_cover import add_cover

        add_cover(scene, cover)
    scene["revision"] = placement_revision(scene)
    return scene


def blocks(scene):
    """Apply fills in order. Include explicit air to remove leftovers from previous variants."""
    return {p: row["state"] for row in scene["fills"] for p in points(row["box"])}
