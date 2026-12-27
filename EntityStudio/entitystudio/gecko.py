"""GeckoLib 4 import/export for local, reusable cube rigs. Dynamic axes use a restricted numeric program."""

from __future__ import annotations

import json
import re
from itertools import pairwise
from math import ceil, cos, floor, isfinite, pi

from . import molang
from .assets import slug
from .atlas import faces
from .schema import require, unique
from .skins import FACES

ZERO = (0, 0, 0)
ONE = (1, 1, 1)


def obj(blob):
    value = json.loads(
        blob,
        object_pairs_hook=unique,
        parse_constant=lambda s: (_ for _ in ()).throw(ValueError(s)),
    )
    require(isinstance(value, dict), "Expected a JSON object")
    return value


def numeric(x):
    if isinstance(x, str):
        if not re.fullmatch(r"[\s0-9+eE.\-]+", x):
            raise ValueError("dynamic expression")
        x = float(x)
    require(type(x) in (int, float) and isfinite(x), "Expected a finite number")
    return x


def triple(values):
    require(isinstance(values, (list, tuple)) and len(values) == 3, "Expected XYZ")
    return [numeric(k) for k in values]


def point(values):
    x, y, z = triple(values)
    return [x, y, -z]


def angle(values):
    x, y, z = triple(values)
    return [x, -y, -z]


def difference(a, b):
    return [round(x - y, 7) for x, y in zip(a, b, strict=True)]


def box_faces(uv, size, mirror=False):
    """Vanilla cuboid UV layout in the studio's six local face directions."""
    u, v = map(numeric, uv)
    w, h, d = size
    result = {
        key: [*rect, 0, False]
        for key, rect in zip(FACES, faces(u, v, w, h, d), strict=True)
    }
    if mirror:
        result["west"], result["east"] = result["east"], result["west"]
        for row in result.values():
            row[0] += row[2]
            row[2] *= -1
    return result


def face_mapping(uv, size, mirror=False):
    if isinstance(uv, list):
        return box_faces(uv, [floor(n) for n in size], mirror)
    require(isinstance(uv, dict) and uv, "Expected box or per-face UVs")
    output = {}
    for name, face in uv.items():
        if name not in FACES:
            continue
        # Geo is baked with an X reflection before the entity's Y-axis half turn.
        key = {"west": "east", "east": "west"}.get(name, name)
        if mirror:
            key = {"west": "east", "east": "west", "up": "down", "down": "up"}.get(
                key, key
            )
        u, v = map(numeric, face["uv"])
        w, h = map(numeric, face.get("uv_size", box_faces([0, 0], size)[key][2:4]))
        if mirror:
            u, w = u + w, -w
        rot = numeric(face.get("uv_rotation", 0)) % 360
        require(
            rot in (0, 90, 180, 270),
            "Only quarter-turn texture rotations are supported",
        )
        output[key] = [u, v, w, h, rot, key == "down"]
    require(output, "No supported UV faces")
    return output


