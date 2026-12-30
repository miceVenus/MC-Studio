"""L2 rigs. Convert absolute bind pivots to EntityStudio space and bound the full motion, including arcs."""

from __future__ import annotations

import math
from itertools import pairwise, product

from studio_common import rig as pose

from .templates import BOOL
from .validation import array, boolean, choice, identifier, mapping, number, require, resource, vector

PART_FIELDS = (
    "clip",
    "trigger",
    "mode",
    "slot",
    "display",
    "open_sound",
    "close_sound",
    "check_space",
    "event",
    "collision",
)
ZERO = [0] * 6


def bones(spec, key):
    defs = mapping(spec.get("bones"), key + ".bones")
    require(1 <= len(defs) <= 48, f"{key}: expected 1..48 bones")
    result, path, depth = {}, set(), {None: 0}

    def add(name):
        if name in result:
            return
        at = key + ".bones." + identifier(name, "bone")
        require(name not in path, f"{at}: cyclic parent")
        path.add(name)
        raw = mapping(defs[name], at, ("pivot", "parent"))
        parent = raw.get("parent")
        if parent is not None:
            choice(parent, at + ".parent", defs)
            add(parent)
        depth[name] = depth[parent] + 1
        require(depth[name] <= 12, f"{at}: parent chain exceeds 12 bones")
        result[name] = {
            "pivot": vector(raw.get("pivot", [8, 0, 8]), at + ".pivot", -16, 32),
            "parent": parent,
        }
        path.remove(name)

    for name in sorted(defs):
        add(name)
    return result


def clip(raw, at, rig):
    mapping(raw, at, ("length", "curve", "tracks"))
    length = number(raw.get("length"), at + ".length", 1, 1200, integer=True)
    curve = choice(raw.get("curve", "smoothstep"), at + ".curve", ("linear", "smoothstep"))
    tracks = mapping(raw.get("tracks"), at + ".tracks", rig)
    require(tracks, f"{at}: missing tracks")
    for bone, frames in tracks.items():
        name = at + ".tracks." + bone
        last = -1
        moving = False
        for i, row in enumerate(array(frames, name, 2, 128)):
            k = f"{name}[{i}]"
            array(row, k, 7, 7)
            t = number(row[0], k + ".tick", 0, length)
            require(t - last >= 0.0001, f"{k}: key times must increase")
            vector(row[1:4], k + ".translation", -48, 48)
            vector(row[4:], k + ".rotation", -1440, 1440)
            if row[1:] != ZERO:
                moving = True
            last = t
        require(
            frames[0] == [0] * 7 and last == length,
            f"{name}: start at the bind pose on tick 0 and end on tick {length}",
        )
        require(moving, f"{name}: remove an unused track or author a movement")
    return {"length": length, "curve": curve, "tracks": tracks}


def _collision(raw, at, length, block, owners):
    """One property per independently reversible part. Variants still own the actual shapes."""
    mapping(raw, at, ("property", "open_from"))
    key = identifier(raw.get("property", "open"), at + ".property")
    require(key not in owners, f"{at}.property: conflicting ownership of {key} with {owners.get(key)}")
    owners[key] = at
    require(
        block.domains.setdefault(key, BOOL) == BOOL,
        f"{at}.property: {key} requires [false, true] with a closed default",
    )
    threshold = number(raw.get("open_from"), at + ".open_from", 1, length, integer=True)
    return {"property": key, "open_from": threshold}


