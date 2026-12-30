"""Local collision boxes for the vanilla range kit. Unknown states never imply free space."""

import math
from functools import lru_cache

from .atlas_checks import ray
from .fixed import AIR

DIRECTIONS = ("north", "east", "south", "west")
SOLID = {
    "minecraft:" + name
    for name in (
        "stone",
        "smooth_stone",
        "stone_bricks",
        "bricks",
        "cobblestone",
        "dirt",
        "grass_block",
        "bedrock",
        "deepslate",
        "sandstone",
        "oak_planks",
        "glass",
        "white_concrete",
        "black_concrete",
        "iron_block",
        "gold_block",
        "barrier",
    )
}
KITS = ("stone", "smooth_stone", "stone_brick", "cobblestone", "oak", "brick", "sandstone")
SLABS = {"minecraft:" + name + "_slab" for name in KITS}
STAIRS = {"minecraft:" + name + "_stairs" for name in KITS if name != "smooth_stone"}
FENCES = {"minecraft:oak_fence", "minecraft:nether_brick_fence"}
PARTIAL = SLABS | STAIRS | FENCES
CUBE = (0, 0, 0, 1, 1, 1)


def rotate_state(state, turns):
    """Rotate direction-valued properties and connection names, keeping the rest unchanged."""
    if not turns or "[" not in state:
        return state

    def rotate(value):
        if value not in DIRECTIONS:
            return value
        return DIRECTIONS[(DIRECTIONS.index(value) + turns) % 4]

    name, _, props = state.partition("[")
    rotated = [f"{rotate(k)}={rotate(v)}" for k, v in (s.split("=") for s in props[:-1].split(","))]
    return name + "[" + ",".join(rotated) + "]"


@lru_cache(maxsize=4096)
def boxes(state):
    """Return block-local boxes or None if the shape is not known for this state."""
    if state is None:
        return None
    name, _, props = state.partition("[")
    if name in AIR or name in ("minecraft:water", "minecraft:lava", "minecraft:structure_void"):
        return ()
    if name in SOLID:
        return (CUBE,)
    if name not in PARTIAL:
        return None
    try:
        values = dict(s.split("=") for s in props[:-1].split(","))
    except ValueError:
        return None
    if name in FENCES:
        if any(values.get(side) not in ("true", "false") for side in DIRECTIONS):
            return None
        arms = (
            (0.375, 0, 0, 0.625, 1.5, 0.5),
            (0.5, 0, 0.375, 1, 1.5, 0.625),
            (0.375, 0, 0.5, 0.625, 1.5, 1),
            (0, 0, 0.375, 0.5, 1.5, 0.625),
        )
        return ((0.375, 0, 0.375, 0.625, 1.5, 0.625),) + tuple(
            arm for side, arm in zip(DIRECTIONS, arms) if values[side] == "true"
        )
    half = values.get("type" if name in SLABS else "half")
    if name in SLABS and half == "double":
        return (CUBE,)
    if half not in ("bottom", "top"):
        return None
    y0, y1 = (0, 0.5) if half == "bottom" else (0.5, 0)
    shape = [(0, y0, 0, 1, y0 + 0.5, 1)]
    if name in SLABS:
        return tuple(shape)
    kind = values.get("shape")
    if values.get("facing") not in DIRECTIONS or kind not in (
        "straight",
        "inner_left",
        "inner_right",
        "outer_left",
        "outer_right",
    ):
        return None
    # Two horizontal half-planes define the union/intersection of a corner stair.
    front = DIRECTIONS.index(values["facing"])
    side = (front + (1 if kind.endswith("right") else -1)) % 4
    for x in (0, 0.5):
        for z in (0, 0.5):
            high = (z == 0, x == 0.5, z == 0.5, x == 0)
            raised = high[front]
            if kind.startswith("outer"):
                raised = raised and high[side]
            elif kind.startswith("inner"):
                raised = raised or high[side]
            if raised:
                shape.append((x, y1, z, x + 0.5, y1 + 0.5, z + 0.5))
    return tuple(shape)


def supported(state):
    """Accept known shape states only. A full cube with a typo must not silently become valid."""
    name, _, raw = state.partition("[")
    if not raw:
        return name in SOLID or name == "minecraft:air"
    if name not in PARTIAL or boxes(state) is None:
        return False
    parts = raw[:-1].split(",")
    values = dict(s.split("=") for s in parts)
    keys = {"type"} if name in SLABS else set(DIRECTIONS) if name in FENCES else {"half", "shape", "facing"}
    return (
        len(values) == len(parts)
        and values.keys() <= keys | {"waterlogged"}
        and values.get("waterlogged", "false") in ("true", "false")
    )


def entry(start, delta, cell, box):
    """First positive-length intersection. A tangential face by itself does not obstruct."""
    near, far = 0.0, 1.0
    for a, v, p, low, high in zip(start, delta, cell, box, box[3:]):
        if v == 0:
            if not low <= a - p < high:
                return None
            continue
        u, w = (p + low - a) / v, (p + high - a) / v
        near, far = max(near, min(u, w)), min(far, max(u, w))
        if far <= near:
            return None
    return near


def trace(get, start, end):
    """Match BlockGetter.clip, which only tests states in traversed cells, even above fences."""
    delta = [b - a for a, b in zip(start, end)]
    length = math.dist(start, end)
    for p in ray(start, end):
        if entry(start, delta, p, CUBE) is None:
            continue
        state = get(p)
        shape = boxes(state)
        if shape is None:
            return {
                "status": "unknown",
                "at": list(p),
                "state": state,
                "reason": "unread" if state is None else "unsupported_shape",
            }
        candidates = (entry(start, delta, p, part) for part in shape)
        d = min((t for t in candidates if t is not None), default=None)
        if d is not None:
            # The vanilla clipper nudges a ray already starting inside the shape forward by 0.1%.
            if d < 0.001 and any(
                all(lo <= a + 0.001 * v - i < hi for lo, hi, a, v, i in zip(part, part[3:], start, delta, p))
                for part in shape
            ):
                d = 0.001
            return {
                "status": "blocked",
                "at": list(p),
                "state": state,
                "end": [round(a + d * v, 7) for a, v in zip(start, delta)],
                "distance": round(length * d, 7),
            }
    return {"status": "clear", "end": end, "distance": round(length, 7)}