def geometry(source, identifier, notes):
    doc = obj(source)
    models = doc.get("minecraft:geometry")
    if not models:
        models = [
            {
                **v,
                "description": {
                    "identifier": key,
                    "texture_width": v.get("texturewidth", 64),
                    "texture_height": v.get("textureheight", 64),
                },
            }
            for key, v in doc.items()
            if key.startswith("geometry.")
        ]
    require(isinstance(models, list) and models, "No bedrock geometry")
    if identifier:
        models = [m for m in models if m["description"].get("identifier") == identifier]
    require(
        len(models) == 1,
        "Choose one --geometry identifier from "
        + str([m["description"].get("identifier") for m in models]),
    )
    model = models[0]
    desc = model["description"]
    raw = model.get("bones", [])
    require(0 < len(raw) <= 256, "Expected 1..256 bones")
    names = {}
    for item in raw:
        name = item["name"]
        require(
            isinstance(name, str) and name and name not in names,
            "Duplicate or missing bone",
        )
        names[name] = slug(name, names.values())
    used = set(names.values())
    bones = []
    sockets = {}
    pivots = {}
    while raw:
        todo = []
        for item in raw:
            origin = item["name"]
            parent = item.get("parent")
            if parent and parent not in pivots:
                todo.append(item)
                continue
            pivot = point(item.get("pivot", ZERO))
            pivots[origin] = pivot
            bone = {
                "name": names[origin],
                "parent": names.get(parent),
                "pivot": difference(pivot, pivots.get(parent, ZERO)),
                "rotate": angle(item.get("rotation", ZERO)),
                "boxes": [],
            }
            bones.append(bone)
            for extra in ("poly_mesh", "texture_meshes", "bind_pose_rotation", "reset"):
                if item.get(extra):
                    notes.append(f"{origin}.{extra} retained in original model only")
            for label, loc in item.get("locators", {}).items():
                if not isinstance(loc, dict):
                    loc = {"offset": loc}
                key = slug(label, sockets)
                if loc.get("ignore_inherited_scale"):
                    notes.append(f"{label} inherits scale in the preview")
                sockets[key] = {
                    "bone": names[origin],
                    "offset": difference(point(loc.get("offset", ZERO)), pivot),
                    "rotate": angle(loc.get("rotation", ZERO)),
                }
            if item.get("neverRender") or item.get("never_render"):
                continue
            for i, cube in enumerate(item.get("cubes", [])):
                size = triple(cube["size"])
                require(min(size) >= 0, "Negative cube dimensions on " + origin)
                if sum(v > 0 for v in size) < 2:
                    notes.append(f"{origin}[{i}] empty cube skipped")
                    continue
                center = point(
                    [
                        x + v / 2
                        for x, v in zip(triple(cube["origin"]), size, strict=True)
                    ]
                )
                target = bone
                center_origin = pivot
                spin = angle(cube.get("rotation", ZERO))
                if any(spin):
                    name = slug(names[origin] + "_cube_" + str(i), used)
                    used.add(name)
                    center_origin = point(cube["pivot"]) if "pivot" in cube else pivot
                    target = {
                        "name": name,
                        "parent": names[origin],
                        "pivot": difference(center_origin, pivot),
                        "rotate": spin,
                        "boxes": [],
                    }
                    bones.append(target)
                uvs = face_mapping(
                    cube.get("uv", [0, 0]),
                    size,
                    cube.get("mirror", item.get("mirror", False)),
                )
                inflation = 2 * numeric(cube.get("inflate", item.get("inflate", 0)))
                if "uv" not in cube:
                    notes.append(f"{origin}[{i}] has no UV, using 0,0")
                if "material_instance" in cube:
                    notes.append(f"{origin}[{i}] custom material is not evaluated")
                target["boxes"].append(
                    {
                        "center": difference(center, center_origin),
                        "size": [round(x + inflation, 7) for x in size],
                        "material": "native",
                        "mapping": {"skin": "native", "faces": uvs},
                    }
                )
        require(len(todo) < len(raw), "Cyclic or missing parent in geometry")
        raw = todo
    return (
        bones,
        names,
        sockets,
        (int(desc["texture_width"]), int(desc["texture_height"])),
        desc.get("identifier", ""),
    )


def _vec(value, path, sec, notes, default):
    if isinstance(value, dict):
        value = value.get("vector", value.get("post", value.get("pre")))
    row = value if isinstance(value, (list, tuple)) else [value] * 3
    require(len(row) == 3, "Expected XYZ")
    out = []
    for i, cell in enumerate(row):
        try:
            if isinstance(cell, str):
                code = molang.compile_expr(cell)
                out.append(
                    code
                    if any(op.startswith("@") for op in code)
                    else molang.evaluate(code, {})
                )
            else:
                out.append(numeric(cell))
        except (ValueError, TypeError) as exc:
            notes.append(
                f"{path}.{'xyz'[i]} at {sec}s unsupported dynamic expression {str(cell)[:180]!r} ({exc}), using {default}"
            )
            out.append(default)
    return out


def _frames(channel, path, notes, default):
    if not isinstance(channel, dict) or any(
        k in channel for k in ("vector", "post", "pre")
    ):
        channel = {"0": channel}
    frames = []
    for sec, v in channel.items():
        tick = numeric(sec) * 20
        require(0 <= tick <= 1200, "Key outside 0..60s")
        info = v if isinstance(v, dict) else {}
        incoming = info.get("pre", info.get("vector", info.get("post", v)))
        outgoing = info.get("post", info.get("vector", incoming))
        ease = info.get("easing", info.get("lerp_mode", "linear"))
        frames.append(
            (
                tick,
                _vec(incoming, path, sec, notes, default),
                _vec(outgoing, path, sec, notes, default),
                str(ease).lower(),
            )
        )
    frames.sort(key=lambda item: item[0])
    require(
        frames and all(i[0] < j[0] for i, j in pairwise(frames)),
        "Empty or duplicate keyframe",
    )
    return frames