def _part(part, at, clips, block, properties):
    mapping(part, at, PART_FIELDS)
    action = choice(part.get("clip"), at + ".clip", clips)
    trigger = choice(part.get("trigger", "use"), at + ".trigger", ("use", "exit", "projectile", "host"))
    mode = choice(
        part.get("mode", "pulse" if trigger == "exit" else "toggle"), at + ".mode", ("pulse", "toggle")
    )
    require(trigger != "exit" or mode == "pulse", f"{at}: a seat exit must pulse")
    result = {
        "clip": action,
        "trigger": trigger,
        "mode": mode,
        "check_space": boolean(part.get("check_space", True), at + ".check_space"),
        "event": choice(
            part.get("event", "block" if mode == "pulse" else "container"),
            at + ".event",
            ("container", "block", "none"),
        ),
    }
    for field, default in (
        ("open_sound", "minecraft:block.barrel.open"),
        ("close_sound", "minecraft:block.barrel.close"),
    ):
        sound = part.get(field, default if mode == "toggle" else None)
        result[field] = "" if sound is None else resource(sound, at + "." + field)
    if "slot" in part:
        inv = block.components.get("inventory", {})
        require(
            inv.get("mode") == "slots" and mode == "toggle",
            f"{at}: slot requires a toggle and inventory in slots mode",
        )
        result["slot"] = number(part["slot"], at + ".slot", 0, inv["rows"] * 9 - 1, integer=True)
        if "display" in part:
            result["display"] = choice(part["display"], at + ".display", block.cfg["sockets"])
    else:
        require("display" not in part, f"{at}: display requires a slot")
    if "collision" in part:
        require(mode == "toggle", f"{at}.collision: use a reversible toggle, got {mode}")
        result["collision"] = _collision(
            part["collision"], at + ".collision", clips[action]["length"], block, properties
        )
    return result


def pose_data(rig):
    """The same forward kinematics as EntityStudio. Pivots here are measured from the block corner."""
    data = []
    for name, spec in rig["bones"].items():
        parent = spec["parent"]
        base = rig["bones"][parent]["pivot"] if parent else [0] * 3
        pivot = [a - b for a, b in zip(spec["pivot"], base)]
        data.append({"name": name, "parent": parent, "pivot": pivot, "rotate": [0] * 3})
    return {"bones": data, "clips": rig["clips"]}


def matrices(rig, clip, tick, *, only=None):
    data = pose_data(rig)
    sample = data["clips"][clip] if clip is not None else {"tracks": {}, "length": 0}
    number(tick, "tick", 0, sample["length"])

    def values(name):
        return pose.interpolate(sample["tracks"].get(name), tick, sample.get("curve"))

    return pose.forward(data["bones"], values, only=only)


def point(rig, name, coord, clip_name, tick):
    if not name:
        return list(coord)
    base = rig["bones"][name]["pivot"]
    p, m = matrices(rig, clip_name, tick, only=name)[name]
    return pose.add(p, pose.transform(m, [a - b for a, b in zip(coord, base)]))


def _sin(low, high):
    if high - low >= 360:
        return (-1.0, 1.0)
    ends = [math.sin(math.radians(a)) for a in (low, high)]
    for k in range(math.ceil((low - 90) / 180), math.floor((high - 90) / 180) + 1):
        ends.append((-1.0) ** k)
    return (min(ends), max(ends))


def _mul(a, b):
    values = [i * j for i in a for j in b]
    return min(values), max(values)


def _plus(a, b):
    return a[0] + b[0], a[1] + b[1]


def _rotate(intervals, pivot, left, right):
    # Interval arithmetic conservatively encloses the whole arc. Endpoint AABBs alone miss extrema.
    xyz = [(lo - p, hi - p) for (lo, hi), p in zip(intervals, pivot)]
    for k in range(3):
        lo, hi = sorted((left[k + 3], right[k + 3]))
        if lo == hi == 0:
            continue
        i, j = (k + 1) % 3, (k + 2) % 3
        s = _sin(lo, hi)
        c = _sin(lo + 90, hi + 90)
        u, v = xyz[i], xyz[j]
        xyz[i] = _plus(_mul(u, c), _mul(v, (-s[1], -s[0])))
        xyz[j] = _plus(_mul(u, s), _mul(v, c))
    return [_plus(a, (p + min(u, v), p + max(u, v))) for a, p, u, v in zip(xyz, pivot, left, right)]


