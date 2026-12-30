"""State domains and collision geometry in sixteenths. The first value is the placement-independent default."""

from __future__ import annotations

from itertools import product

FAMILY = ("block", "bricks", "stairs", "slab", "wall", "fence", "door", "trapdoor", "pillar")
FORMS = (*FAMILY, "fence_gate", "button", "pressure_plate")
FACES = ("north", "east", "south", "west")
SIDES = (*FACES, "up", "down")
FULL = [0, 0, 0, 16, 16, 16]
BOOL = ("false", "true")
HALVES = ("bottom", "top")
DOMAINS = {
    "block": {},
    "bricks": {},
    "pillar": {"axis": ("y", "x", "z")},
    "slab": {"type": ("bottom", "top", "double"), "waterlogged": BOOL},
    "stairs": {
        "facing": FACES,
        "half": HALVES,
        "waterlogged": BOOL,
        "shape": ("straight", "inner_left", "inner_right", "outer_left", "outer_right"),
    },
    "wall": {**dict.fromkeys(FACES, ("none", "low", "tall")), "up": ("true", "false"), "waterlogged": BOOL},
    "fence": {**dict.fromkeys(FACES, BOOL), "waterlogged": BOOL},
    "door": {
        "facing": FACES,
        "half": ("lower", "upper"),
        "hinge": ("left", "right"),
        "open": BOOL,
        "powered": BOOL,
    },
    "trapdoor": {"facing": FACES, "half": HALVES, "open": BOOL, "powered": BOOL, "waterlogged": BOOL},
    "fence_gate": {"facing": FACES, "open": BOOL, "powered": BOOL, "in_wall": BOOL},
    "button": {"facing": FACES, "face": ("wall", "floor", "ceiling"), "powered": BOOL},
    "pressure_plate": {"powered": BOOL},
    "plant": {},
}
FORM_SLOTS = {
    "block": SIDES,
    "bricks": SIDES,
    "stairs": ("side", "top", "bottom"),
    "slab": ("side", "top", "bottom"),
    "pillar": ("side", "end"),
    "door": ("lower", "upper", "item"),
}
ZH = dict(
    zip(
        FORMS,
        ("块", "砖", "楼梯", "台阶", "墙", "栅栏", "门", "活板门", "柱", "栅栏门", "按钮", "压力板"),
        strict=True,
    )
)
TAGS = {
    "stairs": "stairs",
    "slab": "slabs",
    "wall": "walls",
    "fence": "fences",
    "fence_gate": "fence_gates",
    "door": "doors",
    "trapdoor": "trapdoors",
    "button": "buttons",
    "pressure_plate": "pressure_plates",
}


def combinations(domains, exclude=()):
    keys = sorted(set(domains) - set(exclude))
    for values in product(*(domains[key] for key in keys)):
        yield dict(zip(keys, values, strict=True))


def selector(state):
    return ",".join(f"{k}={state[k]}" for k in sorted(state))


def turn(box, times):
    """Clockwise viewed from above. The custom model front is +Z (south)."""
    x, y, z, u, v, w = box
    for _ in range(times % 4):
        x, z, u, w = 16 - w, x, 16 - z, u
    return [x, y, z, u, v, w]


def stair_boxes(state):
    upper = state["half"] == "top"
    base, step = (8, 0) if upper else (0, 8)
    shape = state["shape"]
    result = [[0, base, 0, 16, base + 8, 16]]
    if not shape.startswith("outer"):
        result.append([0, step, 0, 16, step + 8, 8])
    if shape != "straight":
        left = 0 if shape.endswith("left") else 8
        z = 8 if shape.startswith("inner") else 0
        result.append([left, step, z, left + 8, step + 8, z + 8])
    return [turn(b, FACES.index(state["facing"])) for b in result]


def rails(state, wall, collision):
    radius, arm = (4, 3) if wall else (2, 2)
    height = 24 if collision else 16
    result = []
    if not wall or state["up"] == "true":
        result.append([8 - radius, 0, 8 - radius, 8 + radius, height, 8 + radius])
    for i, side in enumerate(FACES):
        if state[side] not in ("false", "none"):
            top = 14 if not collision and state[side] == "low" else height
            result.append(turn([8 - arm, 0, 0, 8 + arm, top, 8 + arm], i))
    return result


def shapes(form, state):
    """Return (collision, selection). Preserve empty and out-of-cell shapes."""
    angle = FACES.index(state.get("facing", "north"))
    opened = state.get("open") == "true"
    powered = state.get("powered") == "true"
    if form in ("block", "bricks", "pillar"):
        shape = [FULL]
    elif form == "stairs":
        shape = stair_boxes(state)
    elif form == "slab":
        y = 8 if state["type"] == "top" else 0
        shape = [[0, y, 0, 16, 8 if state["type"] == "bottom" else 16, 16]]
    elif form in ("fence", "wall"):
        return rails(state, form == "wall", True), rails(state, form == "wall", False)
    elif form == "door" or form == "trapdoor" and opened:
        if form == "door" and opened:
            angle += -1 if state["hinge"] == "right" else 1
        shape = [turn([0, 0, 13, 16, 16, 16], angle)]
    elif form == "trapdoor":
        y = 13 if state["half"] == "top" else 0
        shape = [[0, y, 0, 16, y + 3, 16]]
    elif form == "fence_gate":
        height = 13 if state["in_wall"] == "true" else 16
        return ([] if opened else [turn([0, 0, 6, 16, 24, 10], angle)]), [
            turn([0, 0, 6, 16, height, 10], angle)
        ]
    elif form == "button":
        depth = 1 if powered else 2
        if state["face"] == "wall":
            bounds = [5, 6, 16 - depth, 11, 10, 16]
        else:
            y = 0 if state["face"] == "floor" else 16 - depth
            bounds = [5, y, 6, 11, y + depth, 10]
        return [], [turn(bounds, angle)]
    elif form == "pressure_plate":
        return [], [[1, 0, 1, 15, 0.5 if powered else 1, 15]]
    elif form == "plant":
        return [], [[2, 0, 2, 14, 13, 14]]
    else:
        raise ValueError(f"Unknown shape {form}")
    return shape, shape
