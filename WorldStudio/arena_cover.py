"""Optional BlockStudio adapter. Reuse the baked rotation and project the template only once."""

import math

from studio_common.arena import cover_points
from studio_common.project import StudioError

from .arena import inside, require


def add_cover(scene, source):
    try:
        from blockstudio.arena import Arena
    except ImportError as exc:
        raise StudioError(
            "Install BlockStudio with blockstudio.arena/1 support for --cover", "cover"
        ) from exc

    case = scene["case"]
    require(
        case in ("flat", "wall", "slit", "dynamic"), "/case", "flat, wall, slit or dynamic with --cover", case
    )
    require(
        isinstance(source, dict) and source.get("format") == "blockstudio.arena/1",
        "/cover/format",
        "blockstudio.arena/1 case.json",
        None,
    )
    arena = Arena(source)
    for key, v in (
        ("seed", int(scene["seed"])),
        ("dimension", scene["dimension"]),
        ("rotation", scene["transform"]["rotation"]),
    ):
        require(arena.spec[key] == v, "/cover/" + key, v, arena.spec[key], "arena.cover_mismatch")
    points = scene["anchors"]
    offset = [x - y for x, y in zip(points["boss"], arena.anchors["boss"]["feet"])]
    require(
        all(v == int(v) for v in offset),
        "/anchors/boss",
        "block-centred XZ and integer feet Y",
        points["boss"],
    )
    # A BlockStudio origin is the rotated template's minimum, not the boss or the pivot.
    origin = [x + int(d) for x, d in zip(arena.origin, offset)]
    placed = Arena({**arena.spec, "origin": origin})
    a = placed.anchors
    for key, want in cover_points(a, include_slot="wallSlot" in points).items():
        require(
            math.dist(points[key], want) < 1e-6, "/anchors/" + key, want, points[key], "arena.anchor_mismatch"
        )
    length = math.dist(points["beamOrigin"], scene["rays"]["beam"]["end"])
    require(abs(length - a["axis"]["range"]) < 1e-6, "/range", a["axis"]["range"], length)
    slot = a["slot"]
    state = "empty" if case in ("flat", "dynamic") else case
    for cell, _gap in placed.slot:
        pos = placed.world(cell)
        require(inside(pos, scene["bounds"]), "/cover/slot", "entire slot in arena", pos)
        block = str(placed.scenes[state].grid[cell].state)
        scene["fills"].append({"box": pos * 2, "state": block})
    if case != "flat":
        scene["group"] = "cover"
    info = {
        "revision": arena.revision,
        "placedRevision": placed.revision,
        "id": arena.spec["id"],
        "sourceOrigin": list(arena.origin),
        "placedOrigin": origin,
        "templateRotation": 0,
        "base": state,
        "anchors": a,
        "expected": placed.predictions[state]["ray"],
        "placedCase": placed.spec,
    }
    if case == "dynamic":
        ops = [{"tick": arena.spec["wall_tick"], "patch": "insert", "state": "wall"}]
        if "remove_tick" in arena.spec:
            ops.append({"tick": arena.spec["remove_tick"], "patch": "clear", "state": "empty"})
        info["schedule"] = {
            "clock": "cast_tick",
            "evidence": "planned",
            "origin": slot["min"],
            "operations": ops,
        }
    scene["cover"] = info
