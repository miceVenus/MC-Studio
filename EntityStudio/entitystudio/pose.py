"""Forward kinematics shared by offline bounds checks and the inspection CLI."""

from __future__ import annotations

from itertools import product

from ._shared import rig
from .schema import number

# Keep the original EntityStudio API for native callers.
rotation = rig.rotation
transform = rig.transform
add = rig.add
interpolate = rig.interpolate


def sample_deltas(clip, name, t, inputs=None):
    values = interpolate(clip["tracks"].get(name), t, clip.get("curve"))
    if drivers := clip.get("drivers", {}).get(name):
        from . import molang

        values = molang.apply(drivers, values, t, molang.context(t, inputs=inputs))
    return values


def matrices(data, clip=None, t=0, *, only=None, inputs=None, deltas=None):
    sample = data["clips"][clip] if clip is not None else {"tracks": {}, "length": 0}
    number(t, 0, sample["length"], "tick")

    def values(name):
        return deltas[name] if deltas is not None else sample_deltas(sample, name, t, inputs)

    return rig.forward(data["bones"], values, only=only)


def bounds(data, clip=None, t=0):
    world = matrices(data, clip, t)
    result = {}
    for bone in data["bones"]:
        pos, axes = world[bone["name"]]
        corners = []
        for b in bone["boxes"]:
            for signs in product((-0.5, 0.5), repeat=3):
                vec = [c + d * s for c, d, s in zip(b["center"], b["size"], signs)]
                corners.append(add(pos, transform(axes, vec)))
        if corners:
            coords = list(zip(*corners))
            result[bone["name"]] = [round(f(v), 4) for f in (min, max) for v in coords]
    return result
