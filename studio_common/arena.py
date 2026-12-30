"""World block coordinates, Minecraft look angles and WorldStudio placement identity."""

import hashlib
import json
import math
from dataclasses import dataclass


def digest(value):
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(raw.encode()).hexdigest()


def placement_revision(scene):
    return digest({k: v for k, v in scene.items() if k != "revision"})


def anchor_revision(scene):
    return digest([scene[k] for k in ("anchors", "cameras", "rays")])


def cover_points(anchors, *, include_slot=True):
    points = dict(
        boss=anchors["boss"]["feet"],
        player=anchors["player"]["feet"],
        sidestep=anchors["side"]["feet"],
        beamOrigin=anchors["axis"]["origin"],
        aim=anchors["axis"]["aim"],
    )
    if include_slot:
        lo, hi = anchors["slot"]["min"], anchors["slot"]["maxInclusive"]
        points["wallSlot"] = [(lo[0] + hi[0] + 1) / 2, lo[1], (lo[2] + hi[2] + 1) / 2]
    return points


@dataclass(frozen=True)
class Transform:
    """Positive quarter turns are clockwise on an X-right, Z-down map. Pivot is block centre."""

    origin: tuple
    turns: int

    def offset(self, x, z):
        for _ in range(self.turns):
            x, z = -z, x
        return x, z

    def block(self, p):
        x, z = self.offset(p[0], p[2])
        return [self.origin[0] + x, self.origin[1] + p[1], self.origin[2] + z]

    def point(self, p):
        x, z = self.offset(p[0] - 0.5, p[2] - 0.5)
        return [
            round(v, 8) for v in (self.origin[0] + 0.5 + x, self.origin[1] + p[1], self.origin[2] + 0.5 + z)
        ]

    def box(self, bounds):
        a, b = self.block(bounds[:3]), self.block(bounds[3:])
        return list(map(min, a, b)) + list(map(max, a, b))


def inside(p, bounds):
    return all(a <= v < b + 1 for v, a, b in zip(p, bounds, bounds[3:]))


def angles(eye, target, *, digits=6):
    x, y, z = (b - a for a, b in zip(eye, target, strict=True))
    values = dict(yaw=math.degrees(math.atan2(-x, z)), pitch=-math.degrees(math.atan2(y, math.hypot(x, z))))
    return values if digits is None else {k: round(v, digits) for k, v in values.items()}