def easing(name, u):
    """Common GeckoLib easings. Rare easings are reported and sampled linearly."""
    if name in ("linear", "none", "catmullrom"):
        return u
    if name in ("step", "hold"):
        return 0
    if name in ("smoothstep", "easeinout"):
        return u * u * (3 - 2 * u)
    match = re.fullmatch(
        r"ease(inout|in|out)(quad|cubic|quart|quint|sine|expo|circ|back)", name
    )
    if not match:
        raise ValueError(name)
    mode, func = match.groups()

    def apply(t):
        if func == "sine":
            return 1 - cos(t * pi / 2)
        if func == "expo":
            return 0 if t == 0 else 2 ** (10 * t - 10)
        if func == "circ":
            return 1 - (1 - t * t) ** 0.5
        if func == "back":
            return 2.70158 * t**3 - 1.70158 * t * t
        return t ** {"quad": 2, "cubic": 3, "quart": 4, "quint": 5}[func]

    if mode == "in":
        return apply(u)
    if mode == "out":
        return 1 - apply(1 - u)
    return apply(2 * u) / 2 if u < 0.5 else 1 - apply(2 - 2 * u) / 2


def _terms(frames, t):
    from bisect import bisect_right

    if t < frames[0][0]:
        return [(frames[0][1], 1)]
    if t >= frames[-1][0]:
        return [(frames[-1][2], 1)]
    i = bisect_right(frames, t, key=lambda k: k[0]) - 1
    left, right = frames[i], frames[i + 1]
    u = (t - left[0]) / (right[0] - left[0])
    a, b = left[2], right[1]
    if "catmullrom" in (right[3], left[3]):
        return [
            (frames[max(0, i - 1)][2], -0.5 * u + u * u - 0.5 * u**3),
            (a, 1 - 2.5 * u * u + 1.5 * u**3),
            (b, 0.5 * u + 2 * u * u - 1.5 * u**3),
            (frames[min(len(frames) - 1, i + 2)][1], -0.5 * u * u + 0.5 * u**3),
        ]
    try:
        f = easing(right[3], u)
    except ValueError:
        f = u
    return [(a, 1 - f), (b, f)]


def _bake_channel(frames, length, offset, drivers):
    """Compile scalar programs once. Per-tick cubic/linear weights are shared with Java and JS."""
    values = []
    dynamic = {
        axis
        for frame in frames
        for vector in frame[1:3]
        for axis, v in enumerate(vector)
        if isinstance(v, tuple)
    }
    tables = {axis: ({}, []) for axis in sorted(dynamic)}
    for tick in range(length + 1):
        terms = [(vec, w) for vec, w in _terms(frames, tick) if w != 0]
        result = []
        for axis in range(3):
            if axis not in dynamic:
                result.append(sum(v[axis] * w for v, w in terms))
                continue
            programs, weights = tables[axis]
            row = []
            total = 0
            for v, w in terms:
                cell = v[axis]
                code = cell if isinstance(cell, tuple) else ("#" + str(cell),)
                row.extend([programs.setdefault(code, len(programs)), w])
                total += w * molang.evaluate(code, molang.context(tick))
            weights.append(row)
            result.append(min(36000, max(-36000, total)))
        values.append(result)
    for axis, (programs, weights) in tables.items():
        if all(w == weights[0] for w in weights):
            weights = weights[:1]
        drivers.append(
            {
                "axis": offset + axis,
                "programs": [list(p) for p in programs],
                "weights": weights,
            }
        )
    return values


