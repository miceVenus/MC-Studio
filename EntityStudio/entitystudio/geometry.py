"""Units are author pixels until the last transform. Basis arrays are columns, forward is +Z."""

from __future__ import annotations

import itertools
import math

from .pose import add, matrices, rotation, transform
from .schema import number, require
from .timeline import AIM, ROOT, sample_tick, schedule

ZERO = (0, 0, 0)
IDENTITY = rotation(ZERO)


def mul(a, b):
    return [transform(a, axis) for axis in b]


def scaled(v, k):
    return [n * k for n in v]


def sub(a, b):
    return [x - y for x, y in zip(a, b, strict=True)]


def dot(a, b):
    return sum(x * y for x, y in zip(a, b, strict=True))


def norm(v):
    return math.sqrt(dot(v, v))


def rigid(axes):
    """Retain the socket's aim under non-uniform scaling. Volumes have fixed physical units."""

    def unit(v):
        return scaled(v, 1 / norm(v))

    def cross(a, b):
        return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]

    forward = unit(axes[2])
    right = unit(cross(axes[1], forward))
    return [right, unit(cross(forward, right)), forward]


def nearest_segment(p, a, b):
    d = sub(b, a)
    alpha = max(0, min(1, dot(sub(p, a), d) / max(dot(d, d), 1e-16)))
    return add(a, scaled(d, alpha))


def clean(v):
    return [round(x, 7) for x in v]


def binding(data, name, world, aim=None):
    if name == ROOT:
        return ZERO, IDENTITY
    if name == AIM:
        return (aim if aim is not None else [0, 0, 16 * data["attack"]["reach"]]), IDENTITY
    node = data["sockets"][name]
    p, basis = world[node["bone"]]
    return add(p, transform(basis, node["offset"])), rigid(mul(basis, rotation(node["rotate"])))


def at(data, clip, tick, name, aim=None):
    """Evaluate only the ancestors of a socket when sampling long trails."""
    if name in (ROOT, AIM):
        return binding(data, name, {}, aim)
    bone = data["sockets"][name]["bone"]
    return binding(data, name, matrices(data, clip, tick, only=bone))


def shape_at(data, v, socket, stage):
    """Expand an authored region at a world anchor. Sweep history is supplied by the caller."""
    geom = {
        "pos": socket["pos"],
        "axes": socket["axes"],
        "kind": v["kind"],
        "role": v["role"],
        "socket": v["socket"],
    }
    for field in ("radius", "height", "length"):
        if field in v:
            geom[field] = v[field] / 16
    if v.get("useAttackRadius"):
        geom["radius"] = (data["boss"]["rage"] if stage == 2 else data["attack"])["radius"]
    if v.get("feetTest"):
        geom["feetTest"]=True
    if "size" in v:
        geom["size"] = scaled(v["size"], 1 / 16)
    if "angle" in v:
        geom["angle"] = v["angle"]
    if "length" in v:
        geom["tip"] = clean(add(geom["pos"], scaled(socket["forward"], geom["length"])))
    return geom


def sample(
    data, clip, tick, *, origin=(0, 0, 0), yaw=0, stage=1, aim=None, interval=1, volumes=True, _clock=None
):
    clock = _clock or schedule(data, clip, stage=stage)
    number(tick, 0, clock["length"], "tick")
    number(interval, 0.0001, 1200, "velocity interval")
    require(
        len(origin) == 3 and all(math.isfinite(x) for x in origin),
        "origin needs three finite block coordinates",
    )
    require(math.isfinite(yaw), "Invalid yaw")
    yaw_axes = rotation([0, -yaw, 0])

    def position(p):
        return clean(add(origin, scaled(transform(yaw_axes, p), 1 / 16)))

    aim_local = None
    if aim is not None:
        require(len(aim) == 3 and all(math.isfinite(x) for x in aim), "aim needs three world coordinates")
        aim_local = scaled(transform(rotation([0, yaw, 0]), sub(aim, origin)), 16)

    def author_time(t):
        if clock["hit"] is None:
            return t
        return sample_tick(t, clock["poseHit"], clock["poseLength"], clock["hit"], clock["length"])

    previous = max(0, tick - interval)
    pose = author_time(tick)
    world = matrices(data, clip, pose)
    prev = matrices(data, clip, author_time(previous)) if tick > 0 else world
    sockets = {}
    for name in [ROOT, AIM, *data.get("sockets", {})]:
        p, basis = binding(data, name, world, aim_local)
        old = binding(data, name, prev, aim_local)[0]
        axes = mul(yaw_axes, basis)
        v = scaled(sub(position(p), position(old)), 1 / (tick - previous)) if tick > 0 else ZERO
        sockets[name] = {
            "modelPx": clean(p),
            "pos": position(p),
            "axes": [clean(x) for x in axes],
            "forward": clean(axes[2]),
            "velocity": clean(v),
        }
    shapes = {}
    for key, v in data.get("volumes", {}).items() if volumes else []:
        if v.get("clip", clip) != clip or not v.get("start", 0) <= pose <= v.get("end", clock["poseLength"]):
            continue
        name = v["socket"]
        socket = sockets[name]
        geom = shape_at(data, v, socket, stage)
        if v["kind"] == "sweep":
            start = max(v.get("start", 0), pose - v["history"])
            steps = math.ceil((pose - start) * v["samples"])
            trail = [
                position(at(data, clip, start + (pose - start) * i / steps, name, aim_local)[0])
                for i in range(steps)
            ]
            geom["path"] = [*trail, socket["pos"]]
        shapes[key] = geom
    return {
        "clip": clip,
        "stage": stage,
        "tick": tick,
        "poseTick": pose,
        "origin": list(origin),
        "yaw": yaw,
        "sockets": sockets,
        "volumes": shapes,
        "events": [e for e in clock["events"] if e["tick"] == tick],
    }


def contains(shape, point):
    """Point test for local debugging. The game server performs final damage and sight checks."""
    p = shape["pos"]
    d = sub(point, p)
    x, y, z = (dot(axis, d) for axis in shape["axes"])
    kind = shape["kind"]
    radius = shape.get("radius", 0) + 1e-6
    if kind == "box":
        return all(abs(n) <= k / 2 + 1e-6 for n, k in zip([x, y, z], shape["size"], strict=True))
    if kind == "sphere":
        return norm(d) <= radius
    if kind in ("capsule", "ray"):
        return math.dist(point, nearest_segment(point, p, shape["tip"])) <= radius
    if kind == "sweep":
        trail = shape["path"]
        return math.dist(point, p) <= radius or any(
            math.dist(point, nearest_segment(point, a, b)) <= radius for a, b in itertools.pairwise(trail)
        )
    if kind in ("cylinder", "sector"):
        if math.hypot(x, z) > radius or abs(y) > shape["height"] / 2 + 1e-6:
            return False
        return kind == "cylinder" or abs(math.degrees(math.atan2(x, z))) <= shape["angle"] / 2 + 1e-6
    raise ValueError("Unknown shape " + kind)


def trail(data, clip, name, start, end, step=1, **opts):
    number(step, 0.05, 1200, "step")
    require(0 <= start <= end and (end - start) / step <= 24000, "Invalid sampling interval")
    result = []
    clock = schedule(data, clip, stage=opts.get("stage", 1))
    n = math.ceil((end - start) / step)
    for i in range(n + 1):
        t = min(end, start + i * step)
        sample_at = sample(data, clip, t, interval=step, volumes=False, _clock=clock, **opts)
        result.append({"tick": t, **sample_at["sockets"][name]})
    return result
