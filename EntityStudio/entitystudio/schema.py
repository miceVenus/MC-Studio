"""The portable source format. Local pivots, 16 pixels per block, +Y up and +Z forward."""

from __future__ import annotations

import hashlib
import json
import math
import re
from pathlib import Path

ID = r"[a-z][a-z0-9_]{0,47}"
RESOURCE = r"[a-z0-9_]+:[a-z0-9_]+(?:/[a-z0-9_]+)*"
PATTERNS = ("solid", "shell", "gem", "metal", "bone", "stripe", "eye")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def keys(data, allowed, field):
    require(isinstance(data, dict), f"{field} must be an object")
    missing = set(allowed.split()) - data.keys()
    extra = data.keys() - set(allowed.split())
    require(
        not missing and not extra,
        f"{field} missing={sorted(missing)} unknown={sorted(extra)}",
    )


def number(n, low, high, field, *, integer=False):
    require(
        type(n) in ((int,) if integer else (float, int))
        and low <= n <= high
        and math.isfinite(n),
        f"{field} expected {'integer' if integer else 'number'} in [{low}, {high}]",
    )


def vec(v, name, *, size=False):
    require(isinstance(v, list) and len(v) == 3, f"{name} expects [x,y,z]")
    for n in v:
        number(n, 1 if size else -256, 128 if size else 256, name, integer=size)


def valid_name(value, field, pattern=ID):
    require(
        isinstance(value, str) and re.fullmatch(pattern, value),
        f"{field} invalid ID {value!r}",
    )


def unique(pairs):
    data = {}
    for key, value in pairs:
        require(key not in data, "Duplicate JSON key: " + key)
        data[key] = value
    return data


def read(path):
    path = Path(path)
    require(path.stat().st_size <= 32 * 1024 * 1024, "Source exceeds 32 MiB")
    return json.loads(path.read_bytes(), object_pairs_hook=unique)


def encode(data):
    return (
        json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        + "\n"
    ).encode()


def revision(data):
    return hashlib.sha256(encode(data)).hexdigest()


