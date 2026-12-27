"""Portable bone subtrees. Attaching a component never imports another entity's combat logic."""

from __future__ import annotations

import math
from copy import deepcopy
from pathlib import Path

from . import workspace
from .assets import slug
from .compiler import home, save_atomic
from .pose import interpolate
from .schema import encode, keys, require, revision, valid_name, validate


def extract(data, bone, *, single=False, boxes=None):
    validate(data)
    selected = set()
    items = []
    for node in data["bones"]:
        if node["name"] != bone and (
            single or boxes is not None or node["parent"] not in selected
        ):
            continue
        entry = deepcopy(node)
        if entry["name"] == bone:
            entry["parent"] = None
            if boxes is not None:
                require(
                    boxes and len(set(boxes)) == len(boxes),
                    "Choose unique cube indices",
                )
                require(
                    all(type(i) == int and 0 <= i < len(entry["boxes"]) for i in boxes),
                    "Unknown cube index",
                )
                entry["boxes"] = [entry["boxes"][i] for i in boxes]
        selected.add(entry["name"])
        items.append(entry)
    require(items, "Unknown bone " + bone)
    materials = {box["material"] for item in items for box in item["boxes"]}
    images = {
        box["mapping"]["skin"]
        for item in items
        for box in item["boxes"]
        if "mapping" in box
    }
    sockets = {
        k: v for k, v in data.get("sockets", {}).items() if v["bone"] in selected
    }
    regions = {
        k: v for k, v in data.get("volumes", {}).items() if v["socket"] in sockets
    }
    signals = {}
    clips = {}
    for key, clip in data["clips"].items():
        track = {k: v for k, v in clip["tracks"].items() if k in selected}
        events = [
            e
            for e in data.get("timelines", {}).get(key, [])
            if e["track"] != "combat"
            and (e.get("socket") in sockets or e.get("volume") in regions)
            and ("socket" not in e or e["socket"] in sockets)
            and ("volume" not in e or e["volume"] in regions)
        ]
        if track or events or any(r.get("clip") == key for r in regions.values()):
            clips[key] = {**clip, "tracks": track}
            if "drivers" in clip:
                clips[key]["drivers"] = {
                    k: v for k, v in clip["drivers"].items() if k in selected
                }
            if events:
                signals[key] = events
    return deepcopy(
        {
            "format": "entitystudio.part/1",
            "source": data["id"],
            "revision": revision(data),
            "root": bone,
            "bones": items,
            "clips": clips,
            "sockets": sockets,
            "volumes": regions,
            "signals": signals,
            "palette": {k: v for k, v in data["palette"].items() if k in materials},
            "skins": {k: v for k, v in data.get("skins", {}).items() if k in images},
        }
    )


def export(data, bone, *, out=None, **opts):
    part = extract(data, bone, **opts)
    dest = Path(
        out
        or home() / "out" / data["id"].split(":")[1] / "parts" / (bone + ".part.json")
    ).resolve()
    require(dest.name.endswith(".part.json"), "Use a *.part.json destination")
    require(
        not dest.is_relative_to((home() / "entities").resolve()),
        "Keep components outside entities/",
    )
    save_atomic(dest, encode(part))
    return {
        "file": str(dest),
        "root": bone,
        "revision": part["revision"],
        "bones": len(part["bones"]),
        "boxes": sum(len(b["boxes"]) for b in part["bones"]),
        "sockets": list(part["sockets"]),
        "volumes": list(part["volumes"]),
        "clips": list(part["clips"]),
    }


