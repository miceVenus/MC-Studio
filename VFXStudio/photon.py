"""Photon 2.2.14 / project v10. Work on typed NBT trees, never a lossy round-trip via a game scene."""

from __future__ import annotations

import math
import os
import re
import uuid

from studio_common import nbt
from studio_common.project import MB, StudioError, fresh, read, save, sha

VERSION = 10
FORMAT = "vfx-photon/1"
TYPES = (".fx", ".fxproj")
PREFIX = "photon:textures/particle/"
DEFAULT = {
    "name": "spray",
    "shape": "cone",
    "count": 64,
    "speed": [3, 7],
    "angle": 45,
    "radius": 0.35,
    "gravity": 0.8,
    "color": "#80ffff",
    "gradient": [[0, "#ffffff"], [0.6, "#7fcaff"], [1, "#764fff00"]],
}
FIELDS = {
    "name",
    "shape",
    "radius",
    "thickness",
    "angle",
    "arc",
    "spread",
    "offset",
    "tilt",
    "speed",
    "gravity",
    "velocity",
    "orbit",
    "size",
    "rotation",
    "lifetime",
    "count",
    "rate",
    "duration",
    "delay",
    "seed",
    "space",
    "color",
    "gradient",
    "texture",
    "render",
    "instancing",
    "stretch",
    "maxParticles",
    "looping",
}


def require(ok, detail):
    if not ok:
        raise StudioError(detail, "photon")


def number(x, lo=-1000, hi=1000, integer=False):
    require(
        (type(x) is int or not integer and type(x) is float) and lo <= x <= hi,
        f"Expected {'integer' if integer else 'number'} in [{lo}, {hi}], got {x!r}",
    )
    return x


def flag(v):
    require(type(v) is bool, "Expected true or false")
    return nbt.typed("byte", int(v))


def choice(x, *choices):
    require(x in choices, f"Expected one of {choices}")
    return x


def resource(key):
    require(
        isinstance(key, str) and len(key) <= 240 and re.fullmatch(r"[a-z0-9_.-]+:[a-z0-9_./-]+", key),
        f"Invalid resource id {key!r}",
    )
    for part in re.split("[:/]", key):
        require(
            part and not part.endswith(".") and not getattr(os.path, "isreserved", lambda p: False)(part),
            "Invalid resource path",
        )
    return key


def f(v):
    return nbt.typed("float", float(v))


def nf(v, lo=-1000, hi=1000):
    if type(v) is list:
        require(len(v) == 2, "Expected [min, max]")
        a = number(v[0], lo, hi)
        return {"type": "random_constant", "data": {"a": a, "b": number(v[1], a, hi)}}
    return {"type": "constant", "data": {"number": number(v, lo, hi)}}


def vector(v, lo=-1000):
    require(isinstance(v, list) and len(v) == 3, "Expected a three-component vector")
    return [nf(x, lo) for x in v]


def rgba(s):
    require(
        isinstance(s, str) and re.fullmatch(r"#[\da-fA-F]{6}([\da-fA-F]{2})?", s, re.ASCII),
        "Expected #RRGGBB or #RRGGBBAA",
    )
    return bytes.fromhex(s[1:] + ("ff" if len(s) == 7 else ""))


def argb(s):
    v = rgba(s)
    return int.from_bytes(v[-1:] + v[:3], "big", signed=True)


def gradient(stops):
    require(type(stops) is list and 2 <= len(stops) <= 32, "Expected 2–32 [time, color] stops")
    a, rgb = [], []
    prev = -1
    for stop in stops:
        require(isinstance(stop, list) and len(stop) == 2, "Expected [time, color]")
        t = number(stop[0], 0, 1)
        require(t > prev, "Gradient time must increase")
        prev = t
        color = rgba(stop[1])
        a.extend([f(t), f(color[3] / 255)])
        rgb.extend([f(t), *[f(ch / 255) for ch in color[:3]]])
    return {"type": "gradient", "data": {"gradientColor": {"a": a, "rgb": rgb}}}


