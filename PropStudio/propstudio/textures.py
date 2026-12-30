"""Resolve PNG inputs and deterministic, original pixel materials into a shared atlas namespace."""

from __future__ import annotations

import base64
import io
import random
from pathlib import Path

from PIL import Image, ImageColor

from studio_common.project import revision

from .validation import choice, color, dump, identifier, inside, mapping, require, resource, string

PATTERNS = (
    "flat",
    "grain",
    "tile",
    "bricks",
    "fluted",
    "end",
    "hatch",
    "lower",
    "upper",
    "door",
    "planks",
    "leaf",
)
LIMIT = 4 * 1024 * 1024


def paint(spec, at):
    mapping(spec, at, ("color", "accent", "pattern"))
    rgb = ImageColor.getrgb(color(spec.get("color"), at + ".color"))
    accent = ImageColor.getrgb(color(spec.get("accent", "#f5c472"), at + ".accent"))
    pattern = choice(spec.get("pattern", "flat"), at + ".pattern", PATTERNS)
    rng = random.Random(int.from_bytes(bytes(rgb)))
    image = Image.new("RGBA", (16, 16))
    pixels = image.load()
    for y in range(16):
        for x in range(16):
            tone = 0 if pattern == "flat" else rng.randint(-6, 6)
            ink = rgb
            if pattern in ("tile", "bricks", "planks"):
                width = {"tile": 8, "bricks": 8, "planks": 16}[pattern]
                height = 8 if pattern == "tile" else 4
                u = (x + width // 2 * ((y // height) % 2) * (pattern != "tile")) % width
                v = y % height
                if u == 0 or v == 0:
                    tone -= 34
                elif v == height - 1 or u == width - 1:
                    tone -= 14
                elif u == 1 or v == 1:
                    tone += 27
                elif pattern == "tile" and u == v == 2:
                    tone += 42
                elif pattern == "planks":
                    tone += (x // 4 * 5 + y * 7) % 13 - 6
            elif pattern == "fluted":
                tone += (-31, 18, 7, -7)[x % 4] + (14 if y == 1 else -18 if y in (0, 15) else 0)
            elif pattern == "end":
                d = min(x, 15 - x, y, 15 - y)
                tone += (-28, 24, 7, -8, -26, 14, -4, -10)[d]
            elif pattern in ("hatch", "upper", "lower", "door"):
                if pattern == "door" and (x < 4 or x > 11):
                    continue
                u = x if pattern != "door" else (x - 4) * 2
                d = min(u, 15 - u, y, 15 - y)
                tone += (-36, 21, -10, -28, 9, 0, -5, 0)[d]
                if pattern in ("upper", "hatch") and d >= 4 and u not in (7, 8) and y not in (7, 8):
                    continue
                if (
                    pattern in ("lower", "door")
                    and u in (12, 13)
                    and y in ((2, 3) if pattern == "lower" else (7, 8))
                ):
                    ink = accent
            elif pattern == "leaf":
                if x not in (7, 8) and (abs(x - 7) + abs((y - (x > 7) * 3) % 8 - 4) > 6 or y < 3):
                    continue
                tone += (15 - y) * 2
            pixels[x, y] = tuple(max(0, min(255, c + tone)) for c in ink) + (255,)
    return image


def png(image):
    output = io.BytesIO()
    image.save(output, "PNG")
    return output.getvalue()


def decode_png(data, at):
    require(len(data) <= LIMIT, f"{at}: PNG exceeds 4 MiB")
    with Image.open(io.BytesIO(data), formats=("PNG",)) as image:
        w, h = image.size
        require(
            1 <= w <= 1024 and w == h and not w & (w - 1) and image.n_frames == 1,
            f"{at}: expected a square static power-of-two PNG of at most 1024 pixels",
        )
        image.load()
        return image.convert("RGBA")


def from_source(source, base, at):
    if isinstance(source, dict):
        return paint(source, at)
    string(source, at, 6 * 1024 * 1024)
    if source.startswith("#"):
        return paint({"color": source}, at)
    if source.startswith("data:image/png;base64,"):
        data = base64.b64decode(source.split(",", 1)[1], validate=True)
    else:
        require(base is not None, f"{at}: embed this PNG in the delivery instead of referencing a file")
        path = inside(base, source)
        require(
            path.suffix.lower() == ".png" and path.is_file() and path.stat().st_size <= LIMIT,
            f"{at}: missing or oversized PNG {source}",
        )
        data = path.read_bytes()
    return decode_png(data, at)


class Textures:
    """Names inside the project are aliases. Names containing a colon are external game resources."""

    def __init__(self, namespace, base, sources):
        self.namespace = namespace
        self.base = Path(base) if base is not None else None
        self.sources = mapping(sources, "textures")
        require(len(self.sources) <= 1024, "Too many textures")
        self.files = {}
        self.aliases = {}
        self.colors = {}
        self.external = set()
        self._cache = {}
        self.inputs = {}
        self.paths = {}
        self._pixels = 0
        for name, spec in sorted(self.sources.items()):
            identifier(name, "textures")
            self.aliases[name] = self._load(spec, f"textures.{name}", name)

    def _load(self, spec, at, alias=None):
        if isinstance(spec, str) and ":" in spec and not spec.startswith("data:"):
            key = resource(spec, at)
            self.external.add(key)
            return key
        fingerprint = revision(spec)[:20]
        if alias is None and fingerprint in self._cache:
            key = self._cache[fingerprint]
            if not (isinstance(spec, str) and spec.startswith("data:")):
                self.inputs[json_id(spec)] = key
            return key
        key = f"{self.namespace}:block/" + (alias or "propstudio/" + fingerprint)
        try:
            image = from_source(spec, self.base, at)
        except (ValueError, OSError, Image.DecompressionBombError) as exc:
            raise ValueError(f"{at}: cannot read texture: {exc}") from exc
        self._pixels += image.width * image.height
        require(self._pixels <= 64 * 1024 * 1024, "Project exceeds 64 million texture pixels")
        self.colors[key] = "#%02x%02x%02x" % image.resize((1, 1), Image.Resampling.BOX).getpixel((0, 0))[:3]
        self.files[key] = png(image)
        if isinstance(spec, str) and not spec.startswith(("#", "data:")):
            self.paths[spec] = key
        if alias is None and not (isinstance(spec, str) and spec.startswith("data:")):
            self.inputs[json_id(spec)] = key
        self._cache.setdefault(fingerprint, key)
        return key

    def resolve(self, spec, at):
        if isinstance(spec, str) and spec in self.aliases:
            return self.aliases[spec]
        return self._load(spec, at)

    def images(self):
        return {k: "data:image/png;base64," + base64.b64encode(v).decode() for k, v in self.files.items()}


def json_id(spec):
    return dump(spec, compact=True).decode().strip()
