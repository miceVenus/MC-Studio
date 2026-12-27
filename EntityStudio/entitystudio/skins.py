"""Portable source PNGs and signed, per-face UV rectangles. Pixels are never interpreted as code."""

from __future__ import annotations

import base64
import math
from io import BytesIO

from PIL import Image

from .schema import keys, number, require, valid_name

FACES = ("up", "down", "west", "north", "east", "south")
AXES = ((0, 2), (0, 2), (2, 1), (0, 1), (2, 1), (0, 1))


def image(payload):
    require(isinstance(payload, str) and len(payload) <= 24 * 1024 * 1024, "Too large or missing PNG")
    blob = base64.b64decode(payload, validate=True)
    with Image.open(BytesIO(blob), formats=["PNG"]) as im:
        require(
            max(im.size) <= 4096 and not im.is_animated, "Expected a static PNG up to 4096 pixels per side"
        )
        return im.convert("RGBA")


def validate_skins(skins):
    require(isinstance(skins, dict) and len(skins) <= 64, "Invalid skin list")
    area = 0
    for name, data in skins.items():
        valid_name(name, "skin")
        keys(data, "width height png" + (" glow" if "glow" in data else ""), "skin " + name)
        for k in ("width", "height"):
            number(data[k], 1, 8192, "skin." + k, integer=True)
        for k in ("png", "glow"):
            if k in data:
                w, h = image(data[k]).size
                area += w * h
                require(area <= 40_000_000, "Combined texture limit exceeded")


def validate_mapping(rect, skins):
    keys(rect, "skin faces", "box.mapping")
    require(rect["skin"] in skins, "Unknown source texture")
    require(
        isinstance(rect["faces"], dict) and set(rect["faces"]) <= set(FACES) and rect["faces"],
        "Invalid face keys",
    )
    for name, uv in rect["faces"].items():
        require(isinstance(uv, list) and len(uv) == 6, "Expected [u,v,w,h,rotation,flipV] for " + name)
        for d in uv[:4]:
            number(d, -16384, 16384, "UV component")
        require(uv[4] in (0, 90, 180, 270) and type(uv[5]) is bool, "Invalid face transform")


def resolution(mapping, skin, source):
    """The atlas may have more pixels per face than the physical dimensions of an inflated box."""
    sx = source.width / skin["width"]
    sy = source.height / skin["height"]
    result = [1, 1, 1]
    for name, (x, y) in zip(FACES, AXES, strict=True):
        if name not in mapping["faces"]:
            continue
        _, _, w, h, rotation, _ = mapping["faces"][name]
        dims = (abs(w * sx), abs(h * sy))
        if rotation in (90, 270):
            dims = dims[::-1]
        for i, size in zip((x, y), dims, strict=True):
            result[i] = max(result[i], math.ceil(size - 1.0e-6))
    require(max(result) <= 2048, "Oversized UV region")
    return tuple(result)


def paste_faces(target, rects, source, skin, mapping):
    sx = source.width / skin["width"]
    sy = source.height / skin["height"]
    for name, (x, y, width, height) in zip(FACES, rects, strict=True):
        if name not in mapping["faces"]:
            continue
        u, v, w, h, rot, flip = mapping["faces"][name]
        if not w or not h:
            continue
        size = (height, width) if rot in (90, 270) else (width, height)
        patch = source.transform(
            size,
            Image.Transform.EXTENT,
            (u * sx, v * sy, (u + w) * sx, (v + h) * sy),
            resample=Image.Resampling.NEAREST,
        )
        if rot:
            patch = patch.rotate(-rot, expand=True)
        if flip:
            patch = patch.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
        target.paste(patch, (x, y))
