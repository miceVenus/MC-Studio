"""Compare warning intent with the actual section of the swept player box."""

from __future__ import annotations

import math
from itertools import combinations, product

from .ballistics import add, point, sub
from .overlay import project


def dot(a, b):
    return sum(x * y for x, y in zip(a, b, strict=True))


def interval(trial, feet):
    """Optimize lateral translation of the target AABB over a finite ray, before cover.

    Each slab bounds (s, d), where s is distance along the ray and d is
    lateral player displacement. Test the vertices of the convex polygon.
    This also works for diagonal beams and slopes near the limits of reach.
    """
    box, _ = trial.target(feet)
    plane = [(-1, 0, 0), (1, 0, trial.r["range"])]
    pad = trial.r["laserInflation"]
    for i, (a, n, u) in enumerate(zip(trial.direction, trial.normal, trial.origin, strict=True)):
        plane.extend([(a, -n, box[i + 3] + pad - u), (-a, n, u - box[i] + pad)])
    offsets = []
    for (a, b, c), (x, y, z) in combinations(plane, 2):
        det = a * y - b * x
        if abs(det) < 1e-12:
            continue
        s, d = (c * y - b * z) / det, (a * z - x * c) / det
        if all(i * s + j * d <= k + 1e-9 for i, j, k in plane):
            offsets.append(d)
    return (min(offsets), max(offsets)) if offsets else None


def visual_test(bounds, v):
    if bounds is None:
        return dict(status="no_section")
    left, right = bounds
    outer = v["outer"]
    excess = round(max(0.0, outer + left, outer - right), 10)
    gap = round(max(0.0, -left - outer, right - outer), 10)
    return dict(
        status="compared",
        visualExcess=excess,
        uncovered=gap,
        decorationOnly=max(0.0, v["decor"] - max(outer, -left, right)),
        issues=[
            k for k, w in (("visual_excess", excess), ("danger_uncovered", gap)) if w > v["tolerance"] + 1e-9
        ],
    )


def boundary(trial):
    e = trial.t
    r = trial.r
    feet = trial.plan.feet
    n = trial.normal
    v = r["visual"]
    # Reference feet are centered on the firing plane, irrespective of case movement.
    ref = point(feet, n, -dot(sub(feet, trial.origin), n))
    bounds = interval(trial, ref)
    walls = trial.walls(e["fire"])
    rows = []
    if bounds:
        for side, limit in zip((-1, 1), bounds, strict=True):
            for kind, delta in (("inside", -0.01), ("boundary", 0.0), ("outside", 0.01)):
                offset = limit + delta * side
                pos = point(ref, n, offset)
                info = trial.probe(pos, walls)
                rows.append(
                    dict(
                        side=side,
                        kind=kind,
                        offset=offset,
                        feet=pos,
                        inWarning=abs(offset) <= v["outer"] + 1e-9,
                        inCore=abs(offset) <= v["core"] + 1e-9,
                        inDecor=abs(offset) <= v["decor"] + 1e-9,
                        **info,
                    )
                )
    wall = trial.probe(ref, walls)["firstBlock"]
    cover = []
    if wall:
        for name, sign in (("before", -1), ("behind", 1)):
            axis = point(wall["at"], trial.direction, 2 * sign)
            pos = add(axis, (0, -trial.height * 0.5, 0))
            cover.append(dict(side=name, feet=pos, **trial.probe(pos, walls)))
    intent = visual_test(bounds, v)
    if e["fire"] - e["focus"] < v["minimumWarning"]:
        intent.setdefault("issues", []).append("short_warning")
    final = dot(sub(trial.position(e["end"] - 1), ref), n)
    return dict(
        tick=e["fire"],
        normal=n,
        reference=ref,
        bounds=bounds,
        probes=rows,
        cover=cover,
        intent=intent,
        finalLateral=final,
        finalClearance=max(bounds[0] - final, final - bounds[1]) if bounds else None,
    )


def window(samples):
    """Retain overlap when observations are noisy. Do not infer unsampled start ticks."""
    success = [s["start"] for s in samples if s["success"] is True]
    failure = [s["start"] for s in samples if s["success"] is False]
    return dict(
        latestSuccess=max(success, default=None),
        earliestFailure=min(failure, default=None),
        overlap=bool(success and failure and max(success) >= min(failure)),
    )


def dodge(trial):
    """Ideal constant-speed, zero-latency strafe. Never used as an observed timing."""
    cfg = trial.r.get("dodge")
    if not cfg:
        return None
    rows = []
    for start in cfg["starts"]:
        hit = None
        for t in range(trial.t["fire"], trial.t["end"]):
            d = min(cfg["distance"], max(t - start, 0) * cfg["speed"])
            info = trial.probe(point(trial.plan.feet, trial.normal, d), trial.walls(t))
            if info["contact"] and info["clear"]:
                hit = t
                break
        rows.append(dict(start=start, firstEligible=hit, success=hit is None))
    return dict(
        origin=trial.plan.feet,
        speed=cfg["speed"],
        distance=cfg["distance"],
        samples=rows,
        **window(rows),
    )


def camera_layers(trial, frame, camera=None):
    """All layers use one perspective. Points behind the camera stay null."""
    feet = frame["player"]["feet"]
    if camera is None:
        eye = add(feet, (0, min(1.62, trial.height * 0.9), 0))
        x, y, z = sub(trial.origin, eye)
        camera = dict(
            worldEye=eye,
            yaw=math.degrees(math.atan2(-x, z)),
            pitch=math.degrees(math.atan2(-y, math.hypot(x, z))),
            width=960,
            height=540,
            fov=70,
        )
    pixel = project(camera)
    end = frame["laser"]["endpoint"]
    n = trial.normal
    v = frame["visual"]
    box = frame["player"]["box"]
    corners = list(product(*[(box[i], box[i + 3]) for i in range(3)]))
    layers = dict(
        camera=camera,
        box=[pixel(p) for p in corners],
        shards=[[pixel(q["start"]), pixel(q["end"])] for s in frame["shards"] for q in s["segments"]],
        wall=pixel(end) if frame["laser"]["firstBlock"] else None,
    )

    # Reproject successive points so that the visible part survives eye-plane clipping.
    def line(offset):
        return [
            pixel(point(point(trial.origin, sub(end, trial.origin), i / 64), n, offset)) for i in range(65)
        ]

    if frame["ray"]["locked"]:
        layers["axis"] = line(0)
    if v["beam"] or v["warning"] or v["fade"]:
        for key in ("core", "outer", "decor"):
            layers[key] = [line(-v[key]), line(v[key])]
        if not v["fade"]:
            ref = point(feet, n, -dot(sub(feet, trial.origin), n))
            bounds = interval(trial, ref)
            if bounds:
                layers["danger"] = [line(d) for d in bounds]
    return layers