def emitter(e, key):
    require(type(e) is dict, "Emitter must be an object")
    require(not e.keys() - FIELDS, f"Unknown emitter fields {sorted(e.keys() - FIELDS)}")
    name = e.get("name")
    require(isinstance(name, str) and name.strip() and len(name) <= 96, "Emitter needs a name")
    g = e.get
    count = number(g("count", 0 if "rate" in e else 32), 0, 16384, True)
    rate = number(g("rate", 0), 0, 4096)
    require(count + rate > 0, "Expected burst count or rate > 0")
    duration = number(g("duration", 20), 1, 72000, True)
    limit = number(g("maxParticles", min(16384, max(64, count + math.ceil(rate * duration)))), 1, 16384, True)
    require(count <= limit, "Burst exceeds maxParticles")
    shape = choice(g("shape", "sphere"), "circle", "sphere", "cone", "point", "hemisphere")
    detail = {
        "radius": f(number(g("radius", 0.5), 0, 1000) if shape != "point" else 0),
        "radiusThickness": f(number(g("thickness", 1), 0, 1)),
        "arc": f(number(g("arc", 360), 0, 360)),
        "shapeArc": {"arcMode": choice(g("spread", "Random"), "Random", "BurstSpread", "Loop", "PingPong")},
    }
    if shape == "cone":
        detail.update(angle=f(number(g("angle", 25), 0, 89.5)), emitFrom="Base")
    size = g("size", 0.095)
    texture = g("texture", "circle")
    require(isinstance(texture, str), "Expected a texture id")
    if ":" not in texture:
        texture = PREFIX + choice(texture, "circle", "ring", "smoke", "laser") + ".png"
    render = choice(
        g("render", "Billboard"), "Billboard", "Horizontal", "StretchedBillboard", "VerticalBillboard"
    )
    bursts = (
        []
        if count == 0
        else [
            {"time": f(0), "count": nf(count, 1, 16384), "cycles": 1, "interval": f(1), "probability": f(1)}
        ]
    )
    seed = g("seed", int(sha((key + "#" + name).encode())[:7], 16))
    config = {
        "duration": duration,
        "looping": flag(g("looping", False)),
        "playOnAwake": flag(True),
        "autoRandomSeed": flag(False),
        "randomSeed": nbt.typed("long", number(seed, -(2**63), 2**63 - 1, True)),
        "maxParticles": limit,
        "startLifetime": nf(g("lifetime", 14), 1, 72000),
        "startDelay": nf(g("delay", 0), 0, 72000),
        "simulationSpace": choice(g("space", "Local"), "Local", "World"),
        "startSpeed": nf(g("speed", 1)),
        "gravityModifier": nf(g("gravity", 0)),
        "startRotation": vector(g("rotation", [0, 0, 0])),
        "startSize": vector(size if type(size) is list else [size] * 3, 0),
        "startColor": {"type": "color", "data": {"number": argb(g("color", "#ffffff"))}},
        "emission": {
            "_enable": flag(True),
            "emissionRate": nf(rate, 0, 4096),
            "bursts": {"uid": len(bursts), "payload": bursts},
        },
        "shape": {
            "_enable": flag(True),
            "shape": {"type": "circle" if shape == "point" else shape, "data": detail},
            "position": vector(g("offset", [0] * 3)),
            "rotation": vector(g("tilt", [0] * 3)),
        },
        "renderer": {
            "useGPUInstance": flag(g("instancing", True)),
            "renderMode": render,
            "lengthScale": f(number(g("stretch", 2), 0, 100)),
            "materials": {
                "uid": 1,
                "payload": [
                    {
                        "material": {
                            "type": "texture",
                            "data": {"texture": resource(texture), "discardThreshold": f(0.02)},
                        }
                    }
                ],
            },
        },
        "lights": {"_enable": flag(True), "blockLight": nf(15), "skyLight": nf(15)},
        "colorOverLifetime": {
            "_enable": flag(True),
            "color": gradient(g("gradient", [[0, "#ffffff"], [0.55, "#ffffff"], [1, "#ffffff00"]])),
        },
    }
    if "velocity" in e or "orbit" in e:
        config["velocityOverLifetime"] = {
            "_enable": flag(True),
            "linear": vector(g("velocity", [0] * 3)),
            "orbital": vector(g("orbit", [0] * 3)),
            "orbitalMode": "AngularVelocity",
            "space": "Local",
        }
    transform = {
        "id": str(uuid.uuid5(uuid.NAMESPACE_URL, key + "#" + name)),
        "_parentId": "_NULL_",
        "_childrenId": [],
        "localPosition": [f(0)] * 3,
        "localScale": [f(1)] * 3,
        "localRotation": [f(x) for x in [0, 0, 0, 1]],
    }
    return {
        "type": "particle_emitter",
        "data": {"name": name, "version": 2, "transform": transform, "config": config},
    }


