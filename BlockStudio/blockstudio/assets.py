"""Local resource packs -> a small set of model faces used by the preview.

No network, JAR execution or archive extraction. Paths are resource IDs. Later
packs take precedence. A preview contains only the textures it actually needs.
"""

from __future__ import annotations

import base64
import json
import math
import struct
import zipfile
from contextlib import ExitStack
from functools import lru_cache
from pathlib import Path

from .common import require, resource
from .texture import Texture

DIRS = ("east", "west", "up", "down", "south", "north")
VECTORS = ((1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1))
CUBE = [0, 0, 0, 16, 16, 16]


def _id(key):
    return resource(key if ":" in key else "minecraft:" + key)


def _match(rule, props):
    for key, value in rule.items():
        if key == "OR":
            if not any(_match(part, props) for part in value):
                return False
        elif key == "AND":
            if not all(_match(part, props) for part in value):
                return False
        else:
            value = str(value).lower()
            match = props.get(key) in value.lstrip("!").split("|")
            if match == value.startswith("!"):
                return False
    return True


def _models(doc, props):
    for key, value in doc.get("variants", {}).items():
        if not key or _match(dict(field.split("=", 1) for field in key.split(",")), props):
            yield value
            break
    for part in doc.get("multipart", []):
        if _match(part.get("when", {}), props):
            yield part["apply"]


def _rotate(p, axis, degrees, center=(8, 8, 8), rescale=False):
    if degrees % 360 == 0:
        return p
    # Right-handed rotation about the model's declared pivot.
    i = ("x", "y", "z").index(axis)
    j, k = (i + 1) % 3, (i + 2) % 3
    c, s = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))
    mult = 1 / max(0.01, abs(c)) if rescale else 1
    v = [a - b for a, b in zip(p, center)]
    v[j], v[k] = mult * (c * v[j] - s * v[k]), mult * (s * v[j] + c * v[k])
    return [round(a + b, 6) for a, b in zip(v, center)]


def _transform(p, model, origin=(8, 8, 8)):
    v = _rotate(p, "x", -model.get("x", 0), origin)
    return _rotate(v, "y", -model.get("y", 0), origin)


def _rectangles(box):
    x, y, z, X, Y, Z = box
    # Counterclockwise as seen from outside, starting at the top left.
    return (
        ([(X, Y, Z), (X, y, Z), (X, y, z), (X, Y, z)], (16 - Z, 16 - Y, 16 - z, 16 - y)),
        ([(x, Y, z), (x, y, z), (x, y, Z), (x, Y, Z)], (z, 16 - Y, Z, 16 - y)),
        ([(x, Y, z), (x, Y, Z), (X, Y, Z), (X, Y, z)], (x, z, X, Z)),
        ([(x, y, Z), (x, y, z), (X, y, z), (X, y, Z)], (x, 16 - Z, X, 16 - z)),
        ([(x, Y, Z), (x, y, Z), (X, y, Z), (X, Y, Z)], (x, 16 - Y, X, 16 - y)),
        ([(X, Y, z), (X, y, z), (x, y, z), (x, Y, z)], (16 - X, 16 - Y, 16 - x, 16 - y)),
    )


# A rotated model may start at any corner. Keep the winding: an inward-facing
# quad cannot close the outside of a block in the backface-culled render pass.
_CUBE_SIDES = {
    tuple(v for p in corners[start:] + corners[:start] for v in p): side
    for side, (corners, _) in enumerate(_rectangles(CUBE))
    for start in range(4)
}


def _opaque_texture(encoded):
    try:
        return Texture(base64.b64decode(encoded)).opaque()
    except (ValueError, IndexError, OSError, struct.error):
        # The browser may support a PNG that the offline sampler cannot read.
        return False


