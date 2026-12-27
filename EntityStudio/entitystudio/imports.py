"""Import models with provenance, create an isolated entity, and append new GeckoLib clips."""

from __future__ import annotations

import base64
import copy
import hashlib
import io
import zipfile
from pathlib import Path, PurePosixPath

from . import gecko, workspace
from .assets import Assets, kind, safe
from .author import document, material
from .compiler import compile_one, home, save_atomic
from .schema import encode, require, validate
from .skins import image


def _b64(body):
    return base64.b64encode(body).decode("ascii")


def _hash(body):
    return hashlib.sha256(body).hexdigest()


def _remember(imported, role, name, body, *, raw=True):
    record = {"path": name, "sha256": _hash(body)}
    if raw:
        record["body"] = _b64(body)
    imported["files"][role] = record


def _fixed(root, length, loop):
    return {
        "length": length,
        "loop": loop,
        "tracks": {root: [[0, 0, 0, 0, 0, 0, 0], [length, 0, 0, 0, 0, 0, 0]]},
    }


def _new(key, bones, clips, sockets, signals):
    data = workspace.starter(key)
    data.update(
        bones=bones,
        clips=clips,
        sockets=sockets,
        volumes={},
        timelines=signals,
        palette={"native": material("#ffffff")},
    )
    first = bones[0]["name"]
    for name in ("idle", "walk"):
        clips.setdefault(name, _fixed(first, 20, True))
    # No inferred AI, attacks, drops, or world registration rules from a foreign mod.
    data.update(behavior={"temper": "passive", "look": False, "wander": False})
    attack = "strike"
    while attack in clips:
        attack = "studio_" + attack
    clips[attack] = _fixed(first, 24, False)
    data["attack"].update(clip=attack, hit=12, damage=0, knockback=0)
    from .pose import bounds

    rest = list(bounds(data).values())
    require(rest, "No renderable model parts")
    height = max(0.1, min(16, max(b[4] for b in rest) / 16))
    width = max(0.1, min(12, max(abs(b[i]) for b in rest for i in (0, 2, 3, 5)) / 8))
    data["body"].update(
        width=round(width, 4), height=round(height, 4), eye=round(height * 0.85, 4)
    )
    return data


def _catalog(body, key):
    data = gecko.obj(body)
    require(data["format"] == "entitystudio/1", "Unknown catalog version")
    data.pop("revision", None)
    data.pop("visual", None)
    side = data.pop("atlas")
    data["id"] = "entitystudio:" + key
    data["spawn"].update(altar=None, biomes=[])
    if (data.get("boss") or {}).get("activation") == "altar":
        data["boss"]["activation"] = "manual"
    for bone in data["bones"]:
        for cube in bone["boxes"]:
            uv = cube.pop("uv")
            size = cube.pop("uvSize", cube["size"])
            cube["mapping"] = {"skin": "native", "faces": gecko.box_faces(uv, size)}
    return data, (side, side)


def load(
    path,
    key,
    *,
    model=None,
    texture=None,
    glow=None,
    animation=None,
    geometry=None,
    method=None,
    strict=False,
):
    key = workspace.path_for(key).stem
    with Assets(path) as source:
        selected = source.model(model)
        fmt = kind(selected)
        body = source.read(selected)
        notes = []
        imported = {
            "kind": fmt,
            "files": {},
            "warnings": notes,
            "bones": {},
            "clips": {},
        }
        _remember(imported, "model", selected, body, raw=fmt == "geckolib")
        skin = {}
        for field, ref, required in (("png", texture, True), ("glow", glow, False)):
            name = source.resolve(selected, ref, field, required=required)
            if name:
                raw = source.read(name)
                _remember(imported, field, name, raw, raw=False)
                skin[field] = _b64(raw)
        size = image(skin["png"]).size
        if fmt == "entitystudio":
            data, dims = _catalog(body, key)
            imported["bones"] = {b["name"]: b["name"] for b in data["bones"]}
        else:
            if fmt == "geckolib":
                bones, names, sockets, dims, identifier = gecko.geometry(
                    body, geometry, notes
                )
            else:
                from .java_model import extract

                bones, names, sockets, dims, identifier = extract(
                    body, fmt == "class", notes, size, method
                )
            imported.update(
                bones={v: k for k, v in names.items()}, identifier=identifier
            )
            anim = source.resolve(selected, animation, "animation")
            clips = {}
            timelines = {}
            if anim:
                blob = source.read(anim)
                _remember(imported, "animation", anim, blob)
                clips, imported["clips"], timelines = gecko.animations(
                    blob, names, sockets, notes
                )
            data = _new(key, bones, clips, sockets, timelines)
        skin["width"], skin["height"] = dims
        data["skins"] = {"native": skin}
        data["imported"] = imported
        imported["warnings"] = list(dict.fromkeys(notes))
        if strict:
            require(
                not notes,
                "Import produced diagnostics. " + str(imported["warnings"][:3]),
            )
        return data


def create(path, key, *, dry_run=False, **options):
    data = load(path, key, **options)
    info = compile_one(data)[0]
    blob = document(data)
    dest = workspace.path_for(key)
    if not dry_run:
        with workspace.editing(dest):
            require(not dest.exists(), "An entity with that ID already exists")
            save_atomic(dest, blob)
    imported = data["imported"]
    return {
        **info,
        "file": None if dry_run else str(dest),
        "dryRun": dry_run,
        "kind": imported["kind"],
        "files": {k: v["path"] for k, v in imported["files"].items()},
        "originalClips": imported["clips"],
        "dynamicAxes": sum(
            len(ds)
            for clip in data["clips"].values()
            for ds in clip.get("drivers", {}).values()
        ),
        "warnings": imported["warnings"],
    }


