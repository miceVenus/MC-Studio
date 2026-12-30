"""Compile editable cuboids into resource-pack elements and renderer inputs."""

from __future__ import annotations

from .templates import SIDES
from .validation import array, boolean, box, choice, color, identifier, mapping, number, require, vector

ANGLES = (-45, -22.5, 0, 22.5, 45)


def default_uv(bounds, side):
    """Map one sixteenth to one UV unit. Oversize faces fit within their own sprite."""
    x, y, z, u, v, w = bounds
    uv = {
        "up": [x, z, u, w],
        "down": [x, 16 - w, u, 16 - z],
        "north": [16 - u, 16 - v, 16 - x, 16 - y],
        "south": [x, 16 - v, u, 16 - y],
        "west": [z, 16 - v, w, 16 - y],
        "east": [16 - w, 16 - v, 16 - z, 16 - y],
    }[side]
    for i in (0, 1):
        if uv[i] < 0 or uv[i + 2] > 16:
            size = min(uv[i + 2] - uv[i], 16)
            uv[i] = max(0, min(16 - size, uv[i]))
            uv[i + 2] = uv[i] + size
    return uv


def rotation(value, at):
    if value is None:
        return None
    m = mapping(value, at, ("axis", "angle", "origin", "rescale"))
    angle = number(m.get("angle"), at + ".angle", -45, 45)
    require(angle in ANGLES, f"{at}.angle: baked blocks support {ANGLES} degrees")
    return (
        {
            "angle": angle,
            "axis": choice(m.get("axis"), at + ".axis", ("x", "y", "z")),
            "origin": vector(m.get("origin", [8, 8, 8]), at + ".origin", -16, 32),
            "rescale": boolean(m.get("rescale", False), at + ".rescale"),
        }
        if angle
        else None
    )


def uv_box(values, at):
    u, v, a, b = vector(values, at, 0, 16, 4)
    require(u != a and v != b, f"{at}: UV rectangle must have non-zero area")
    return [u, v, a, b]


def model(cubes, slots, at, tint=None):
    result, ids = [], set()
    for i, cube in enumerate(array(cubes, at, 1, 256)):
        loc = f"{at}[{i}]"
        mapping(
            cube, loc, ("id", "box", "rotation", "texture", "uv", "faces", "bone", "shade", "glow", "tint")
        )
        key = identifier(cube.get("id", f"cube_{i}"), loc + ".id")
        require(key not in ids, f"{loc}: duplicate cube id {key}")
        ids.add(key)
        bounds = box(cube.get("box"), loc + ".box")
        rot = rotation(cube.get("rotation"), loc + ".rotation")
        bone = identifier(cube["bone"], loc + ".bone") if "bone" in cube else None
        slot = choice(cube.get("texture", "all"), loc + ".texture", slots)
        custom = mapping(cube.get("faces", {}), loc + ".faces", SIDES)
        default = uv_box(cube["uv"], loc + ".uv") if "uv" in cube else None
        faces = {}
        for side in SIDES:
            tag = loc + ".faces." + side
            spec = custom.get(side, {})
            if spec is False:
                continue
            if isinstance(spec, str):
                spec = {"texture": spec}
            mapping(spec, tag, ("texture", "uv", "rotation", "cull"))
            face = {
                "texture": "#" + choice(spec.get("texture", slot), tag + ".texture", slots),
                "uv": uv_box(spec["uv"], tag + ".uv")
                if "uv" in spec
                else default or default_uv(bounds, side),
            }
            turn = number(spec.get("rotation", 0), tag + ".rotation", 0, 270, integer=True)
            require(turn % 90 == 0, f"{tag}.rotation must be a multiple of 90")
            if turn:
                face["rotation"] = turn
            if boolean(spec.get("cull", False), tag + ".cull"):
                k, edge = {
                    "north": (2, 0),
                    "east": (3, 16),
                    "south": (5, 16),
                    "west": (0, 0),
                    "up": (4, 16),
                    "down": (1, 0),
                }[side]
                require(
                    bounds[k] == edge and not rot and bone is None,
                    f"{tag}: cull requires a static boundary face",
                )
                face["cullface"] = side
            faces[side] = face
        require(faces, f"{loc}: all faces removed")
        shade = boolean(cube.get("shade", True), loc + ".shade")
        glow = number(cube.get("glow", 0), loc + ".glow", 0, 15, integer=True)
        ink = color(cube.get("tint", tint or "#ffffff"), loc + ".tint")
        result.append(
            {
                "id": key,
                "box": bounds,
                "faces": faces,
                "bone": bone,
                "shade": shade,
                "glow": glow,
                "tint": ink,
                "rotation": rot,
            }
        )
    return result


def element(cube):
    result = {"from": cube["box"][:3], "to": cube["box"][3:], "faces": cube["faces"]}
    if not cube["shade"]:
        result["shade"] = False
    if cube["rotation"]:
        result["rotation"] = cube["rotation"]
    extra = {}
    if cube["glow"]:
        extra = {"block_light": cube["glow"], "sky_light": cube["glow"], "ambient_occlusion": False}
    if cube["tint"] != "#ffffff":
        extra["color"] = "ff" + cube["tint"][1:]
    if extra:
        result["neoforge_data"] = extra
    return result


def coplanar(cubes, *, limit=8):
    """Coincident, parallel, outward faces can flicker. Touching edges and opposite normals are fine."""
    planes, matches = {}, []
    for cube in cubes:
        if cube["rotation"]:
            continue
        box = cube["box"]
        for side in cube["faces"]:
            axis = ("west", "down", "north", "east", "up", "south").index(side)
            plane = (side, box[axis], cube["bone"])
            u, v = (axis + 1) % 3, (axis + 2) % 3
            for name, other in planes.get(plane, ()):
                if all(min(box[k + 3], other[k + 3]) - max(box[k], other[k]) > 1e-6 for k in (u, v)):
                    matches.append((name, cube["id"], side))
                    if len(matches) == limit:
                        return matches
            planes.setdefault(plane, []).append((cube["id"], box))
    return matches