def faces(box, *, model=None, element=None, texture=None, pigment=None):
    """Flatten one element to [xyz × 4, uv × 4, slot, cull dir, tint, fallback colour]."""
    model = model or {}
    element = element or {}
    rotation = element.get("rotation")
    entries = element.get("faces")
    for index, (corners, default_uv) in enumerate(_rectangles(box)):
        face = DIRS[index]
        if entries is not None and face not in entries:
            continue
        desc = entries[face] if entries is not None else {}
        vertices = []
        for p in corners:
            if rotation:
                p = _rotate(
                    p,
                    rotation["axis"],
                    rotation["angle"],
                    rotation.get("origin", (8, 8, 8)),
                    rotation.get("rescale"),
                )
            vertices.append(_transform(p, model))
        cull = -1
        if desc.get("cullface") in DIRS:
            n = VECTORS[DIRS.index(desc["cullface"])]
            cull = VECTORS.index(tuple(_transform(n, model, (0, 0, 0))))
        elif entries is None and not rotation:
            axis = index // 2
            if all(c[axis] == (0 if index % 2 else 16) for c in vertices):
                cull = index
        u, v, U, V = desc.get("uv", default_uv)
        uv = [(u, v), (u, V), (U, V), (U, v)]
        turns = desc.get("rotation", 0) // 90
        if model.get("uvlock") and not rotation:
            target = VECTORS.index(tuple(_transform(VECTORS[index], model, (0, 0, 0))))
            canonical = _rectangles(CUBE)[target][0]
            rotated = tuple(_transform(_rectangles(CUBE)[index][0][0], model))
            turns -= canonical.index(rotated)
        slot = texture(desc["texture"]) if texture else -1
        yield [
            [n for p in vertices for n in p],
            [n for i in range(4) for n in uv[(i - turns) % 4]],
            slot,
            cull,
            desc.get("tintindex", -1) >= 0,
            pigment,
        ]


