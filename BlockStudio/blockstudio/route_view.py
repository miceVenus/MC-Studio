"""Render lightweight offline route comparisons. The context shows coarse material classes only."""

from __future__ import annotations

import base64
import math
from functools import lru_cache
from pathlib import Path

from .common import dumps, save
from .navigation import FLOWERS
from .physics import FLUIDS
from .web_io import publish


def _rle(data):
    values = bytearray()
    last = None
    for c in data:
        if last == c and values[-2] < 255:
            values[-2] += 1
        else:
            values.extend([1, c])
            last = c
    return base64.b64encode(values).decode("ascii")


def terrain_context(scene, report):
    """Sample the current map in a bounded shaft around the traversed floors. Never include full block data."""
    x0, y0, z0 = scene.origin
    sx, sy, sz = scene.size
    xs, zs, ys = [], [], []
    for r in report["routes"]:
        for path in ([r["start"], r["goal"]], r.get("path", []), r.get("change", {}).get("before_path", [])):
            if not path:
                continue
            for x, y, z in path:
                xs.append(x)
                ys.append(y)
                zs.append(z)
    margin = max(16, math.ceil(max(max(xs) - min(xs), max(zs) - min(zs)) * 1.08))
    x1, x2 = max(x0, min(xs) - margin), min(x0 + sx - 1, max(xs) + margin)
    z1, z2 = max(z0, min(zs) - margin), min(z0 + sz - 1, max(zs) + margin)
    low, high = max(y0, math.floor(min(ys)) - 2), min(y0 + sy - 1, math.ceil(max(ys)) + 2)
    step = max(1, math.ceil(math.sqrt((x2 - x1 + 1) * (z2 - z1 + 1) / 85000)))
    width, height = (x2 - x1) // step + 1, (z2 - z1) // step + 1
    spacing = max(1, math.ceil((high - low + 1) / min(80, max(12, 6000000 // (width * height)))))
    levels = sorted({*range(low, high + 1, spacing), high})
    cells = width * height
    top = bytearray(cells)
    layers = [bytearray(cells) for _ in levels]
    get = scene.grid.get

    @lru_cache(8192)
    def classify(state):
        if state.air:
            return 0
        rid = state.id
        if rid in FLUIDS:
            return 1
        if rid.startswith("minecraft:") and rid[10:] in FLOWERS:
            return 0
        if rid.endswith(("_stairs", "_slab")):
            return 4
        if any(
            s in rid for s in ("brick", "tile", "planks", "cut_", "polished", "glass", "smooth", "chiseled")
        ):
            return 3
        if any(s in rid for s in ("wood", "log", "grass", "moss", "dirt", "leaves", "stem", "petals")):
            return 5
        if any(s in rid for s in ("lantern", "froglight", "glowstone", "shroomlight")):
            return 6
        return 2

    # For dense maps use the original one-byte indices. The input palette is tiny
    # compared with the number of slices, and no Python cell needs to be allocated.
    from .volume import PackedMap

    if isinstance(scene, PackedMap):
        table = bytes(classify(s) for s in scene.palette)
        buf = scene.voxels

        def material(x, y, z):
            if not 0 <= y < sy:
                return 0
            return table[buf[(z * sx + x) * sy + y]]
    else:

        def material(x, y, z):
            if not 0 <= y < sy:
                return 0
            c = get((x, y, z))
            return classify(c.state) if c else 0

    for j in range(height):
        z = z1 - z0 + j * step
        for i in range(width):
            x = x1 - x0 + i * step
            k = i + j * width
            y = low - y0 - 1
            lower = material(x, y, z)
            now = material(x, y + 1, z)
            for n, Y in enumerate(levels):
                ny = Y - y0 - 1
                if ny != y:
                    lower, now = material(x, ny, z), material(x, ny + 1, z)
                above = material(x, ny + 2, z)
                if lower and (not now or n == len(levels) - 1):
                    top[k] = n + 1
                layers[n][k] = lower | (now << 3) | (64 if above else 0)
                y = ny + 1
                lower, now = now, above
    return {
        "x": x1,
        "z": z1,
        "width": width,
        "height": height,
        "step": step,
        "levels": levels,
        "top": _rle(top),
        "layers": [_rle(layer) for layer in layers],
    }


def page(scene, report, *, preview=False):
    root = Path(__file__).parent / "view"
    source = (root / "routes.html").read_text(encoding="utf8")
    payload = dumps({"report": report, "terrain": terrain_context(scene, report), "preview": preview})
    payload = payload.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    return (
        source.replace("@@ROUTE_STYLE@@", (root / "routes.css").read_text(encoding="utf8"))
        .replace("@@ROUTE_JS@@", (root / "routes.js").read_text(encoding="utf8"))
        .replace("@@ROUTE_DATA@@", payload)
    )


def publish_routes(scene, report, output, previous):
    base = Path(output)
    files = {"report": str(base / "routes.json"), "viewer": str(base / "index.html")}
    with publish(base) as stage:
        save(stage / "routes.json", report)
        if previous:
            save(stage / "baseline.json", {k: v for k, v in previous.items() if k != "files"})
            files["baseline"] = str(base / "baseline.json")
        save(stage / "index.html", page(scene, report))
    return files