def append_clip(key, expected, label, clip, events=None):
    def update(data, _):
        require(
            label not in data["clips"], "Cannot overwrite a clip. Use a new clip name."
        )
        data["clips"][label] = copy.deepcopy(clip)
        if events is not None:
            data.setdefault("timelines", {})[label] = copy.deepcopy(events)
        return data

    return workspace.update(key, expected, update)


def original(data, role):
    entry = data["imported"]["files"][role]
    encoded = (
        data["skins"]["native"][role] if role in ("png", "glow") else entry["body"]
    )
    raw = base64.b64decode(encoded, validate=True)
    require(_hash(raw) == entry["sha256"], "Original " + role + " has been modified")
    return raw


def recover_molang(data):
    """Repair only legacy skipped channels. Never replace authored values on that channel."""
    from .pose import interpolate

    meta = data.get("imported", {})
    require(
        meta.get("kind") == "geckolib" and "animation" in meta["files"],
        "No archived GeckoLib animation",
    )
    output = copy.deepcopy(data)
    warnings = []
    names = {v: k for k, v in meta["bones"].items()}
    clips, aliases, _ = gecko.animations(
        original(data, "animation"), names, data.get("sockets", {}), warnings
    )
    by_id = {v: clips[k] for k, v in aliases.items()}
    repaired = []
    conflicts = []
    prior = list(meta["warnings"])
    for local, original_name in meta["clips"].items():
        if local not in output["clips"] or original_name not in by_id:
            continue
        current = output["clips"][local]
        fresh = by_id[original_name]
        for bone, native in meta["bones"].items():
            for field, offset in (("position", 0), ("rotation", 3), ("scale", 6)):
                path = f"{original_name}.{native}.{field}"
                reason = path + " skipped in preview (dynamic expression)"
                if reason not in prior:
                    continue
                old = current["tracks"].get(bone)
                axes = range(offset, offset + 3)

                def expanded(clip, t, bone=bone):
                    v = interpolate(clip["tracks"].get(bone), t, clip.get("curve"))
                    return list(v) if len(v) == 9 else [*v, 1, 1, 1]

                if (
                    bone not in fresh["tracks"]
                    or current["length"] != fresh["length"]
                    or current.get("curve") != "linear"
                    or current["loop"] != fresh["loop"]
                    or any(
                        d["axis"] in axes
                        for d in current.get("drivers", {}).get(bone, [])
                    )
                    or any(
                        expanded(current, k[0])[i] != (1 if i >= 6 else 0)
                        for k in old or []
                        for i in axes
                    )
                ):
                    conflicts.append(path)
                    continue
                rows = []
                for t in range(current["length"] + 1):
                    values = expanded(current, t)
                    values[offset : offset + 3] = expanded(fresh, t)[
                        offset : offset + 3
                    ]
                    rows.append([t, *values])
                current["tracks"][bone] = rows
                for d in fresh.get("drivers", {}).get(bone, []):
                    if d["axis"] in axes:
                        current.setdefault("drivers", {}).setdefault(bone, []).append(d)
                prior.remove(reason)
                repaired.append(path)
    output["imported"]["warnings"] = list(dict.fromkeys(prior + warnings))
    validate(output)
    return output, {
        "reprocessed": repaired,
        "conflicts": conflicts,
        "warnings": warnings,
    }


def export_gecko(data, clips, *, out=None):
    """Bundle data only. The consuming mod retains its own controller and asset registration."""
    validate(data)
    meta = data.get("imported", {})
    require(
        meta.get("kind") == "geckolib",
        "Append export requires a model originally imported from GeckoLib",
    )
    require(
        isinstance(clips, dict) and clips,
        "Map one or more studio clip names to new GeckoLib names",
    )
    entries = meta["files"]
    key = data["id"].split(":")[1]
    folder = Path(out or home() / "out" / key / "gecko").resolve()
    files = {}
    for role in ("model", "png", "glow"):
        if role not in entries:
            continue
        path = entries[role]["path"]
        require(
            safe(path) and path.endswith(".json" if role == "model" else ".png"),
            "Invalid original path",
        )
        require(path not in files, "Conflicting asset path")
        files[path] = original(data, role)
    if "animation" in entries:
        anim = gecko.obj(original(data, "animation"))
        dest = entries["animation"]["path"]
    else:
        anim = {"format_version": "1.8.0", "animations": {}}
        model = entries["model"]["path"]
        base = PurePosixPath(model).name.removesuffix(".geo.json").removesuffix(".json")
        dest = str(PurePosixPath(model).with_name(base + ".animation.json")).replace(
            "/geo/", "/animations/"
        )
    require(
        safe(dest) and dest.endswith(".json") and dest not in files,
        "Invalid animation destination",
    )
    for clip, label in clips.items():
        require(
            clip in data["clips"] and isinstance(label, str) and 0 < len(label) <= 200,
            "Invalid animation selection",
        )
        require(
            label not in anim["animations"],
            "Refusing to overwrite existing animation " + label,
        )
        anim["animations"][label] = gecko.to_animation(data, clip, meta["bones"])
    payload = encode(anim)
    files[dest] = payload
    result = io.BytesIO()
    with zipfile.ZipFile(result, "w") as z:
        for name, blob in sorted(files.items()):
            z.writestr(zipfile.ZipInfo(name), blob, compress_type=zipfile.ZIP_DEFLATED)
    save_atomic(folder / "resources.zip", result.getvalue())
    save_atomic(folder / "merged.animation.json", payload)
    from .compiler import contract

    save_atomic(folder / "timeline.json", encode(contract(data)))
    return {
        "archive": str(folder / "resources.zip"),
        "animation": str(folder / "merged.animation.json"),
        "added": clips,
        "files": {p: _hash(blob) for p, blob in files.items()},
    }
