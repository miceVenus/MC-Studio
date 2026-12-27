"""Integral transforms on the XZ plane and Minecraft block states."""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from typing import TypeAlias

from .common import integer, require, resource

Pos: TypeAlias = tuple[int, int, int]
ZERO = (0, 0, 0)
DIRECTIONS = ("north", "east", "south", "west")
STEPS = ((0, 0, -1), (1, 0, 0), (0, 0, 1), (-1, 0, 0))
AIR = {"minecraft:air", "minecraft:cave_air", "minecraft:void_air"}
TOKEN = re.compile(r"[a-z0-9_.+-]+")


def pos(value, *, lo=-30_000_000, hi=30_000_000) -> Pos:
    require(
        isinstance(value, (list, tuple)) and len(value) == 3,
        f"Expected [x, y, z], got {value!r}",
        "coordinate",
    )
    x, y, z = value
    return integer(x, lo, hi), integer(y, lo, hi), integer(z, lo, hi)


def add(a: Pos, b: Pos) -> Pos:
    return a[0] + b[0], a[1] + b[1], a[2] + b[2]


def scale(v: Pos, n: int) -> Pos:
    return v[0] * n, v[1] * n, v[2] * n


def within(p: Pos, size: Pos) -> bool:
    return 0 <= p[0] < size[0] and 0 <= p[1] < size[1] and 0 <= p[2] < size[2]


def corners(a: Pos, b: Pos) -> tuple[Pos, Pos]:
    return tuple(map(min, a, b)), tuple(map(max, a, b))


@dataclass(frozen=True, slots=True)
class State:
    id: str
    properties: tuple[tuple[str, str], ...] = ()

    @classmethod
    def make(cls, block_id, properties):
        resource(block_id)
        props = []
        for k, v in properties.items():
            if isinstance(v, (bool, int)):
                v = str(v).lower()
            require(
                isinstance(k, str) and isinstance(v, str) and TOKEN.fullmatch(k) and TOKEN.fullmatch(v),
                f"Invalid block property {k}={v}",
                "invalid_state",
            )
            props.append((k, v))
        return cls(block_id, tuple(sorted(props)))

    @property
    def air(self):
        return self.id in AIR

    def __str__(self):
        if not self.properties:
            return self.id
        return self.id + "[" + ",".join(f"{k}={v}" for k, v in self.properties) + "]"

    def nbt(self):
        entry = {"Name": self.id}
        if self.properties:
            entry["Properties"] = dict(self.properties)
        return entry


@lru_cache(8192)
def parse(text: str) -> State:
    name, opening, tail = text.partition("[")
    properties = {}
    if opening:
        require(tail.endswith("]"), f"Missing ] in {text}", "invalid_state")
        for pair in tail[:-1].split(",") if tail[:-1] else []:
            key, sep, value = pair.partition("=")
            require(
                sep and key not in properties, f"Bad or repeated property {pair} in {text}", "invalid_state"
            )
            properties[key] = value
    return State.make(name, properties)


@dataclass(frozen=True, slots=True)
class Pose:
    """Mirror local X first, rotate clockwise in quarter turns, then translate."""

    offset: Pos = ZERO
    turns: int = 0
    flip: bool = False

    def vector(self, v: Pos) -> Pos:
        x, y, z = v
        if self.flip:
            x = -x
        if self.turns == 1:
            return -z, y, x
        if self.turns == 2:
            return -x, y, -z
        if self.turns == 3:
            return z, y, -x
        return x, y, z

    def point(self, p: Pos) -> Pos:
        return add(self.offset, self.vector(p))

    def inverse(self) -> Pose:
        transform = Pose(ZERO, self.turns if self.flip else -self.turns % 4, self.flip)
        return Pose(transform.vector(scale(self.offset, -1)), transform.turns, transform.flip)

    def child(self, at=ZERO, rotate=0, mirror="none") -> Pose:
        require(type(rotate) is int and rotate % 90 == 0, "rotate must be a multiple of 90 degrees")
        require(mirror in ("none", "x", "z"), "mirror must be none, x or z")
        n = rotate // 90 + (2 if mirror == "z" else 0)
        return Pose(
            self.point(at), (self.turns + (-n if self.flip else n)) % 4, self.flip ^ (mirror != "none")
        )

    def facing(self, direction):
        if direction not in DIRECTIONS:
            return direction
        index = DIRECTIONS.index(direction)
        return DIRECTIONS[(self.turns + (-index if self.flip else index)) % 4]

    def state(self, original: State) -> State:
        return orient(original, self.turns, self.flip)


@lru_cache(32768)
def orient(original: State, turns: int, flip: bool) -> State:
    if not original.properties or (not turns and not flip):
        return original
    pose = Pose(ZERO, turns, flip)
    out = {}
    for key, value in original.properties:
        if key in ("facing", "horizontal_facing", "direction"):
            value = pose.facing(value)
        elif key in ("axis", "horizontal_axis") and turns % 2:
            value = {"x": "z", "z": "x"}.get(value, value)
        elif key == "rotation" and value.isdigit() and int(value) < 16:
            value = str((turns * 4 + (-1 if flip else 1) * int(value)) % 16)
        elif key == "orientation":
            value = "_".join(pose.facing(d) for d in value.split("_"))
        elif key == "shape" and value.startswith("ascending_"):
            value = "ascending_" + pose.facing(value[10:])
        elif key == "shape" and "_" in value and all(d in DIRECTIONS for d in value.split("_")):
            value = "_".join(
                sorted(
                    (pose.facing(d) for d in value.split("_")), key=("north", "south", "east", "west").index
                )
            )
        elif flip and key in ("hinge", "shape", "type"):
            prefix, _, side = value.rpartition("_")
            if side in ("left", "right"):
                value = (prefix + "_" if prefix else "") + ("right" if side == "left" else "left")
        out[pose.facing(key)] = value
    return State.make(original.id, out)