class Assets:
    def __init__(self, sources=()):
        self._stack = ExitStack()
        self.layers = []
        self.images = []
        self.indices = {}
        self._opaque = lru_cache(1024)(_opaque_texture)
        self.special = set()
        self.fluids = set()
        self.translucent = set()
        self.docs = {}
        self.models = {}
        try:
            for source in sources:
                self.add(source)
        except Exception:
            self._stack.close()
            raise

    def add(self, source):
        p = Path(source)
        if p.is_dir():
            root = p.parent if p.name == "assets" else p
            require((root / "assets").is_dir(), f"No assets/ in {root}", "assets")
            self.layers.append(root.resolve())
        else:
            self.layers.append(self._stack.enter_context(zipfile.ZipFile(p)))

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self._stack.close()

    def binary(self, folder, rid, suffix):
        ns, key = _id(rid).split(":")
        filename = f"assets/{ns}/{folder}/{key}.{suffix}"
        for layer in reversed(self.layers):
            if isinstance(layer, Path):
                target = layer / filename
                if not target.is_file():
                    continue
                require(target.resolve().is_relative_to(layer), "Asset escapes its root", "assets")
                require(target.stat().st_size <= 8 << 20, f"Asset too large: {filename}", "assets")
                return target.read_bytes()
            try:
                info = layer.getinfo(filename)
            except KeyError:
                continue
            require(info.file_size <= 8 << 20, f"Asset too large: {filename}", "assets")
            return layer.read(info)
        raise KeyError(filename)

    def doc(self, folder, rid):
        key = folder, rid
        if key not in self.docs:
            doc = json.loads(self.binary(folder, rid, "json").decode("utf-8-sig"))
            if not isinstance(doc, dict):
                raise ValueError(f"Invalid {folder} file for {rid}")
            self.docs[key] = doc
        return self.docs[key]

    def model(self, rid, stack=()):
        rid = _id(rid)
        if rid in self.models:
            return self.models[rid]
        if rid in stack or len(stack) > 32:
            raise ValueError("Cyclic or too deeply nested model")
        doc = self.doc("models", rid)
        if "loader" in doc and "elements" not in doc:
            raise ValueError("Custom model loader: " + str(doc["loader"]))
        parent = doc.get("parent")
        base = {}
        if parent and _id(parent) != "minecraft:block/block":
            if "builtin/" in parent:
                raise ValueError("Built-in renderer")
            base = self.model(parent, (*stack, rid))
        merged = {**base, **doc, "textures": {**base.get("textures", {}), **doc.get("textures", {})}}
        self.models[rid] = merged
        return merged

    def image(self, rid):
        rid = _id(rid)
        if rid not in self.indices:
            raw = self.binary("textures", rid, "png")
            if len(raw) < 24 or not raw.startswith(b"\x89PNG\r\n\x1a\n"):
                raise ValueError("Invalid PNG")
            w, h = struct.unpack(">II", raw[16:24])
            if not (0 < w <= 2048 and 0 < h <= 16384 and w * h <= 4194304):
                raise ValueError("Texture dimensions exceed preview budget")
            if len(self.images) >= 1024:
                raise ValueError("More than 1024 textures")
            self.indices[rid] = len(self.images)
            self.images.append(base64.b64encode(raw).decode("ascii"))
        return self.indices[rid]

    def covers_cube(self, geometry, *, opaque=True):
        """Require a whole outward quad on each boundary of the resolved model.

        A bounding box, six arbitrary faces or a cullface hint alone do not prove
        coverage. Keep the neighbour visible when coverage is uncertain.
        """
        if len(geometry) < 6:
            return False
        covered = set()
        for vertices, _, slot, cull, _, _ in geometry:
            side = _CUBE_SIDES.get(tuple(vertices))
            if side is None or side in covered or cull not in (-1, side):
                continue
            if opaque and slot >= 0 and not self._opaque(self.images[slot]):
                continue
            covered.add(side)
            if len(covered) == 6:
                return True
        return False

    def _special(self, block_id, props):
        """Small static adapters for blocks whose final faces are built by game code."""
        standard = block_id in ("minecraft:water", "minecraft:lava", "minecraft:bubble_column")
        if standard or "level" in props:
            if standard:
                texture = (
                    "minecraft:block/" + ("lava" if block_id == "minecraft:lava" else "water") + "_still"
                )
            else:
                doc = self.doc("models", block_id.replace(":", ":block/"))
                refs = doc.get("textures", {})
                texture = next((v for v in refs.values() if v.endswith("_still")), None)
                if not texture:
                    return []
            slot = self.image(texture)
            self.fluids.add(block_id)
            level = int(props.get("level", "0"))
            height = 16 * (8 - (level if 0 <= level < 8 else 0)) / 9
            box = [0, 0, 0, 16, height, 16]
            result = list(faces(box))
            for i, face in enumerate(result):
                face[2:5] = [slot, i, texture.endswith("water_still")]
            return result
        skins = {
            "minecraft:chest": "normal",
            "minecraft:trapped_chest": "trapped",
            "minecraft:ender_chest": "ender",
        }
        if block_id not in skins:
            from .static_models import adapter

            return adapter(self, block_id, props)
        part = props.get("type", "single")
        suffix = "_" + part if part in ("left", "right") else ""
        slot = self.image("minecraft:entity/chest/" + skins[block_id] + suffix)
        rotation = {"south": 0, "west": 90, "north": 180, "east": 270}[props.get("facing", "north")]
        left, right = (1, 16) if part == "left" else (0, 15) if part == "right" else (1, 15)
        lock = (15, 16) if part == "left" else (0, 1) if part == "right" else (7, 9)
        result = []
        for box, v in (
            ([left, 0, 1, right, 10, 15], 19),
            ([left, 9, 1, right, 14, 15], 0),
            ([lock[0], 7, 15, lock[1], 11, 16], 0),
        ):
            w, h, d = (box[i + 3] - box[i] for i in range(3))
            for i, face in enumerate(faces(box, model={"y": rotation})):
                if i in (2, 3):
                    u = d + w if i == 2 else d
                    u0, v0, u1, v1 = u, v + d, u + w, v
                else:
                    u = (d + w, 0, None, None, 2 * d + w, d)[i]
                    u0, v0, u1, v1 = u + (d if i < 2 else w), v + d + h, u, v + d
                face[1] = [k / 4 for k in (u0, v0, u0, v1, u1, v1, u1, v0)]
                face[2] = slot
                result.append(face)
        return result

    def resolve(self, block_id, props):
        """Resource models have priority over built-in adapters."""
        # Flags describe this variant. A translucent state must not affect the
        # next opaque state of the same registry entry.
        self.translucent.discard(block_id)
        self.fluids.discard(block_id)
        self.special.discard(block_id)
        try:
            return self._resolve(block_id, props)
        except (ValueError, KeyError):
            special = self._special(block_id, props)
            if special:
                self.special.add(block_id)
                return special
            raise

    def _resolve(self, block_id, props):
        """Resolve standard variants + multipart models. Use the first weighted variant."""
        geometry = []
        variants = self.doc("blockstates", block_id)
        for entry in _models(variants, props):
            model = entry[0] if isinstance(entry, list) else entry
            doc = self.model(model["model"])
            if str(doc.get("render_type", "")).endswith("translucent"):
                self.translucent.add(block_id)
            textures = doc["textures"]

            def texture(key, textures=textures):
                seen = set()
                if key in textures:
                    key = "#" + key
                while key.startswith("#"):
                    if key in seen:
                        raise ValueError("Texture reference cycle")
                    seen.add(key)
                    key = textures[key[1:]]
                return self.image(key)

            for elem in doc.get("elements", []):
                geometry.extend(faces(elem["from"] + elem["to"], model=model, element=elem, texture=texture))
                if len(geometry) > 2048:
                    raise ValueError("Model exceeds 2048 faces")
        if not geometry:
            raise ValueError("No matching static block model")
        return geometry