def animations(source, names, sockets, notes):
    """Bake numeric channels at the game rate while retaining all source curves in the original."""
    clips = {}
    aliases = {}
    timelines = {}
    for original, anim in obj(source).get("animations", {}).items():
        label = slug(original.split(".")[-1], clips)
        if len(clips) >= 124:
            notes.append(
                "Clip limit reached. Remaining clips are available in original animation file"
            )
            break
        mapped = {}
        longest = 0
        for name, channels in anim.get("bones", {}).items():
            if name not in names:
                notes.append(f"{original} refers to an unknown bone {name}")
                continue
            if not isinstance(channels, dict):
                notes.append(f"{original}.{name} has no transform channels")
                continue
            parsed = {}
            for field in ("position", "rotation", "scale"):
                if field not in channels:
                    continue
                path = f"{original}.{name}.{field}"
                sec_notes = []
                try:
                    rows = _frames(
                        channels[field], path, sec_notes, 1 if field == "scale" else 0
                    )
                except (ValueError, TypeError, KeyError) as exc:
                    notes.append(f"{path} skipped in preview ({exc})")
                    continue
                notes.extend(dict.fromkeys(sec_notes))
                for key in rows:
                    try:
                        easing(key[3], 0.5)
                    except ValueError:
                        notes.append(f"{path} uses {key[3]}, approximated linearly")
                parsed[field] = rows
                longest = max(longest, rows[-1][0])
            if parsed:
                mapped[names[name]] = parsed
        markers = []
        for group, track in (
            ("particle_effects", "fx"),
            ("sound_effects", "sound"),
            ("timeline", "marker"),
        ):
            for sec, values in anim.get(group, {}).items():
                time = numeric(sec) * 20
                require(time >= 0, "Negative animation event")
                longest = max(longest, time)
                for val in values if isinstance(values, list) else [values]:
                    payload = val if isinstance(val, dict) else {"value": val}
                    signal = payload.get("effect", "gecko/marker")
                    if not isinstance(signal, str) or not re.fullmatch(
                        r"[a-z0-9_][a-z0-9_.:/-]{0,119}", signal
                    ):
                        signal = "gecko/" + track
                    e = {
                        "id": "gecko_" + str(len(markers)),
                        "action": signal,
                        "track": track,
                        "tick": floor(time + 0.5),
                        "payload": payload,
                    }
                    if isinstance(payload.get("locator"), str):
                        locator = slug(payload["locator"], ())
                        if locator in sockets:
                            e["socket"] = locator
                        else:
                            notes.append(f"{original} unknown effect locator {locator}")
                    markers.append(e)
        declared = numeric(anim.get("animation_length", 0)) * 20
        length = max(2, ceil(max(declared, longest) - 1e-7))
        if length > 1200:
            notes.append(f"{original} exceeds 60 s and was left in the original")
            continue
        # Preserve boolean and numeric flags without looping modes like "hold_on_last_frame".
        loop = anim.get("loop") in (True, 1)
        tracks = {}
        drivers = {}
        for name, curve in mapped.items():
            axes = []
            baked = {
                k: _bake_channel(
                    v, length, {"position": 0, "rotation": 3, "scale": 6}[k], axes
                )
                for k, v in curve.items()
            }
            if axes:
                drivers[name] = axes
            rows = []
            for t in range(length + 1):
                pos = point(baked["position"][t] if "position" in baked else ZERO)
                rot = angle(baked["rotation"][t] if "rotation" in baked else ZERO)
                scale = []
                if "scale" in curve:
                    scale = baked["scale"][t]
                    if min(scale) < 0.0001 or max(scale) > 32:
                        if t == 0 or not any(
                            "scale clamped" in v and original in v for v in notes
                        ):
                            notes.append(
                                f"{original}.{name} scale clamped to 0.0001..32"
                            )
                        scale = [max(0.0001, min(32, v)) for v in scale]
                rows.append([t, *[round(value, 7) for value in pos + rot + scale]])
            if loop and rows[0][1:] != rows[-1][1:]:
                if any(
                    rows[0][i] != rows[-1][i]
                    for i in range(1, len(rows[0]))
                    if i - 1 not in {x["axis"] for x in axes}
                ):
                    notes.append(
                        f"{original}.{name} closes at the first key in preview"
                    )
                rows[-1][1:] = rows[0][1:]
            if all(key[1:] == rows[0][1:] for key in rows):
                rows = [rows[0], rows[-1]]
            tracks[name] = rows
        if not tracks:
            tracks[next(iter(names.values()))] = [
                [0, *ZERO, *ZERO],
                [length, *ZERO, *ZERO],
            ]
        if anim.keys() & {
            "start_delay",
            "loop_delay",
            "anim_time_update",
            "blend_weight",
        }:
            notes.append(f"{original} runtime timing controls kept in original only")
        if markers:
            timelines[label] = sorted(markers, key=lambda k: k["tick"])
        clips[label] = {
            "length": length,
            "loop": loop,
            "curve": "linear",
            "tracks": tracks,
        }
        if drivers:
            clips[label]["drivers"] = drivers
        aliases[label] = original
    return clips, aliases, timelines


def to_animation(data, key, source_names):
    """A new standalone GeckoLib clip. Preserve existing curves by leaving their objects alone."""
    from .pose import interpolate

    clip = data["clips"][key]
    bones = {}
    for name, frames in clip["tracks"].items():
        require(name in source_names, "Original model has no bone " + name)
        channels = {"rotation": {}, "position": {}}
        if len(frames[0]) == 10:
            channels["scale"] = {}
        for tick in range(clip["length"] + 1):
            values = interpolate(frames, tick, clip.get("curve"))
            sec = f"{tick / 20:.2f}"
            channels["position"][sec] = [round(x, 7) for x in point(values[:3])]
            channels["rotation"][sec] = [round(x, 7) for x in angle(values[3:6])]
            if "scale" in channels:
                channels["scale"][sec] = [round(x, 7) for x in values[6:]]
        bones[source_names[name]] = channels
    return {
        "loop": clip["loop"],
        "animation_length": clip["length"] / 20,
        "bones": bones,
    }
