"""Stable face IDs shared by the atlas, WebGL inspection buffers and material reports."""

from __future__ import annotations

import io
import json
from copy import deepcopy
from functools import lru_cache
from hashlib import sha256

from PIL import Image, ImageColor

from . import atlas, materials, skins
from .schema import number, require, revision
from .trace_tracks import fields


def catalog(data, recipes=None):
    """Compile a private copy. ID zero is background, then six faces per source box."""
    rig = deepcopy(data)
    pixels, glow = atlas.pack(rig)
    sizes = {k: skins.image(s["png"]).size for k, s in data.get("skins", {}).items()}
    boxes = [box for bone in rig["bones"] for box in bone["boxes"]]
    order = sorted({tuple(b["uv"]) for b in boxes}, key=lambda p: (p[1], p[0]))
    seeds = {p: i for i, p in enumerate(order)}
    table = [None]
    recipes = recipes or {}
    require(isinstance(recipes, dict) and recipes.keys() <= data["palette"].keys(), "Unknown recipe material")
    recipes = {k: materials.parameters(**v) if "preset" in v else v for k, v in recipes.items()}
    for i, bone in enumerate(rig["bones"]):
        for j, box in enumerate(bone["boxes"]):
            mat = box["material"]
            custom = box.get("mapping")
            uv = box["uv"]
            rects = atlas.faces(*uv, *box.get("uvSize", box["size"]))
            for k, (side, rect) in enumerate(zip(skins.FACES, rects, strict=True)):
                if custom:
                    key = custom["skin"]
                    skin = data["skins"][key]
                    draw = {
                        "mode": "mapped",
                        "skin": key,
                        "sourceSize": sizes[key],
                        "editorSize": [skin["width"], skin["height"]],
                        "transform": custom["faces"].get(side),
                        "bypassed": ["color", "pattern", "glow"],
                        "authorRecipe": recipes.get(mat),
                    }
                else:
                    draw = {
                        "mode": "atlas.texel",
                        **data["palette"][mat],
                        "seed": seeds[tuple(uv)],
                        "side": k,
                    }
                table.append(
                    {
                        "bone": bone["name"],
                        "parent": bone["parent"],
                        "box": j,
                        "path": f"bones.{i}.boxes.{j}",
                        "face": side,
                        "material": mat,
                        "size": box["size"],
                        "uv": uv,
                        "rect": list(rect),
                        "draw": draw,
                    }
                )
    return rig, pixels, glow, {"revision": revision(data), "faces": table}


@lru_cache(maxsize=512)
def _samples(start, span, physical, editor, count, vertical):
    # Use the exact Pillow sampler, including its rounding at half-texel ties.
    # Separable 1D ramps keep this bounded even for 4096x4096 imported skins.
    ratio = physical / editor
    lo, hi = start * ratio, (start + span) * ratio
    src = Image.new("I", (1, physical) if vertical else (physical, 1))
    src.putdata(range(1, physical + 1))
    target = (1, count) if vertical else (count, 1)
    extent = (0, lo, 1, hi) if vertical else (lo, 0, hi, 1)
    ramp = src.transform(target, Image.Transform.EXTENT, extent, resample=Image.Resampling.NEAREST)
    return tuple(ramp.getpixel((0, i) if vertical else (i, 0)) - 1 for i in range(count))


def source_uv(face, x, y):
    """Invert the flip, clockwise rotation and signed extent in skins.paste_faces."""
    u, v, w, h = face["rect"]
    draw = face["draw"]
    if draw["mode"] != "mapped" or not draw["transform"]:
        return None
    a, b = x - u, y - v
    left, top, width, height, angle, flip = draw["transform"]
    if flip:
        b = h - 1 - b
    a, b = ((a, b), (b, w - 1 - a), (w - 1 - a, h - 1 - b), (h - 1 - b, a))[angle // 90]
    if angle in (90, 270):
        w, h = h, w
    sx, sy = draw["sourceSize"]
    ex, ey = draw["editorSize"]
    px = _samples(left, width, sx, ex, w, False)[a]
    py = _samples(top, height, sy, ey, h, True)[b]
    return [px, py] if 0 <= px < sx and 0 <= py < sy else None


def locate(face, x, y):
    u, v, w, h = face["rect"]
    aligned = u <= x < u + w and v <= y < v + h
    return {
        **face,
        "atlasPixel": [x, y],
        "seam": not aligned,
        "facePixel": [x - u, y - v] if aligned else None,
        "sourcePixel": source_uv(face, x, y) if aligned else None,
    }


def decode(rgb):
    return rgb[0] | rgb[1] << 8 | rgb[2] << 16


def lookup(path, meta, code, x, y):
    entry = meta["faceTable"]
    # No external paths from the sidecar.
    name = entry["sha256"]
    require(len(name) == 64 and all(c in "0123456789abcdef" for c in name), "Bad table hash")
    raw = (path.parent / f"faces-{name}.json").read_bytes()
    uv = path.with_suffix(".uv.png").read_bytes()
    require(
        sha256(raw).hexdigest() == name and sha256(uv).hexdigest() == meta["uvHash"],
        "Stale face table or UV buffer",
    )
    table = json.loads(raw)
    require(table["revision"] == meta["frames"][0]["revision"], "Face revision mismatch")
    with Image.open(io.BytesIO(uv)) as buf:
        key = decode(buf.getpixel((x, y)))
    return {"faceId": code, **locate(table["faces"][code], key & 4095, key >> 12)}


class Protection:
    """Freeze the mask on A. Distinct bones can still address the same UV island."""

    def __init__(self, data, rules=None):
        cfg = {} if rules is None else rules
        fields(cfg, "materials bones atlas skins colors border", "protect")
        self.materials = set(cfg.get("materials", []))
        self.bones = set(cfg.get("bones", []))
        require(self.materials <= data["palette"].keys(), "Unknown protected material")
        require(self.bones <= {b["name"] for b in data["bones"]}, "Unknown protected bone")
        self.colors = {ImageColor.getrgb(s) for s in cfg.get("colors", [])}
        self.border = cfg.get("border", 0)
        number(self.border, 0, 128, "border", integer=True)
        self.atlas = cfg.get("atlas", [])
        self.skins = cfg.get("skins", {})
        require(
            isinstance(self.skins, dict) and self.skins.keys() <= data.get("skins", {}).keys(),
            "Unknown protected skin",
        )
        for group in (self.atlas, *self.skins.values()):
            require(isinstance(group, list), "Expected rectangle list")
            for rect in group:
                require(isinstance(rect, list) and len(rect) == 4, "Expected [x,y,width,height]")
                for i, n in enumerate(rect):
                    number(n, int(i >= 2), 32768, "rectangle", integer=True)
        self.active = any((self.colors, self.materials, self.bones, self.atlas, self.skins, self.border))

    @staticmethod
    def inside(x, y, rects):
        return any(u <= x < u + w and v <= y < v + h for u, v, w, h in rects)

    def excluded(self, face, x, y, rgba):
        if not self.active:
            return False
        u, v, w, h = face["rect"]
        if (
            face["bone"] in self.bones
            or face["material"] in self.materials
            or rgba[:3] in self.colors
            or min(x - u, y - v, u + w - x - 1, v + h - y - 1) < self.border
            or self.inside(x, y, self.atlas)
        ):
            return True
        rects = self.skins.get(face["draw"].get("skin"))
        if rects and (p := source_uv(face, x, y)):
            return self.inside(*p, rects)
        return False