def validate(data):
    fields = "format id name body behavior attack spawn loot palette bones clips"
    optional = ("boss", "timelines", "sockets", "volumes", "skins", "imported")
    keys(
        data,
        fields
        + " "
        + " ".join(k for k in optional if isinstance(data, dict) and k in data),
        "source",
    )
    require(data["format"] == "entitystudio/1", "Unknown format")
    valid_name(data["id"], "entity", "entitystudio:" + ID)
    keys(data["name"], "zh_cn en_us", "name")
    for label in data["name"].values():
        require(
            isinstance(label, str) and 0 < len(label.strip()) <= 80,
            "Invalid display name",
        )
    b = data["body"]
    keys(b, "width height eye health armor speed range knockback xp", "body")
    for k, low, high in (
        ("width", 0.1, 12),
        ("height", 0.1, 16),
        ("eye", 0.05, 16),
        ("health", 1, 1024),
        ("armor", 0, 30),
        ("speed", 0.01, 1),
        ("range", 2, 128),
        ("knockback", 0, 1),
        ("xp", 0, 1000),
    ):
        number(b[k], low, high, "body." + k, integer=k == "xp")
    require(b["eye"] <= b["height"], "Eye above hitbox")
    ai = data["behavior"]
    keys(ai, "temper wander look", "behavior")
    require(ai["temper"] in ("passive", "retaliate", "hostile"), "Invalid temperament")
    require(
        type(ai["wander"]) == bool and type(ai["look"]) == bool, "Expected AI switches"
    )
    a = data["attack"]
    keys(
        a,
        "clip hit cooldown radius reach vertical damage knockback lineOfSight",
        "attack",
    )
    for k, lo, hi in (
        ("hit", 1, 200),
        ("cooldown", 0, 1200),
        ("radius", 0.1, 12),
        ("reach", 0.5, 16),
        ("vertical", 0.1, 12),
        ("damage", 0, 2048),
        ("knockback", 0, 4),
    ):
        number(a[k], lo, hi, "attack." + k, integer=k in ("hit", "cooldown"))
    require(type(a["lineOfSight"]) == bool, "lineOfSight must be boolean")
    if (boss := data.get("boss")) is not None:
        keys(boss, "activation threshold rage", "boss")
        require(
            boss["activation"] in ("altar", "always", "manual"),
            "Unknown boss activation",
        )
        number(boss["threshold"], 0.01, 0.99, "boss.threshold")
        tune = boss["rage"]
        keys(tune, "hit recovery cooldown damage radius", "boss.rage")
        for k, lo, hi in (
            ("hit", 1, 200),
            ("recovery", 1, 1200),
            ("cooldown", 0, 1200),
            ("damage", 0, 2048),
            ("radius", 0.1, 12),
        ):
            number(
                tune[k],
                lo,
                hi,
                "boss.rage." + k,
                integer=k in ("hit", "recovery", "cooldown"),
            )
    sp = data["spawn"]
    keys(sp, "biomes surface from to weight minimum maximum altar", "spawn")
    require(
        not boss or boss["activation"] != "altar" or sp["altar"] is not None,
        "Altar boss needs a recipe",
    )
    for k in ("biomes", "surface"):
        require(
            isinstance(sp[k], list)
            and len(sp[k]) <= 256
            and len(set(sp[k])) == len(sp[k]),
            "Invalid list " + k,
        )
        for item in sp[k]:
            valid_name(item, "spawn." + k, RESOURCE)
    require(sp["surface"], "Define at least one spawn surface")
    for k in ("from", "to", "weight", "minimum", "maximum"):
        number(
            sp[k],
            0 if k in ("from", "to") else 1,
            23999 if k in ("from", "to") else 1000 if k == "weight" else 32,
            "spawn." + k,
            integer=True,
        )
    require(sp["minimum"] <= sp["maximum"], "Inverted spawn group range")
    if sp["altar"] is not None:
        keys(sp["altar"], "center arms offer", "altar")
        for k, item in sp["altar"].items():
            valid_name(item, "altar." + k, RESOURCE)
    require(isinstance(data["loot"], list) and len(data["loot"]) <= 32, "Invalid loot")
    for item in data["loot"]:
        keys(item, "item min max", "loot")
        valid_name(item["item"], "drop", RESOURCE)
        number(item["min"], 0, 64, "drop min", integer=True)
        number(item["max"], item["min"], 64, "drop max", integer=True)
    require(
        isinstance(data["palette"], dict) and 0 < len(data["palette"]) <= 256,
        "Invalid palette",
    )
    for material, entry in data["palette"].items():
        valid_name(material, "material")
        keys(entry, "color pattern glow", "palette." + material)
        valid_name(entry["color"], "color", r"#[a-fA-F0-9]{6}")
        number(entry["glow"], 0, 1, "glow")
        require(
            entry["pattern"] in PATTERNS, "Unknown pattern " + str(entry["pattern"])
        )
    from .skins import validate_mapping, validate_skins

    validate_skins(data.get("skins", {}))
    if "imported" in data:
        require(
            isinstance(data["imported"], dict)
            and data["imported"].get("kind")
            in ("geckolib", "java", "class", "entitystudio"),
            "Invalid import record",
        )
    depth = {}
    count = 0
    require(
        isinstance(data["bones"], list) and 1 <= len(data["bones"]) <= 256,
        "Expected 1..256 bones",
    )
    for bone in data["bones"]:
        keys(bone, "name parent pivot rotate boxes", "bone")
        n = bone["name"]
        valid_name(n, "bone")
        require(n not in depth, "Duplicate bone " + n)
        p = bone["parent"]
        require(p is None or p in depth, "Parent must precede bone " + n)
        depth[n] = 1 + depth.get(p, 0)
        require(depth[n] <= 24, "Bone tree too deep at " + n)
        vec(bone["pivot"], n + ".pivot")
        vec(bone["rotate"], n + ".rotate")
        require(isinstance(bone["boxes"], list), "Invalid boxes")
        for cube in bone["boxes"]:
            count += 1
            keys(
                cube,
                "center size material" + (" mapping" if "mapping" in cube else ""),
                n + ".box",
            )
            vec(cube["center"], n + ".center")
            if "mapping" in cube:
                validate_mapping(cube["mapping"], data.get("skins", {}))
                vec(cube["size"], n + ".size")
                require(
                    min(cube["size"]) >= 0 and sum(k > 0 for k in cube["size"]) >= 2,
                    "Invalid textured cube",
                )
            else:
                vec(cube["size"], n + ".size", size=True)
            require(cube["material"] in data["palette"], "Unknown material on " + n)
    require(0 < count <= 2048, "Expected 1..2048 cuboids")
    clips = data["clips"]
    require(
        isinstance(clips, dict) and {"idle", "walk", a["clip"]} <= clips.keys(),
        "Missing idle, walk or attack clip",
    )
    require(len(clips) <= 128, "Too many clips")
    for n, c in clips.items():
        valid_name(n, "clip")
        keys(
            c,
            "length loop tracks"
            + (" curve" if "curve" in c else "")
            + (" drivers" if "drivers" in c else ""),
            "clip " + n,
        )
        require(
            c.get("curve", "smoothstep") in ("smoothstep", "linear"),
            "Unknown interpolation",
        )
        number(c["length"], 2, 1200, n + ".length", integer=True)
        require(
            type(c["loop"]) == bool and isinstance(c["tracks"], dict) and c["tracks"],
            "Invalid clip " + n,
        )
        if "drivers" in c:
            from .molang import validate_drivers

            validate_drivers(c)
        for name, track in c["tracks"].items():
            require(name in depth, "Unknown animated bone " + name)
            require(
                isinstance(track, list) and 1 <= len(track) <= 1201,
                "Invalid track " + name,
            )
            prev = -1
            for frame in track:
                require(
                    isinstance(frame, list)
                    and len(frame) in (7, 10)
                    and len(frame) == len(track[0]),
                    "Frame expects tick + translation + rotation + optional scale",
                )
                number(frame[0], prev + 1, c["length"], "tick of " + name, integer=True)
                for v in frame[1:7]:
                    number(v, -36000, 36000, name)
                for v in frame[7:]:
                    number(v, 0.0001, 32, name + " scale")
                prev = frame[0]
            if c["loop"]:
                require(
                    track[0][0] == 0
                    and prev == c["length"]
                    and track[0][1:] == track[-1][1:],
                    "Open loop " + name,
                )
    clip = clips[a["clip"]]
    require(
        not clip["loop"] and a["hit"] < clip["length"],
        "Hit must precede end of a non-looping action",
    )
    from .timeline import validate_bindings

    validate_bindings(data, depth)
    return {
        "id": data["id"],
        "revision": revision(data),
        "bones": len(depth),
        "boxes": count,
        "sockets": len(data.get("sockets", {})),
        "volumes": len(data.get("volumes", {})),
        "materials": len(data["palette"]),
        "animations": list(clips),
        "impact": a["hit"],
        "duration": clip["length"],
    }
