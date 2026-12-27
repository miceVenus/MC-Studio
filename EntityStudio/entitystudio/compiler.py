"""Build complete, deterministic resource trees. Preserve hand-edited sources."""

from __future__ import annotations

import hashlib
import io
import json
import os
import tempfile
import time
from copy import deepcopy
from pathlib import Path

from .atlas import pack
from .schema import encode, read, require, validate
from .timeline import normalized, schedule


def contract(data):
    """Portable declarations. All engine-specific code remains outside this envelope."""
    from .schema import revision

    result = {
        "format": "entitystudio.timeline/1",
        "entity": data["id"],
        "revision": revision(data),
        "units": {
            "clock": "tick",
            "ticksPerSecond": 20,
            "pixelsPerBlock": 16,
            "angles": "degrees",
            "forward": "+Z",
            "up": "+Y",
            "rotationOrder": "Rz*Ry*Rx",
            "anchor": "feet",
            "velocity": "blocks/tick",
            "yaw": "Minecraft body yaw",
        },
        "attack": data["attack"],
        "boss": data.get("boss"),
        "body": data["body"],
        "resolution": {
            "authority": "server",
            "order": "list",
            "defaultPoint": "target_feet",
            "defaultRegion": "locked_horizontal_circle_with_vertical_limit",
            "boundPoint": "target_aabb_center",
            "sweep": "union_of_capsules_in_current_root_frame",
            "interval": "inclusive",
            "knockback": "extra_impulse_to_successfully_damaged_targets",
        },
        "sockets": data.get("sockets", {}),
        "volumes": data.get("volumes", {}),
        "clips": {k: schedule(data, k) for k in data["clips"]},
    }
    if data.get("boss"):
        result["stage2"] = schedule(data, data["attack"]["clip"], stage=2)
    return result


def home():
    return Path(
        os.getenv("ENTITYSTUDIO_HOME", Path(__file__).resolve().parents[1])
    ).resolve()


def png(image):
    blob = io.BytesIO()
    image.save(blob, format="PNG")
    return blob.getvalue()


def compile_one(data, *, performance=None, groups=None, graph=None):
    info = validate(data)
    runtime = deepcopy(data)
    runtime["timelines"] = normalized(data)
    runtime.setdefault("sockets", {})
    runtime.setdefault("volumes", {})
    base, light = pack(runtime)
    if performance is not None:
        from .performance import prepare

        info["performance"] = prepare(runtime, base, light, performance, groups, graph)
    runtime.pop("imported", None)
    runtime.pop("skins", None)
    for bone in runtime["bones"]:
        for cube in bone["boxes"]:
            cube.pop("mapping", None)
    short = data["id"].split(":")[1]
    info.update(atlas=base.width, texture=short)
    runtime["revision"] = info["revision"]
    sp = data["spawn"]
    files = {
        f"entitystudio/catalog/{short}.json": encode(runtime),
        f"data/entitystudio/timelines/{short}.json": encode(contract(data)),
        f"assets/entitystudio/textures/entity/{short}.png": png(base),
        f"assets/entitystudio/textures/entity/{short}_glow.png": png(light),
    }
    if sp["biomes"]:
        files[f"data/entitystudio/neoforge/biome_modifier/{short}.json"] = encode(
            {
                "type": "neoforge:add_spawns",
                "biomes": sp["biomes"],
                "spawners": [
                    {
                        "type": data["id"],
                        "weight": sp["weight"],
                        "minCount": sp["minimum"],
                        "maxCount": sp["maximum"],
                    }
                ],
            }
        )
    pools = []
    for item in data["loot"]:
        count = {"type": "minecraft:uniform", "min": item["min"], "max": item["max"]}
        entry = {
            "type": "minecraft:item",
            "name": item["item"],
            "functions": [{"function": "minecraft:set_count", "count": count}],
        }
        pools.append({"rolls": 1, "entries": [entry]})
    files[f"data/entitystudio/loot_table/entities/{short}.json"] = encode(
        {"type": "minecraft:entity", "pools": pools}
    )
    return info, runtime, files


def publish_atomic(src, dest, *, replace=True):
    """Windows may briefly lock a freshly closed artifact. Never fall back to a partial copy."""
    operation = os.replace if replace else os.rename
    for delay in (0.025, 0.05, 0.1, 0.2, 0.4, 0.8, 1, 1, 1, 1, 1, 1, None):
        try:
            operation(src, dest)
            return
        except PermissionError as exc:
            if delay is None or getattr(exc, "winerror", None) not in (5, 32, 33):
                raise
            time.sleep(delay)


def save_atomic(path, blob):
    path.parent.mkdir(parents=True, exist_ok=True)
    if (
        path.suffix == ".zip"
        and path.is_file()
        and not path.is_symlink()
        and path.stat().st_size == len(blob)
        and path.read_bytes() == blob
    ):
        return
    with tempfile.NamedTemporaryFile(
        dir=path.parent,
        suffix=".zip" if path.suffix == ".zip" else ".tmp",
        delete=False,
    ) as f:
        f.write(blob)
    try:
        publish_atomic(f.name, path)
    finally:
        Path(f.name).unlink(missing_ok=True)


def compile_all():
    files = {}
    reports = []
    translations = {"zh_cn": {}, "en_us": {}}
    names = set()
    altar = set()
    for src in sorted((home() / "entities").glob("*.json")):
        info, runtime, part = compile_one(read(src), performance=False)
        short = info["texture"]
        require(short == src.stem, "Source file must use the ID path as filename")
        require(short not in names, "Duplicate creature " + short)
        names.add(short)
        if (recipe := runtime["spawn"]["altar"]) is not None:
            key = (recipe["center"], recipe["arms"], recipe["offer"])
            require(key not in altar, f"Conflicting altar recipe on {short}")
            altar.add(key)
        files.update(part)
        for locale, d in translations.items():
            d["entity.entitystudio." + short] = runtime["name"][locale]
        reports.append(info)
    require(names, "No entity sources in entities/")
    for language, labels in translations.items():
        files[f"assets/entitystudio/lang/{language}.json"] = encode(labels)
    files["entitystudio/creatures.json"] = encode(sorted(names))
    dest = home() / "runtime/build/generated/entitystudio"
    manifest = dest.parent / "entitystudio-manifest.json"
    require(
        not dest.is_symlink() and dest.resolve().is_relative_to(home()),
        "Invalid resource destination",
    )
    prior = read(manifest) if manifest.is_file() else {}
    for name in files.keys() | prior.keys():
        p = dest / name
        require(
            not p.is_symlink() and p.resolve().is_relative_to(dest.resolve()),
            "Resource path escapes build",
        )
        if p.is_file():
            require(
                hashlib.sha256(p.read_bytes()).hexdigest() == prior.get(name),
                "Edited generated file " + name,
            )
    for name, body in files.items():
        save_atomic(dest / name, body)
    for old in prior.keys() - files.keys():
        (dest / old).unlink(missing_ok=True)
    save_atomic(
        manifest, encode({n: hashlib.sha256(b).hexdigest() for n, b in files.items()})
    )
    return {"entities": reports, "resources": str(dest), "outputs": len(files)}


if __name__ == "__main__":
    print(json.dumps(compile_all(), ensure_ascii=True))
