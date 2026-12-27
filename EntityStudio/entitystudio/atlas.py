"""Deterministic per-face pixel materials on vanilla box UV islands."""

from __future__ import annotations

import json

from PIL import Image, ImageColor

from .skins import image, paste_faces, resolution


def faces(u, v, w, h, d):
    return [
        (u + d, v, w, d),
        (u + d + w, v, w, d),
        (u, v + d, d, h),
        (u + d, v + d, w, h),
        (u + d + w, v + d, d, h),
        (u + 2 * d + w, v + d, w, h),
    ]


def texel(pattern, x, y, w, h, i, seed):
    n = (x * 32719 + y * 179 + seed * 73129 + i * 6427) & 0xFFFFFFFF
    n = ((n ^ (n >> 11)) * 0x45D9F3B) & 0xFFFFFFFF
    n = (n ^ (n >> 16)) % 100
    edge = x in (0, w - 1) or y in (0, h - 1)
    light = 0 if pattern in ("solid", "eye") else (-0.10 if n < 8 else 0.09 if n > 91 else 0)
    if pattern == "shell":
        light += 0.09 if (x // 3 + (y // 3) * 3 + seed) % 9 == 2 else 0
        if h >= 4 and w >= 4:
            light += 0.23 if y == 0 else -0.21 if y == h - 1 else -0.1 if edge else 0
            if (x + 2 * y + seed) % 21 == 0 and y % 5 <= 1:
                light += 0.11
    if pattern == "gem":
        light += 0.10 * (x % 4 == 1) - 0.13 * (x % 5 == 2) + 0.20 * (y < h * 0.32) - 0.10 * (y > h * 0.66)
        if edge:
            light += 0.12 if x == 0 or y == 0 else -0.12
        if x == 1 and y <= 2:
            light += 0.24
    if pattern == "metal":
        light += 0.24 if y == 0 or (x + y + seed) % 12 == 1 else -0.2 if y == h - 1 or x == 0 else 0
    if pattern == "stripe":
        light += 0.1 if (x + y) % 5 < 2 else -0.08
    if pattern == "bone":
        light += -0.20 if y == h - 1 else 0.1 if y == 0 else 0
    if pattern == "eye" and h > 2 and w > 2:
        light += 0.3 if y == 0 else -0.12 if y == h - 1 else 0
    return light


def pack(data):
    items = {}
    skins = data.get("skins", {})
    sources = {name: {k: image(s[k]) for k in ("png", "glow") if k in s} for name, s in skins.items()}
    for index, bone in enumerate(data["bones"]):
        for k, cube in enumerate(bone["boxes"]):
            # Identical parts share UVs, including mirrored left/right limb pairs.
            if "mapping" in cube:
                mapping = cube["mapping"]
                skin = mapping["skin"]
                size = resolution(mapping, skins[skin], sources[skin]["png"])
                key = (cube["material"], *size, json.dumps(mapping, sort_keys=True))
                cube["uvSize"] = list(size)
            else:
                key = (cube["material"], *cube["size"], "")
            items.setdefault(key, []).append((index, k))
    order = sorted(items, key=lambda box: (-box[2] - box[3], -box[1] - box[3], box[0]))
    for size in [128, 256, 512, 1024, 2048, 4096]:
        x = y = row = 1
        used = {}
        for key in order:
            _, w, h, d, _ = key
            if (w + d) * 2 + 2 > size:
                break
            if x + 2 * (w + d) >= size:
                x = 1
                y += row + 2
                row = 0
            if y + h + d >= size:
                break
            used[key] = (x, y)
            x += 2 * (w + d) + 2
            row = max(row, h + d)
        else:
            break
    else:
        raise ValueError("Atlas exceeds 4096 pixels. Reduce unique box sizes or simplify materials")
    base = Image.new("RGBA", (size, size))
    glow = Image.new("RGBA", (size, size))
    for seed, (key, uv) in enumerate(used.items()):
        material, w, h, d, source = key
        mat = data["palette"][material]
        for i, j in items[key]:
            data["bones"][i]["boxes"][j]["uv"] = list(uv)
        if source:
            mapping = json.loads(source)
            name = mapping["skin"]
            for k, target in (("png", base), ("glow", glow)):
                if k in sources[name]:
                    paste_faces(target, faces(*uv, w, h, d), sources[name][k], skins[name], mapping)
            continue
        color = ImageColor.getrgb(mat["color"])
        for i, (u, v, pw, ph) in enumerate(faces(*uv, w, h, d)):
            for dy in range(ph):
                for dx in range(pw):
                    shade = texel(mat["pattern"], dx, dy, pw, ph, i, seed)
                    pixel = tuple(round(c * (1 + min(0, shade)) + (255 - c) * max(0, shade)) for c in color)
                    base.putpixel((u + dx, v + dy), (*pixel, 255))
                    if mat["glow"]:
                        glow.putpixel((u + dx, v + dy), (*(round(c * mat["glow"]) for c in pixel), 255))
    data["atlas"] = size
    return base, glow