def compile_fx(doc):
    require(
        type(doc) is dict and doc.get("format") == FORMAT and set(doc) == {"format", "id", "emitters"},
        "Expected vfx-photon/1 with id and emitters",
    )
    key = resource(doc["id"])
    layers = doc["emitters"]
    require(isinstance(layers, list) and 1 <= len(layers) <= 128, "Expected 1–128 emitters")
    objects = [emitter(e, key) for e in layers]
    require(len({e["name"] for e in layers}) == len(objects), "Duplicate emitter name")
    require(
        sum(o["data"]["config"]["maxParticles"] for o in objects) <= 65536, "Combined limit exceeds 65536"
    )
    return {"version": VERSION, "fxData": {"fxObjects": objects}}


def project(fx, key):
    return {
        "data": {"fx": {k: v for k, v in fx.items() if k != "version"}, "knownAs": [resource(key)]},
        "meta": {"name": "fx_project", "suffix": ".fxproj", "version": "10.0", "version_num": VERSION},
    }


def layers(fx):
    require(type(fx) is dict and type(fx.get("fxData")) is dict, "Expected Photon fxData")
    objects = fx["fxData"].get("fxObjects")
    require(type(objects) is list and len(objects) <= 4096, "Invalid fxObjects")
    for obj in objects:
        require(
            type(obj) is dict and type(obj.get("data")) is dict and isinstance(obj.get("type"), str),
            "Invalid FX object",
        )
        if obj["type"] == "particle_emitter":
            c = obj["data"].get("config")
            require(type(c) is dict, "Missing particle configuration")
            number(c.get("duration", 100), 1, 2**31 - 1, True)
            number(c.get("maxParticles", 2000), 1, 2**31 - 1, True)
    return objects


def unpack(tree):
    require(type(tree) is dict, "Expected NBT compound")
    if "meta" in tree:
        require(
            type(tree["meta"]) is dict
            and type(tree.get("data")) is dict
            and type(tree["data"].get("fx")) is dict,
            "Invalid Photon project header",
        )
        require(tree["meta"].get("name") == "fx_project", "Expected Photon FX project")
        data = tree["data"]
        fx = {**data["fx"], "version": tree["meta"]["version_num"]}
        known = data.get("knownAs", [])
        require(
            type(known) is list and all(isinstance(id, str) for id in known), "Expected Photon knownAs list"
        )
    else:
        fx = tree
        known = []
    require(
        fx.get("version") == VERSION, "Expected Photon version 10. Migrate a copy in the Photon editor first."
    )
    layers(fx)
    return fx, known


def load_native(path):
    require(path.suffix.lower() in TYPES, "Expected .fx or .fxproj")
    require(path.is_file() and path.stat().st_size <= 16 * MB, "Expected a Photon file up to 16 MiB")
    raw = path.read_bytes()
    tree = nbt.decode(raw)
    require(("meta" in tree) == (path.suffix.lower() == ".fxproj"), "Photon extension and content disagree")
    unpack(tree)
    return tree, sha(raw)


def native(path):
    return load_native(path)[0]


def entries(path, key=None):
    if path.suffix.lower() in TYPES:
        tree = native(path)
        fx, known = unpack(tree)
        key = key or (known[0] if len(known) == 1 else None)
        require(key, "Provide --id namespace:path to export this file")
        yield resource(key), fx, tree if "meta" in tree else project(fx, key)
        return
    doc = read(path)
    pack = type(doc) is dict and doc.get("format") == "vfx-photon-pack/1"
    docs = doc.get("effects") if pack else [doc]
    require(type(docs) is list and 1 <= len(docs) <= 128, "Expected 1–128 effects")
    require(not pack or (not key and set(doc) == {"format", "effects"}), "A pack supplies its own ids")
    for spec in docs:
        if key:
            spec = {**spec, "id": key}
        fx = compile_fx(spec)
        yield spec["id"], fx, project(fx, spec["id"])


def build(path, out, id=None):
    files = {"pack.mcmeta": b'{"pack":{"pack_format":34,"description":"VFXStudio / Photon 2.2.14"}}\n'}
    summary = []
    for key, fx, proj in entries(path, id):
        ns, rel = key.split(":")
        target = f"assets/{ns}/fx/{rel}.fx"
        require(target not in files, "Duplicate id " + key)
        files[target] = nbt.encode(fx)
        files[f"projects/{ns}/{rel}.fxproj"] = nbt.encode(proj)
        summary.append({"id": key, "file": target, "objects": len(layers(fx)), "sha256": sha(files[target])})
    manifest = {
        "version": VERSION,
        "photon": "2.2.14",
        "sourceSHA256": sha(path.read_bytes()),
        "effects": summary,
        "files": {k: sha(v) for k, v in files.items()},
    }
    out.mkdir(parents=True, exist_ok=False)
    for k, v in files.items():
        fresh(out / k, v)
    save(out / "manifest.json", manifest)
    return {"directory": str(out), "manifest": str(out / "manifest.json"), "effects": summary}


