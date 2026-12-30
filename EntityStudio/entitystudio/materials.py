"""Optional pixel brush for author scripts. Existing atlas shaders are never replaced."""

from __future__ import annotations

import random
from collections import Counter

from PIL import Image, ImageColor

from .schema import number, require

VERSION = "entitystudio.brush/1"
# Palette order: body, shadow, mid-light, accent. Reserve glints separately.
_PRESETS = {
    "candy": ("f65e82 9a2954 ff99ab ffce87", 12, 5, "diagonal", 4, 0, 0),
    "metal": ("8195a9 3e5068 b7c9d1 e2edea", 14, 8, "horizontal", 4, 0, 0),
    "skin": ("d29079 a66061 e4aa86 f6cfa1", 9, 10, "any", 8, 0, 2),
    "carapace": ("237c86 135062 39a999 82d8b5", 16, 7, "diagonal", 4, 0, 2),
    "bone": ("d1b892 8c715e e9d6ac fff0ce", 10, 6, "vertical", 4, 0, 0),
}
PRESETS = tuple(_PRESETS)


def _color(s):
    require(isinstance(s, str) and s.startswith("#") and len(s) == 7, "Use #rrggbb colors")
    return ImageColor.getrgb(s)


def parameters(preset="candy", **overrides):
    """Expand a versioned recipe. Re-applying the resulting object is idempotent."""
    require(preset in _PRESETS, "Unknown material preset")
    colors, count, area, direction, links, noise, perturb = _PRESETS[preset]
    opts = dict(
        version=VERSION,
        preset=preset,
        palette=["#" + s for s in colors.split()],
        limit=5,
        reserved=["#ffffff"],
        seed=0,
        clusters=count,
        size=area,
        direction=direction,
        connectivity=links,
        noise=noise,
        perturb=perturb,
    )
    require(
        overrides.keys() <= opts.keys(), f"Unknown brush options {sorted(overrides.keys() - opts.keys())}"
    )
    opts.update(overrides)
    require(opts["version"] == VERSION, "Unsupported brush version")
    for k, low, high in (
        ("limit", 1, 256),
        ("clusters", 0, 65536),
        ("size", 1, 4096),
        ("seed", 0, 2**63 - 1),
        ("noise", 0, 255),
        ("perturb", 0, 255),
    ):
        number(opts[k], low, high, k, integer=True)
    require(opts["direction"] in ("any", "horizontal", "vertical", "diagonal"), "Invalid cluster direction")
    require(opts["connectivity"] in (4, 8), "Connectivity must be 4 or 8")
    for key in ("palette", "reserved"):
        require(isinstance(opts[key], list) and len(opts[key]) <= 256, "Use a list of at most 256 colors")
        opts[key] = ["#%02x%02x%02x" % _color(s) for s in opts[key]]
    require(opts["palette"], "Empty palette")
    return opts


def cluster(size, start, *, area, direction="any", connectivity=4, seed=0, blocked=None):
    """Grow one connected component. A mask or the bounds may exhaust the frontier."""
    number(area, 1, 4096, "area", integer=True)
    require(
        connectivity in (4, 8) and direction in ("any", "horizontal", "vertical", "diagonal"),
        "Invalid cluster",
    )
    w, h = size
    rng = random.Random(seed)
    cx, cy = start
    seen = set()
    frontier = []
    result = []

    def queue(x, y):
        if (x, y) not in seen and 0 <= x < w and 0 <= y < h and not (blocked and blocked(x, y)):
            seen.add((x, y))
            dx, dy = x - cx, y - cy
            bias = {"any": 0, "horizontal": abs(dy), "vertical": abs(dx), "diagonal": abs(dx - dy)}[direction]
            frontier.append((x, y, 1 / (1 + bias * 6) ** 2))

    queue(cx, cy)
    while frontier and len(result) < area:
        x, y, _ = frontier.pop(rng.choices(range(len(frontier)), weights=[p[2] for p in frontier])[0])
        result.append((x, y))
        for i in (-1, 0, 1):
            for j in (-1, 0, 1):
                if connectivity == 8 or i * j == 0:
                    queue(x + i, y + j)
    return result


