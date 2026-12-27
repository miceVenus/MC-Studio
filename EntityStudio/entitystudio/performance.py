"""Compile a separate visual plan. Logical bones, authored tracks and server hitboxes stay intact."""

from __future__ import annotations

import re
from collections import defaultdict

from .atlas import faces
from .schema import number, require, valid_name

TIERS = [[0, None, 0], [24, 200, 20], [48, 100, 10], [80, 45, 5]]
# Direction order agrees with the six UV islands and ModelPart.Cube. Model Y/Z point up/forward.
SIDES = ((1, 1), (1, -1), (0, -1), (2, 1), (0, 1), (2, -1))


def _mask(cube, base, glow):
    bits = 0
    opaque = True
    for i, (x, y, w, h) in enumerate(
        faces(*cube["uv"], *cube.get("uvSize", cube["size"]))
    ):
        if not w or not h:
            opaque = False
            continue
        rect = (x, y, x + w, y + h)
        if base.crop(rect).getchannel("A").getextrema()[0] != 255:
            opaque = False
        g = glow.crop(rect)
        if g.getbbox() and g.convert("RGB").getbbox():
            bits |= 1 << i
    return bits, opaque


def _bounds(cube):
    return [(c - d * 0.5, c + d * 0.5) for c, d in zip(cube["center"], cube["size"])]


def _visible(bounds, others):
    mask = 63
    for other in others:
        if bounds is other:
            continue
        for face, (axis, sign) in enumerate(SIDES):
            plane = bounds[axis][int(sign > 0)]
            a, b = other[axis]
            if not (a <= plane < b if sign > 0 else a < plane <= b):
                continue
            if all(
                i == axis or (x <= bounds[i][0] and y >= bounds[i][1])
                for i, (x, y) in enumerate(other)
            ):
                mask &= ~(1 << face)
    return mask


def _protected(rig, groups, graph, pins):
    keep = set(pins)
    for members in groups.values():
        keep.update(members)
    moving = {socket["bone"] for socket in rig["sockets"].values()}
    for bone in rig["bones"]:
        if re.search("crown|crest|eye|jaw|horn|warning|telegraph", bone["name"]):
            keep.add(bone["name"])
    moving.update(n for clip in rig["clips"].values() for n in clip["tracks"])
    for layers in (graph or {}).get("states", {}).values():
        for layer in layers:
            if any(layer["look"] + layer["offset"]) or layer["scale"] != [1, 1, 1]:
                moving.update(layer["mask"])
    for p in (graph or {}).get("procedures", []):
        moving.update(p["bones"])
        for chain in p.get("legs", []):
            moving.update(chain)
    return keep, moving