def _base_box(cube):
    box = cube["box"]
    rot = cube.get("rotation")
    if not rot:
        return list(zip(box[:3], box[3:]))
    k = "xyz".index(rot["axis"])
    angles = [0] * 3
    angles[k] = rot["angle"]
    axes = pose.rotation(angles)
    corners = []
    for v in product(*zip(box[:3], box[3:])):
        p = rot["origin"]
        q = pose.transform(axes, [a - b for a, b in zip(v, p)])
        if rot["rescale"]:
            q = [a if i == k else a / math.cos(math.radians(rot["angle"])) for i, a in enumerate(q)]
        corners.append(pose.add(p, q))
    return [(min(a), max(a)) for a in zip(*corners)]


def _times(clip, at):
    # Within one key interval smoothstep and linear are monotone in each coordinate.
    keys = sorted({row[0] for frames in clip["tracks"].values() for row in frames})
    times = {*keys}
    require(len(times) <= 512, f"{at}: simplify simultaneous tracks")
    for frames in clip["tracks"].values():
        for a, b in pairwise(frames):
            degrees = max(abs(x - y) for x, y in zip(a[4:], b[4:]))
            count = max(1, math.ceil(degrees / 4))
            times.update(a[0] + (b[0] - a[0]) * i / count for i in range(1, count))
            require(len(times) <= 512, f"{at}: motion sweep exceeds 512 subdivisions")
    return sorted(times)


def _union(bounds):
    return [min(b[i] for b in bounds) for i in range(3)] + [max(b[i] for b in bounds) for i in range(3, 6)]


def sweep(rig, part, cubes, at):
    action = rig["clips"][part["clip"]]
    times = _times(action, at)
    require(len(times) * len(cubes) <= 32768, f"{at}: simplify the motion or split it across blocks")
    samples = [
        {bone: pose.interpolate(frames, t, action["curve"]) for bone, frames in action["tracks"].items()}
        for t in times
    ]
    # Group by bone to avoid re-evaluating the same transform for every face.
    sweeps = []
    for name in part["bones"]:
        boxes = [_base_box(cube) for cube in cubes if cube["bone"] == name]
        if not boxes:
            continue
        extent = [(min(lo for lo, hi in coords), max(hi for lo, hi in coords)) for coords in zip(*boxes)]
        for start, end in pairwise(samples):
            bounds = extent
            bone = name
            while bone:
                data = rig["bones"][bone]
                if bone in start:
                    bounds = _rotate(bounds, data["pivot"], start[bone], end[bone])
                bone = data["parent"]
            sweeps.append([lo for lo, hi in bounds] + [hi for lo, hi in bounds])
    require(sweeps, f"{at}: no model cubes bound to this part")
    result = _union(sweeps)
    # A small tolerance allows for the deliberate overestimate around rotated outer edges.
    require(
        all(-17 <= n <= 33 for n in result),
        f"{at}: moving geometry reaches more than one adjacent cell: {[round(v, 2) for v in result]}",
    )
    return [
        math.floor(v * 10000 + 1e-8) / 10000 if i < 3 else math.ceil(v * 10000 - 1e-8) / 10000
        for i, v in enumerate(result)
    ]