def attach(
    data,
    part,
    parent,
    *,
    prefix="",
    pivot=None,
    clip_map=None,
    new_clips=False,
    signals=False,
):
    """Map track times to destination durations. Retain names and report every collision rename."""
    keys(
        part,
        "format source revision root bones clips sockets volumes signals palette skins",
        "part",
    )
    require(part["format"] == "entitystudio.part/1", "Unknown part format")
    if prefix:
        valid_name(prefix, "prefix")
    require(
        part["bones"] and part["root"] == part["bones"][0]["name"], "Bad subtree root"
    )
    dest = deepcopy(data)
    nodes = {b["name"] for b in dest["bones"]}
    require(parent is None or parent in nodes, "Unknown destination parent")
    maps = {}
    dropped = []

    def unique(key, used):
        valid_name(key, "part ID")
        return slug(prefix + key, used)

    for storage in ("palette", "skins"):
        renames = maps[storage] = {}
        for k, item in part[storage].items():
            pool = dest.setdefault(storage, {})
            if k in pool and pool[k] == item:
                renames[k] = k
            else:
                name = unique(k, pool)
                pool[name] = deepcopy(item)
                renames[k] = name
    bones = maps["bones"] = {}
    for i, bone in enumerate(part["bones"]):
        current = deepcopy(bone)
        original = current["name"]
        require(original not in bones, "Duplicate bone in part")
        if i == 0:
            require(current["parent"] is None, "Part root must have no parent")
            current["parent"] = parent
            if pivot is not None:
                current["pivot"] = list(pivot)
        else:
            current["parent"] = bones[current["parent"]]
        current["name"] = bones[original] = unique(original, nodes)
        nodes.add(current["name"])
        for box in current["boxes"]:
            box["material"] = maps["palette"][box["material"]]
            if "mapping" in box:
                mapping = box["mapping"]
                mapping["skin"] = maps["skins"][mapping["skin"]]
        dest["bones"].append(current)
    sockets = maps["sockets"] = {}
    for k, s in part["sockets"].items():
        target = dest.setdefault("sockets", {})
        name = sockets[k] = unique(k, target)
        target[name] = {**s, "bone": bones[s["bone"]]}
    animations = maps["clips"] = {}
    require(
        not clip_map or clip_map.keys() <= part["clips"].keys(),
        "Unknown component clip",
    )
    for k, fragment in part["clips"].items():
        name = (clip_map or {}).get(k, k)
        if name not in dest["clips"]:
            if not new_clips or not fragment["tracks"]:
                dropped.append("clip " + k)
                continue
            valid_name(name, "destination clip")
            dest["clips"][name] = {**fragment, "tracks": {}}
            dest["clips"][name].pop("drivers", None)
        require(name not in animations.values(), "Conflicting clip mapping")
        animations[k] = name
        clip = dest["clips"][name]
        duration = clip["length"]
        for original, frames in fragment["tracks"].items():
            if (duration, clip.get("curve", "smoothstep"), clip["loop"]) == (
                fragment["length"],
                fragment.get("curve", "smoothstep"),
                fragment["loop"],
            ):
                rows = deepcopy(frames)
            else:
                rows = [
                    [
                        t,
                        *[
                            round(v, 7)
                            for v in interpolate(
                                frames,
                                t * fragment["length"] / duration,
                                fragment.get("curve"),
                            )
                        ],
                    ]
                    for t in range(duration + 1)
                ]
                if clip["loop"]:
                    rows[-1][1:] = rows[0][1:]
            clip["tracks"][bones[original]] = rows
            if original in fragment.get("drivers", {}):
                drivers = deepcopy(fragment["drivers"][original])
                for program in drivers:
                    w = program["weights"]
                    if len(w) > 1 and duration != fragment["length"]:
                        program["weights"] = [
                            w[round(t * fragment["length"] / duration)]
                            for t in range(duration + 1)
                        ]
                clip.setdefault("drivers", {})[bones[original]] = drivers

    def retime(k, t):
        return math.floor(
            t * dest["clips"][animations[k]]["length"] / part["clips"][k]["length"]
            + 0.5
        )

    volumes = maps["volumes"] = {}
    for k, v in part["volumes"].items():
        move = v.get("clip")
        if move and move not in animations:
            dropped.append("volume " + k)
            continue
        target = dest.setdefault("volumes", {})
        name = volumes[k] = unique(k, target)
        target[name] = {**v, "socket": sockets[v["socket"]]}
        if move:
            target[name]["clip"] = animations[move]
            for field in ("start", "end"):
                if field in v:
                    target[name][field] = retime(move, v[field])
    if signals:
        from .timeline import normalized

        dest["timelines"] = normalized(dest)
        for k, items in part["signals"].items():
            if k not in animations:
                continue
            target = dest["timelines"].setdefault(animations[k], [])
            for cue in items:
                require(
                    cue["track"] != "combat", "Component events cannot control combat"
                )
                entry = {
                    **cue,
                    "tick": retime(k, cue["tick"]),
                    "id": unique(cue["id"], {e["id"] for e in target}),
                }
                if "socket" in cue:
                    entry["socket"] = sockets[cue["socket"]]
                if "volume" in cue:
                    entry["volume"] = volumes[cue["volume"]]
                target.append(entry)
            target.sort(key=lambda item: item["tick"])
    validate(dest)
    return dest, {"mapping": maps, "skipped": dropped}


def insert(key, expected, part, parent, **opts):
    report = {}

    def update(data, _):
        changed, info = attach(data, part, parent, **opts)
        report.update(info)
        return changed

    return {**workspace.update(key, expected, update), **report}
