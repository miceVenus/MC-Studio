"""Operations for agents. Edits are source-only and require the last observed revision."""

from __future__ import annotations

import itertools
import json
import re
from contextlib import contextmanager

from .author import Rig, arc, document, frame, material
from .compiler import compile_one, home, save_atomic
from .pose import bounds, interpolate
from .schema import number, read, require, revision, valid_name, validate


def path_for(name):
    key = name.removeprefix("entitystudio:")
    valid_name(key, "entity")
    require(
        key.upper()
        not in {
            "CON",
            "AUX",
            "PRN",
            "NUL",
            *[f"{p}{n}" for p in ("COM", "LPT") for n in range(1, 10)],
        },
        "Invalid filename",
    )
    path = home() / "entities" / (key + ".json")
    require(
        not path.is_symlink() and path.resolve().is_relative_to(home()),
        "Invalid source path",
    )
    return path


def source(name):
    path = path_for(name)
    data = read(path)
    validate(data)
    require(data["id"] == "entitystudio:" + path.stem, "Filename must match ID")
    return data


def catalog():
    return [
        validate(source(f.stem)) for f in sorted((home() / "entities").glob("*.json"))
    ]


def skeleton(data, bone=None):
    hierarchy = []
    paths = {}
    for i, node in enumerate(data["bones"]):
        name = node["name"]
        paths[name] = [*paths.get(node["parent"], []), name]
        if bone and bone not in paths[name]:
            continue
        hierarchy.append(
            {
                "name": name,
                "index": i,
                "parent": node["parent"],
                "path": paths[name],
                "pivot": node["pivot"],
                "rotate": node["rotate"],
                "boxes": len(node["boxes"]),
                "sockets": [
                    n for n, v in data.get("sockets", {}).items() if v["bone"] == name
                ],
                "animations": [
                    n for n, v in data["clips"].items() if name in v["tracks"]
                ],
            }
        )
    require(hierarchy, "No matching bones")
    return {"id": data["id"], "revision": revision(data), "bones": hierarchy}


def starter(key):
    """A small, neutral test rig. No biome, altar or loot entries until explicitly requested."""
    rig = Rig(
        "entitystudio:" + key,
        {"zh_cn": key, "en_us": key.title().replace("_", " ")},
        {
            "width": 1.25,
            "height": 1.65,
            "eye": 1.1,
            "health": 24,
            "armor": 2,
            "speed": 0.22,
            "range": 18,
            "knockback": 0.1,
            "xp": 2,
        },
        {"temper": "retaliate", "wander": True, "look": True},
        {
            "clip": "strike",
            "hit": 12,
            "cooldown": 35,
            "radius": 1.25,
            "reach": 2.2,
            "vertical": 1.8,
            "damage": 4,
            "knockback": 0.3,
            "lineOfSight": True,
        },
        {
            "biomes": [],
            "surface": ["minecraft:stone"],
            "from": 0,
            "to": 23999,
            "weight": 1,
            "minimum": 1,
            "maximum": 1,
            "altar": None,
        },
        [],
        {
            "body": material("#436576", "shell"),
            "gold": material("#ea9746", "metal"),
            "core": material("#96ffe4", "gem", 0.7),
            "dark": material("#172841", "shell"),
        },
    )
    rig.bone("core", pivot=[0, 14, 0]).box("body", [0, 0, 0], [16, 14, 13]).box(
        "gold", [0, 6, 0], [17, 3, 14]
    )
    rig.bone("visor", "core", [0, 0, 6]).box("dark", [0, 1, 0], [14, 7, 3]).box(
        "core", [0, 1, 1.5], [10, 3, 2]
    )
    idle = rig.clip("idle", 36, True)
    idle["core"] = [frame(0), frame(18, [0, 0.55, 0]), frame(36)]
    walk = rig.clip("walk", 20, True)
    strike = rig.clip("strike", 26)
    strike["core"] = [arc(0), arc(9, -14), arc(12, 26), arc(16, 18), arc(26)]
    for sign, suffix in ((1, "a"), (-1, "b")):
        leg = "foot_" + suffix
        arm = "fist_" + suffix
        rig.bone(leg, "core", [sign * 5, -6, 0]).box("dark", [0, -4, 0], [6, 8, 8])
        rig.bone(arm, "core", [sign * 9, 1, 0]).box(
            "gold", [sign * 1, -2, 3], [4, 7, 7]
        )
        walk[leg] = [
            arc(t, sign * a) for t, a in [(0, 0), (5, -27), (10, 0), (15, 27), (20, 0)]
        ]
        walk[arm] = [
            arc(t, -sign * a * 0.4)
            for t, a in [(0, 0), (5, -27), (10, 0), (15, 27), (20, 0)]
        ]
        strike[arm] = [arc(0), arc(9, -85), arc(12, 38), arc(18, 30), arc(26)]
    return rig.source


@contextmanager
def editing(path):
    directory = home() / ".local" / "revisions" / path.stem
    directory.mkdir(parents=True, exist_ok=True)
    lock = directory / "editing.lock"
    try:
        handle = lock.open("x")
    except FileExistsError as err:
        raise ValueError(f"Concurrent edit or stale lock {lock}") from err
    try:
        yield directory
    finally:
        handle.close()
        lock.unlink(missing_ok=True)