def pointer(tree, path):
    require(path.startswith("/") and not re.search(r"~(?![01])", path), "Use an RFC 6901 pointer")
    for token in path[1:].split("/"):
        parent = tree
        key = token.replace("~1", "/").replace("~0", "~")
        if isinstance(parent, list):
            require(
                re.fullmatch(r"0|[1-9][0-9]{0,8}", key) and int(key) < len(parent),
                "List index outside " + path,
            )
            key = int(key)
        else:
            require(type(parent) is dict and key in parent, "Missing key in " + path)
        tree = parent[key]
    return parent, key


def lookup(tree, path):
    if path == "":
        return tree
    parent, key = pointer(tree, path)
    return parent[key]


def plain(v):
    if type(v) is dict:
        if "$type" in v:
            return v["value"]
        if v.get("type") in ("constant", "color"):
            return plain(v["data"]["number"])
        if v.get("type") == "random_constant":
            return [plain(v["data"][k]) for k in ("a", "b")]
        if v.get("type") == "gradient":
            stops = v.get("data", {}).get("gradientColor", {})
            a, rgb = plain(stops.get("a", [])), plain(stops.get("rgb", []))
            if a and len(a) % 2 == 0 and len(rgb) == 2 * len(a) and a[::2] == rgb[::4]:
                points = []
                for i in range(len(a) // 2):
                    channels = rgb[4 * i + 1 : 4 * i + 4] + [a[2 * i + 1]]
                    if not all(type(c) in (float, int) and 0 <= c <= 1 for c in channels):
                        return v
                    points.append([a[2 * i], "#" + bytes(round(c * 255) for c in channels).hex()])
                return points
    if isinstance(v, list):
        return [plain(x) for x in v]
    return v


# Paths relative to ParticleEmitter.config. A patch changes only the selected module fields.
ALIASES = {
    "shape": "shape/shape",
    "count": "emission/bursts/payload/0/count",
    "rate": "emission/emissionRate",
    "size": "startSize",
    "speed": "startSpeed",
    "gravity": "gravityModifier",
    "lifetime": "startLifetime",
    "rotation": "startRotation",
    "delay": "startDelay",
    "color": "startColor",
    "gradient": "colorOverLifetime/color",
    "space": "simulationSpace",
    "radius": "shape/shape/data/radius",
    "thickness": "shape/shape/data/radiusThickness",
    "angle": "shape/shape/data/angle",
    "arc": "shape/shape/data/arc",
    "spread": "shape/shape/data/shapeArc/arcMode",
    "offset": "shape/position",
    "tilt": "shape/rotation",
    "orbit": "velocityOverLifetime/orbital",
    "velocity": "velocityOverLifetime/linear",
    "seed": "randomSeed",
    "duration": "duration",
    "looping": "looping",
    "render": "renderer/renderMode",
    "instancing": "renderer/useGPUInstance",
    "stretch": "renderer/lengthScale",
    "texture": "renderer/materials/payload/0/material/data/texture",
    "maxParticles": "maxParticles",
}


def summary(tree):
    fx, known = unpack(tree)
    out = []
    for i, obj in enumerate(layers(fx)):
        data = obj["data"]
        row = {
            "name": data.get("name"),
            "type": obj["type"],
            "index": i,
            "pointer": ("/data/fx" if "meta" in tree else "") + f"/fxData/fxObjects/{i}/data",
        }
        if obj["type"] == "particle_emitter":
            c = data["config"]
            for k, p in {**ALIASES, "shape": "shape/shape/type"}.items():
                try:
                    val = plain(lookup(c, "/" + p))
                except StudioError:
                    continue
                if k == "color" and type(val) is int:
                    val = f"#{val & 0xFFFFFF:06x}{(val >> 24) & 255:02x}"
                if k in ("instancing", "looping"):
                    val = bool(val)
                if isinstance(val, dict):
                    continue
                row[k] = val
        out.append(row)
    return {"version": VERSION, "knownAs": known, "objects": out, "fields": sorted(ALIASES)}


def edit(tree, changes):
    require(0 < len(changes) <= 256, "Expected 1–256 changes")
    objects = layers(unpack(tree)[0])
    for field, value in changes.items():
        if field.startswith("/"):
            parent, key = pointer(tree, field)
            before = parent[key]
            if isinstance(before, dict) and "$type" in before and not isinstance(value, dict):
                value = {**before, "value": value}
            require(
                type(value) is type(before) or type(before) is float and type(value) is int,
                "NBT pointer must preserve the field type",
            )
            if type(before) is float:
                value = float(value)
            if type(before) is dict:
                require(before.get("$type") == value.get("$type"), "Cannot change the NBT tag type")
            require(key != "$type", "NBT type labels cannot be patched")
            parent[key] = value
            continue
        name, _, attr = field.rpartition(".")
        require(attr in ALIASES, "Use emitterName.field or an NBT JSON pointer")
        matches = [
            o["data"]["config"]
            for o in objects
            if o["type"] == "particle_emitter" and o["data"].get("name") == name
        ]
        require(len(matches) == 1, "Emitter name missing or ambiguous: " + name)
        config = matches[0]
        # Encode through exactly the same type/units checks as a new layer.
        probe = {"name": name, "shape": "cone", "count": 1, attr: value}
        if attr == "count" and value == 0:
            probe["rate"] = 1
        fresh_config = emitter(probe, "vfxstudio:edit")["data"]["config"]
        if attr in ("orbit", "velocity", "gradient"):
            module = ALIASES[attr].split("/")[0]
            config.setdefault(module, {})["_enable"] = flag(True)
        path = "/" + ALIASES[attr]
        if attr == "shape":
            # Change only the tagged shape. ShapeSetting also owns offset, rotation, texture and scale.
            old = config["shape"]["shape"]["data"]
            new = fresh_config["shape"]["shape"]
            for k in ("radius", "radiusThickness", "arc", "shapeArc"):
                if k in old and value != "point":
                    new["data"][k] = old[k]
            if value == "cone" and "angle" in old:
                new["data"]["angle"] = old["angle"]
            config["shape"]["shape"] = new
        elif attr == "count" and not config["emission"].get("bursts", {}).get("payload"):
            config["emission"]["bursts"] = fresh_config["emission"]["bursts"]
        elif attr == "count" and value == 0:
            parent, key = pointer(config, path)
            parent[key] = nf(0)
        else:
            if attr == "angle":
                require(config["shape"]["shape"]["type"] == "cone", "Only a cone has an angle")
            base, _, key = path.rpartition("/")
            parent = lookup(config, base)
            parent[key] = lookup(fresh_config, path)
    unpack(tree)
    for obj in objects:
        if obj["type"] != "particle_emitter":
            continue
        config = obj["data"]["config"]
        bursts = config.get("emission", {}).get("bursts", {}).get("payload", [])
        if bursts:
            count = plain(bursts[0]["count"])
            if isinstance(count, (int, float)):
                require(0 <= count <= config.get("maxParticles", 2000), "Burst outside maxParticles")


def dispatch(verb, source, output, options):
    if verb == "photon_build":
        return build(source, output, **options)
    if verb == "photon_create":
        require(
            output and output.suffix.lower() in (*TYPES, ".json"), "Choose a new .fx, .fxproj or .json output"
        )
        doc = {
            "format": FORMAT,
            "id": options.get("id", "vfxstudio:spray"),
            "emitters": options.get("emitters", [DEFAULT]),
        }
        tree = compile_fx(doc)
        if output.suffix.lower() == ".json":
            save(output, doc)
            return {"output": str(output), "revision": sha(output.read_bytes()), "document": doc}
        if output.suffix.lower() == ".fxproj":
            tree = project(tree, doc["id"])
    else:
        tree, revision = load_native(source)
        if verb == "photon_inspect":
            result = {"revision": revision}
            if "path" in options:
                result["value"] = lookup(tree, options["path"])
            else:
                result.update(summary(tree))
            if output:
                require(output.suffix.lower() == ".json", "Select a .json inspection output")
                save(output, result)
                return {"output": str(output), "revision": revision}
            return result
        require(verb == "photon_patch", "Unknown Photon action")
        require(options.get("expect", revision) == revision, "Source revision changed")
        require(
            options.get("dry_run") or output and output.suffix.lower() == source.suffix.lower(),
            "Choose a new output of the same type or use --dry-run",
        )
        edit(tree, options["changes"])
    data = nbt.encode(tree)
    result = {"revision": sha(data), **summary(nbt.decode(data))}
    if options.get("dry_run"):
        return {**result, "dryRun": True}
    fresh(output, data)
    return {**result, "output": str(output)}
