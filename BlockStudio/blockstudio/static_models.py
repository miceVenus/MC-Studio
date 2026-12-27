"""Local resource adapters for a few common non-JSON renderers.

These give the review renderer static shapes. They do not run a block entity,
render text, evaluate banner NBT or animate opening/closing.
"""

from __future__ import annotations

from .assets import DIRS, faces

YAW = {"south": 0, "west": 90, "north": 180, "east": 270}


def _box(box, slot, *, yaw=0, pitch=0, rect=None, pigment=None):
    result = []
    for i, face in enumerate(faces(box, model={"y": yaw, "x": pitch})):
        if rect:
            u, v, U, V = rect.get(DIRS[i], rect.get("side", (0, 0, 16, 16)))
            face[1] = [u, v, u, V, U, V, U, v]
        face[2] = slot
        face[3] = -1
        face[5] = pigment
        result.append(face)
    return result


def _unwrap(x, y, w, h, d, *, tw=64, th=64):
    # The UV net used by box-based entity skins, normalized to 16 model units.
    def scale(a, b, c, e):
        return (a * 16 / tw, b * 16 / th, c * 16 / tw, e * 16 / th)

    row = {}
    for face, width in (("west", d), ("north", w), ("east", d), ("south", w)):
        row[face] = scale(x + width, y + d, x, y + d + h)
        x += width
    x -= 2 * w + d
    row["up"] = scale(x, y, x + w, y + d)
    row["down"] = scale(x + w, y + d, x + 2 * w, y)
    return row


def adapter(pack, rid, props):
    ns, key = rid.split(":")
    facing = props.get("facing", "south")
    yaw = YAW.get(facing, 0) if "facing" in props else float(props.get("rotation", 0)) * 22.5
    if key.endswith("_sign"):
        hanging = key.endswith("_hanging_sign")
        wall = "_wall_" in key
        wood = key.removesuffix("_sign").removesuffix("_hanging").removesuffix("_wall")
        path = "entity/signs/" + ("hanging/" if hanging else "") + wood
        slot = pack.image(ns + ":" + path)
        if hanging:
            board = _box((1, 0, 7, 15, 10, 9), slot, yaw=yaw, rect=_unwrap(0, 12, 14, 10, 2, th=32))
            if wall:
                board += _box((0, 14, 6, 16, 16, 10), slot, yaw=yaw, rect=_unwrap(0, 0, 16, 2, 4, th=32))
            for x in (3, 13):
                board += _box(
                    (x - 0.8, 10, 7.6, x + 0.8, 16, 8.4), slot, yaw=yaw, rect={"side": (0.25, 3, 0.75, 6)}
                )
        else:
            z = 1 if wall else 8
            y = 4.5 if wall else 9
            board = _box(
                (0, y, z - 0.7, 16, y + 8, z + 0.7), slot, yaw=yaw, rect=_unwrap(0, 0, 24, 12, 2, th=32)
            )
            if not wall:
                board += _box((7.3, 0, 7.3, 8.7, 9, 8.7), slot, yaw=yaw, rect=_unwrap(0, 14, 2, 14, 2, th=32))
        return board
    if ns != "minecraft":
        return []
    if key.endswith("_bed"):
        slot = pack.image("minecraft:entity/bed/" + key.removesuffix("_bed"))
        head = props.get("part") == "head"
        v = 0 if head else 22
        # The top and long sides occupy a vertical strip in the unfolded bed texture.
        top = (1.5, (v + 6) / 4, 5.5, (v + 22) / 4)
        edge = (1.5, v / 4, 5.5, (v + 6) / 4)
        result = _box(
            (0, 3, 0, 16, 9, 16),
            slot,
            yaw=yaw + 180,
            rect={"up": top, "down": (7, top[1], 11, top[-1]), "side": edge},
        )
        z = 0 if head else 13
        for i, x in enumerate((0, 13)):
            result += _box(
                (x, 0, z, x + 3, 3, z + 3),
                slot,
                yaw=yaw + 180,
                rect=_unwrap(50, (6 if head else 0) + 12 * i, 3, 3, 3),
            )
        return result
    if key.endswith("_banner"):
        from .preview import DYES

        slot = pack.image("minecraft:entity/banner_base")
        wall = key.endswith("_wall_banner")
        color = DYES.get(key.removesuffix("_banner").removesuffix("_wall"), "#ffffff")
        z = 2 if wall else 8
        y = 14 if wall else 28
        panel = _box(
            (1.33, y - 26.67, z + 0.7, 14.67, y, z + 1.4),
            slot,
            yaw=yaw,
            rect=_unwrap(0, 0, 20, 40, 1),
            pigment=color,
        )
        panel += _box(
            (1.33, y - 1, z - 0.66, 14.67, y + 0.33, z + 0.66), slot, yaw=yaw, rect=_unwrap(0, 42, 20, 2, 2)
        )
        if not wall:
            panel += _box((7.33, 0, 7.33, 8.67, 28, 8.67), slot, yaw=yaw, rect=_unwrap(44, 0, 2, 42, 2))
        return panel
    if key.endswith("shulker_box"):
        dye = key.removesuffix("shulker_box").rstrip("_")
        slot = pack.image("minecraft:entity/shulker/shulker" + ("_" + dye if dye else ""))
        pitch = 0 if facing == "up" else 180 if facing == "down" else -90
        return _box((0, 4, 0, 16, 16, 16), slot, yaw=yaw, pitch=pitch, rect=_unwrap(0, 0, 16, 12, 16)) + _box(
            (0, 0, 0, 16, 4, 16), slot, yaw=yaw, pitch=pitch, rect=_unwrap(0, 32, 16, 4, 16)
        )
    if key == "decorated_pot":
        slot = pack.image("minecraft:entity/decorated_pot/decorated_pot_side")
        clay = pack.image("minecraft:block/terracotta")
        return (
            _box((1, 0, 1, 15, 13, 15), slot, rect={"side": (1, 0, 15, 13)})
            + _box((5, 13, 5, 11, 15, 11), clay)
            + _box((4, 15, 4, 12, 16, 12), clay)
        )
    if key == "conduit":
        return _box(
            (5, 5, 5, 11, 11, 11),
            pack.image("minecraft:entity/conduit/base"),
            rect=_unwrap(0, 0, 6, 6, 6, tw=32, th=16),
        )
    if key in ("end_gateway", "end_portal"):
        return _box(
            (0, 0, 0, 16, 12 if key == "end_portal" else 16, 16), pack.image("minecraft:entity/end_portal")
        )
    return []