def create(name, base=None, zh=None, en=None, boss=False):
    path = path_for(name)
    with editing(path):
        require(not path.exists(), "Source already exists")
        data = source(base) if base else starter(path.stem)
        data["id"] = "entitystudio:" + path.stem
        data["name"] = {
            "zh_cn": zh or path.stem,
            "en_us": en or path.stem.title().replace("_", " "),
        }
        # A variant never silently competes with its parent's spawn recipe.
        data["spawn"].update(biomes=[], altar=None)
        if data.get("boss") and data["boss"]["activation"] == "altar":
            data["boss"]["activation"] = "manual"
        if boss:
            a = data["attack"]
            data["boss"] = {
                "activation": "always",
                "threshold": 0.5,
                "rage": {
                    "hit": max(1, round(a["hit"] * 0.75)),
                    "recovery": max(1, data["clips"][a["clip"]]["length"] - a["hit"]),
                    "cooldown": round(a["cooldown"] * 0.7),
                    "damage": min(2048, a["damage"] * 1.25),
                    "radius": min(12, a["radius"] * 1.2),
                },
            }
        info = compile_one(data)[0]
        save_atomic(path, document(data))
    return {"file": str(path), **info}


def update(name, expected, edit):
    path = path_for(name)
    with editing(path) as revisions:
        data = source(name)
        old = revision(data)
        require(old == expected, "Stale revision, current = " + old)
        previous = path.read_bytes()
        changed = edit(data, revisions)
        require(
            changed["id"] == "entitystudio:" + path.stem,
            "Use new to create a different ID",
        )
        info = compile_one(changed)[0]
        validate(changed)
        require(revision(read(path)) == old, "Source changed outside EntityStudio")
        if info["revision"] != old:
            save_atomic(revisions / (old + ".json"), previous)
            save_atomic(path, document(changed))
    return {"file": str(path), "previous": old, **info}


def patch(name, expected, values):
    def change(data, _):
        for assignment in values:
            key, eq, raw = assignment.partition("=")
            require(eq and key, "Use path=value")
            parts = key.split(".")
            obj = data
            for p in parts[:-1]:
                obj = obj[int(p)] if isinstance(obj, list) and p.isdecimal() else obj[p]
            last = parts[-1]
            if isinstance(obj, list):
                require(last.isdecimal() and int(last) < len(obj), "Unknown list index")
                last = int(last)
            else:
                require(last in obj, "Unknown path " + key)
            try:
                obj[last] = json.loads(raw)
            except json.JSONDecodeError:
                obj[last] = raw
        return data

    return update(name, expected, change)


def retime(name, expected, hit, duration):
    """Preserve the contact pose by resampling the windup and recovery independently."""
    number(hit, 1, 200, "hit", integer=True)
    number(duration, hit + 1, 255, "duration", integer=True)

    def change(data, _):
        attack = data["attack"]
        prev = attack["hit"]
        clip = data["clips"][attack["clip"]]
        old = clip["length"]
        for bone, frames in list(clip["tracks"].items()):
            track = []
            for t in range(duration + 1):
                source = (
                    t * prev / hit
                    if t <= hit
                    else prev + (t - hit) * (old - prev) / (duration - hit)
                )
                track.append(
                    [
                        t,
                        *[
                            round(v, 6)
                            for v in interpolate(frames, source, clip.get("curve"))
                        ],
                    ]
                )
            clip["tracks"][bone] = track
        for drivers in clip.get("drivers", {}).values():
            for entry in drivers:
                weights = entry["weights"]
                if len(weights) > 1:
                    entry["weights"] = [
                        weights[
                            round(
                                t * prev / hit
                                if t <= hit
                                else prev + (t - hit) * (old - prev) / (duration - hit)
                            )
                        ]
                        for t in range(duration + 1)
                    ]
        attack["hit"] = hit
        from .timeline import warp_bindings

        warp_bindings(data, attack["clip"], prev, old, hit, duration)
        clip["length"] = duration
        return data

    return update(name, expected, change)


def restore(name, expected, old):
    require(re.fullmatch("[a-f0-9]{64}", old), "Invalid revision")

    def rollback(_, revisions):
        data = read(revisions / (old + ".json"))
        require(revision(data) == old, "Revision contents changed")
        return data

    return update(name, expected, rollback)


def inspect_pose(data, clip, t):
    bones = bounds(data, clip, t)
    combined = [(min if i < 3 else max)(x[i] for x in bones.values()) for i in range(6)]
    return {
        "clip": clip,
        "tick": t,
        "boundsPx": combined,
        "boundsBlocks": [round(v / 16, 5) for v in combined],
        "bones": bones,
    }


def lint(data):
    info = compile_one(data)[0]
    warnings = []
    for bone in data["bones"]:
        for (i, a), (j, b) in itertools.combinations(enumerate(bone["boxes"]), 2):
            axes = []
            for k in range(3):
                delta = abs(a["center"][k] - b["center"][k])
                if delta >= (a["size"][k] + b["size"][k]) / 2:
                    break
                if abs(delta - abs(a["size"][k] - b["size"][k]) / 2) < 1e-4:
                    axes.append("xyz"[k])
            else:
                if axes:
                    warnings.append(
                        {
                            "kind": "coplanar",
                            "bone": bone["name"],
                            "indices": [i, j],
                            "axes": axes,
                        }
                    )
    hit = data["attack"]["hit"]
    for name, clip in data["clips"].items():
        ticks = {0, clip["length"] // 2, clip["length"]}
        if name == data["attack"]["clip"]:
            ticks.add(hit)
        for t in sorted(ticks):
            y = inspect_pose(data, name, t)["boundsPx"][1]
            if y < -0.5:
                warnings.append(
                    {"kind": "below_floor", "clip": name, "tick": t, "pixels": y}
                )
    info.update(warnings=warnings)
    return info