def _source(image, protect):
    require(
        protect is None or (protect.size == image.size and protect.mode in ("L", "1")),
        "Use a matching L or 1 protection mask",
    )
    return image.convert("RGBA"), protect.load() if protect is not None else None


def _shift(rgb, delta):
    return tuple(min(255, max(0, c + delta)) for c in rgb)


def paint(size, recipe, *, base=None, protect=None):
    """Perturb whole clusters and add per-pixel noise with independent random streams."""
    cfg = parameters(**recipe)
    palette = list(map(_color, cfg["palette"]))
    reserved = set(map(_color, cfg["reserved"]))
    w, h = size
    for n in size:
        number(n, 1, 4096, "face dimension", integer=True)
    if base is None:
        base = Image.new("RGBA", size, (*palette[0], 255))
    require(base.size == size, "Base size does not match")
    result, mask = _source(base, protect)
    px = result.load()

    def blocked(x, y):
        return (mask is not None and mask[x, y]) or not px[x, y][3] or px[x, y][:3] in reserved

    seed = cfg["seed"]
    places = random.Random(seed)
    shifts = random.Random(seed ^ 0x47CA)
    noise = random.Random(seed ^ 0x39F1)
    for _ in range(cfg["clusters"]):
        origin = (places.randrange(w), places.randrange(h))
        color = places.choice(palette[1:] or palette)
        delta = shifts.randint(-cfg["perturb"], cfg["perturb"])
        for x, y in cluster(
            size,
            origin,
            area=cfg["size"],
            direction=cfg["direction"],
            connectivity=cfg["connectivity"],
            seed=places.getrandbits(64),
            blocked=blocked,
        ):
            px[x, y] = (*_shift(color, delta), px[x, y][3])
    if strength := cfg["noise"]:
        for y in range(h):
            for x in range(w):
                delta = noise.randint(-strength, strength)
                if not blocked(x, y):
                    px[x, y] = (*_shift(px[x, y][:3], delta), px[x, y][3])
    return result


def _budget(image, recipe, protect):
    cfg = parameters(**recipe)
    source, mask = _source(image, protect)
    px = source.load()
    counts = Counter()
    keep = set(map(_color, cfg["reserved"]))
    palette = list(dict.fromkeys(map(_color, cfg["palette"])))
    for y in range(source.height):
        for x in range(source.width):
            r, g, b, a = px[x, y]
            if a:
                counts[r, g, b] += 1
                if mask is not None and mask[x, y]:
                    keep.add((r, g, b))
    allowed = set(palette) | keep
    targets = sorted(keep) + [c for c in palette if c not in keep][: max(0, cfg["limit"] - len(keep))]
    report = dict(
        parameters=cfg,
        colors=len(counts),
        visible=sum(counts.values()),
        outsidePalette=sum(n for c, n in counts.items() if c not in allowed),
        overLimit=len(counts) > cfg["limit"],
        reservedCount=len(keep),
        canQuantize=len(keep) <= cfg["limit"],
        targets=["#%02x%02x%02x" % c for c in targets],
    )
    return report, source, targets, counts


def diagnose(image, recipe, *, protect=None):
    """Read-only. A color limit alone never edits an image."""
    return _budget(image, recipe, protect)[0]


def quantize(image, recipe, *, protect=None):
    """Explicit RGB-only reduction into the declared palette, preserving masked colors."""
    report, result, targets, counts = _budget(image, recipe, protect)
    require(report["canQuantize"], "Too many reserved or protected colors for the limit")
    lut = {c: min(targets, key=lambda p: sum((i - j) ** 2 for i, j in zip(c, p))) for c in counts}
    px = result.load()
    for y in range(result.height):
        for x in range(result.width):
            r, g, b, a = px[x, y]
            if a:
                px[x, y] = (*lut[r, g, b], a)
    return result