def prepare(rig, base, glow, options=False, groups=None, graph=None):
    groups = {} if groups is None else groups
    bones = {b["name"]: b for b in rig["bones"]}
    require(isinstance(groups, dict), "Expected named bone groups")
    for key, names in groups.items():
        valid_name(key, "group")
        require(
            key not in bones
            and isinstance(names, list)
            and names
            and set(names) <= bones.keys(),
            "Invalid or ambiguous bone group " + key,
        )
    enabled = options is not False
    opt = {} if type(options) is bool else options
    require(
        isinstance(opt, dict) and set(opt) <= {"tiers", "keep", "merge", "cull"},
        "Invalid performance configuration",
    )
    tiers = opt.get("tiers", TIERS if enabled else TIERS[:1])
    require(isinstance(tiers, list) and 1 <= len(tiers) <= 8, "Expected 1..8 LOD tiers")
    previous = -1
    budget = 2048
    for i, row in enumerate(tiers):
        require(isinstance(row, list) and len(row) == 3, "Expected [distance,boxes,hz]")
        distance, count, hz = row
        number(distance, 0, 1e5, "distance")
        require(
            distance > previous and type(hz) is int and hz in (0, 1, 2, 4, 5, 10, 20),
            "Invalid distance or Hz",
        )
        if i == 0:
            require(row == [0, None, 0], "Near tier must preserve all details")
        else:
            number(count, 1, budget, "box budget", integer=True)
            budget = count
        previous = distance
    for key in ("merge", "cull"):
        require(type(opt.get(key, enabled)) is bool, "Expected boolean " + key)
    pins = opt.get("keep", [])
    require(
        isinstance(pins, list) and set(pins) <= bones.keys(), "Unknown LOD keep bone"
    )
    keep, moving = _protected(rig, groups, graph, pins)
    parents = {b["parent"] for b in bones.values()}
    merged = {}
    pieces = []
    priorities = []
    boxes = []
    materials = {}
    for name, bone in bones.items():
        merge = (
            opt.get("merge", enabled)
            and bone["parent"]
            and name not in parents | keep | moving
            and not any(bone["rotate"])
            and bone["boxes"]
        )
        if merge:
            merged[name] = bone["parent"]
        for i, cube in enumerate(bone["boxes"]):
            uv = tuple(cube["uv"])
            if uv not in materials:
                materials[uv] = _mask(cube, base, glow)
            emissive, opaque = materials[uv]
            center = cube["center"]
            if merge:
                center = [a + b for a, b in zip(center, bone["pivot"])]
            pieces.append(
                {
                    "source": name,
                    "index": i,
                    "bone": merged.get(name, name),
                    "center": center,
                    "glow": emissive,
                    "faces": [],
                }
            )
            boxes.append((_bounds(cube), opaque))
            x, y, z = cube["size"]
            score = (x * y + y * z + z * x) * (1.5 if emissive else 1)
            priorities.append((name in keep, score))
    # Keep one silhouette piece per socket, without pinning an entire detailed torso.
    for socket in rig["sockets"].values():
        candidates = [i for i, p in enumerate(pieces) if p["source"] == socket["bone"]]
        if candidates:
            i = max(candidates, key=priorities.__getitem__)
            priorities[i] = (True, priorities[i][1])
    order = sorted(range(len(pieces)), key=priorities.__getitem__, reverse=True)
    pinned = sum(x[0] for x in priorities)
    reports = []
    for distance, count, hz in tiers:
        selected = set(order[: max(pinned, count or len(order))])
        opaque = defaultdict(list)
        if opt.get("cull", enabled):
            for i in selected:
                if boxes[i][1]:
                    opaque[pieces[i]["source"]].append(boxes[i][0])
        for i, piece in enumerate(pieces):
            # Only occluders with the exact same transform and visibility. Re-evaluate after each LOD cut.
            mask = (
                _visible(boxes[i][0], opaque[piece["source"]]) if i in selected else 0
            )
            piece["faces"].append(mask)
        visible = [p for p in pieces if p["faces"][-1]]
        lit = [p["faces"][-1] & p["glow"] for p in visible]
        n = sum(p["faces"][-1].bit_count() for p in visible)
        g = sum(m.bit_count() for m in lit)
        reports.append(
            {
                "distance": distance,
                "hz": hz,
                "budget": count,
                "selected": len(selected),
                "boxes": len(visible),
                "glowBoxes": sum(bool(m) for m in lit),
                "baseFaces": n,
                "glowFaces": g,
                "triangles": 2 * (n + g),
                "culledFaces": len(selected) * 6 - n,
                "overBudget": count is not None and len(selected) > count,
            }
        )
    dependencies = {}
    for socket, spec in rig["sockets"].items():
        n = spec["bone"]
        path = []
        while n:
            path.append(n)
            n = bones[n]["parent"]
        dependencies[socket] = path[::-1]
    rig["visual"] = {
        "groups": groups,
        "tiers": [{"distance": d, "hz": hz} for d, _, hz in tiers],
        "pieces": pieces,
    }
    return {
        "bones": len(bones),
        "boxes": len(pieces),
        "pinnedBoxes": pinned,
        "mergedLeaves": merged,
        "socketChains": dependencies,
        "tiers": reports,
        "estimatesOnly": True,
    }