def compile_motion(block, spec, cubes):
    key = block.key
    path = key + ".components.motion"
    require(block.cfg["layer"] != "translucent", f"{path}: L2 supports solid and cutout materials")
    skeleton = bones(spec, key)
    raw = spec["components"]["motion"]
    mapping(raw, path)
    multi = "parts" in raw
    if multi:
        mapping(raw, path, ("parts",))
        raw = mapping(raw["parts"], path + ".parts")
    else:
        raw = {"main": raw}
    require(1 <= len(raw) <= 16, f"{path}: define 1..16 parts")
    clips = {}
    for name, value in mapping(spec.get("clips"), key + ".clips").items():
        clips[name] = clip(value, key + ".clips." + identifier(name, "clip"), skeleton)
    parts = {}
    owners = {}
    slots = set()
    properties = {"facing": "placement", "waterlogged": "placement"}
    for component in ("switch", "cycle"):
        if component in block.components:
            properties[block.components[component]["property"]] = component
    if "consume" in block.components:
        properties["bites"] = "consume"
    for name, value in sorted(raw.items()):
        at = path + ".parts." + identifier(name, "part") if multi else path
        part = parts[name] = _part(value, at, clips, block, properties)
        for bone in clips[part["clip"]]["tracks"]:
            require(bone not in owners, f"{at}: bone {bone} already moves in another part")
            owners[bone] = name
        if "slot" in part:
            slot = part["slot"]
            require(slot not in slots, f"{at}: slot {slot} has two owners")
            slots.add(slot)
    require({p["clip"] for p in parts.values()} == clips.keys(), f"{path}: unassigned clip")
    for name, b in skeleton.items():
        parent = b["parent"]
        if parent in owners:
            require(
                owners.get(name, owners[parent]) == owners[parent],
                f"{path}: child {name} cannot move independently of {parent}",
            )
            owners[name] = owners[parent]
    for c in cubes:
        require(
            not c["bone"] or c["bone"] in owners,
            f"{key}: {c['id']} bound to missing or static bone {c['bone']}",
        )
    rig = {"bones": skeleton, "clips": clips, "parts": parts, "owners": owners}
    summary = []
    for name, part in parts.items():
        at = path + "." + name
        part["bones"] = [k for k in skeleton if owners.get(k) == name]
        group = [c for c in cubes if c["bone"] in part["bones"]]
        if "display" in part:
            socket = block.cfg["sockets"][part["display"]]
            require(socket.get("bone") in part["bones"], f"{at}: display socket must follow this part")
        part["models"] = {
            bone: f"{block.ns}:block/{key}/part_{bone}"
            for bone in part["bones"]
            if any(c["bone"] == bone for c in group)
        }
        part["sweep"] = sweep(rig, part, group, at)
        summary.append(
            {
                "name": name,
                "clip": part["clip"],
                "length": clips[part["clip"]]["length"],
                "trigger": part["trigger"],
                "mode": part["mode"],
                **({"collision": part["collision"]} if "collision" in part else {}),
                "bones": part["bones"],
                "sweep": part["sweep"],
                "cubes": len(group),
                "faces": sum(len(c["faces"]) for c in group),
            }
        )
    rig["summary"] = summary
    return rig


def check_links(block):
    rig = block.rig
    parts = rig["parts"]
    regions = block.cfg["regions"]
    seat = block.components.get("seat", {}).get("exit_motion")
    projectile = block.components.get("projectile", {}).get("part")
    needs = block.components.get("inventory", {}).get("requires")
    for name, part in parts.items():
        at = block.key + ".components.motion." + name
        require(
            (part["trigger"] == "exit") == (seat == name), f"{at}: link the exit trigger to seat.exit_motion"
        )
        require(part["trigger"] != "projectile" or projectile == name, f"{at}: missing projectile component")
        require(needs != name or part["mode"] == "toggle", f"{at}: inventory requires a toggle")
        if "slot" in part:
            require(
                any(r.get("part") == name and r["action"] == "take" for r in regions),
                f"{at}: add a take region",
            )
    for r in regions:
        if r["action"] == "motion":
            require(
                parts[r["part"]]["trigger"] == "use", f"{block.key}.regions.{r['name']}: use trigger required"
            )
        bone = r.get("bone")
        if bone:
            require(bone in rig["owners"], f"{block.key}.regions.{r['name']}: fixed region should omit bone")
            part = parts[rig["owners"][bone]]
            sweep(rig, part, [r], block.key + ".regions." + r["name"])
    for name, s in block.cfg["sockets"].items():
        if b := s.get("bone"):
            require(b in rig["owners"], f"{block.key}.sockets.{name}: static sockets should omit bone")
            sweep(
                rig,
                parts[rig["owners"][b]],
                [{"bone": b, "box": s["pos"] * 2}],
                block.key + ".sockets." + name,
            )
