"""Face-local color/contrast statistics. No samples cross a UV seam or transparent hole."""

from __future__ import annotations

import gzip
import heapq
from collections import defaultdict
from pathlib import Path

from PIL import Image

from . import materials
from .schema import encode, number, revision, validate
from .surface import Protection, catalog, source_uv

THRESHOLD = 24


def light(rgb):
    return (54 * rgb[0] + 183 * rgb[1] + 19 * rgb[2] + 128) >> 8


class Totals:
    def __init__(self):
        self.colors = set()
        self.count = self.single = self.links = self.contrast = self.high = 0

    def merge(self, other):
        self.colors.update(other.colors)
        for k in ("count", "single", "links", "contrast", "high"):
            setattr(self, k, getattr(self, k) + getattr(other, k))

    def metrics(self):
        n, edges = self.count, self.links
        ratio = self.single / max(1, n)
        hf = self.high / max(1, edges)
        mean = self.contrast / max(1, edges)
        return dict(
            samples=n,
            colors=len(self.colors),
            isolated=self.single,
            isolatedRatio=round(ratio, 5),
            edges=edges,
            meanLumaDelta=round(mean, 4),
            highFrequency=round(hf, 5),
            risk=round((hf + ratio + mean / 255) / 3, 5) if edges else None,
        )


def _starts(extent, window):
    last = max(0, extent - window)
    return sorted({*range(0, last, max(1, window // 2)), last})


def _measure(rows, x0, y0, w, h, heat=None):
    stats = Totals()
    end = x0 + w
    bottom = y0 + h
    for y in range(y0, bottom):
        row = rows[y]
        for x in range(x0, end):
            c = row[x]
            if c is None:
                continue
            rgb, lum = c
            stats.count += 1
            stats.colors.add(rgb)
            left = row[x - 1] if x > x0 else None
            right = row[x + 1] if x + 1 < end else None
            up = rows[y - 1][x] if y > y0 else None
            down = rows[y + 1][x] if y + 1 < bottom else None
            adjacent = (left, right, up, down)
            isolated = any(adjacent) and c not in adjacent
            stats.single += int(isolated)
            for neighbor in (left, up):
                if neighbor:
                    delta = abs(lum - neighbor[1])
                    stats.links += 1
                    stats.contrast += delta
                    stats.high += int(delta >= THRESHOLD)
            if heat is not None:
                peak = max((abs(lum - q[1]) for q in adjacent if q), default=0)
                heat[x, y] = (min(255, peak * 3), 160 if isolated else 40, 60, 255)
    return stats


def region(image, *, mask=None, window=8, emit=None):
    """One UV island. An L mask uses nonzero for protected pixels."""
    number(window, 2, 128, "window", integer=True)
    img, blocked = materials._source(image, mask)
    p = img.load()
    w, h = img.size
    heat = Image.new("RGBA", img.size)
    skipped = transparent = 0
    rows = []
    for y in range(h):
        row = []
        for x in range(w):
            pixel = p[x, y]
            if pixel[3] < 26:
                transparent += 1
                row.append(None)
            elif blocked is not None and blocked[x, y]:
                skipped += 1
                row.append(None)
            else:
                row.append((pixel[:3], light(pixel)))
        rows.append(row)
    stats = _measure(rows, 0, 0, w, h, heat.load())
    if emit is not None:
        for y in _starts(h, window):
            for x in _starts(w, window):
                width, height = min(w, window), min(h, window)
                r = stats if (width, height) == (w, h) else _measure(rows, x, y, width, height)
                if r.count:
                    emit([x, y, width, height], r.metrics())
    return stats, heat, {"transparent": transparent, "protected": skipped}


def audit(data, dest, *, protect=None, window=8, recipes=None):
    validate(data)
    directory = Path(dest)
    directory.mkdir(exist_ok=True, parents=True)
    _, pixels, _, table = catalog(data, recipes)
    protection = Protection(data, protect)
    islands = defaultdict(list)
    for i, face in enumerate(table["faces"][1:], 1):
        islands[tuple(face["rect"])].append(i)
    totals = defaultdict(Totals)
    modes = defaultdict(set)
    heat = Image.new("RGBA", pixels.size)
    faces = []
    top = []
    count = 0
    with gzip.GzipFile(directory / "windows.jsonl.gz", "wb", mtime=0) as stream:
        for (u, v, w, h), ids in islands.items():
            face = table["faces"][ids[0]]
            mat = face["material"]
            modes[mat].add(face["draw"]["mode"])
            tile = pixels.crop((u, v, u + w, v + h))
            mask = None
            if protection.active:
                mask = Image.new("L", (w, h))
                if any(table["faces"][i]["bone"] in protection.bones for i in ids):
                    mask.paste(255, (0, 0, w, h))
                else:
                    p, m = tile.load(), mask.load()
                    for y in range(h):
                        for x in range(w):
                            if protection.excluded(face, u + x, v + y, p[x, y]):
                                m[x, y] = 255

            def emit(rect, metrics, ids=ids, mat=mat, u=u, v=v, face=face):
                nonlocal count
                count += 1
                x, y, rw, rh = rect
                record = {
                    "faceId": ids[0],
                    "material": mat,
                    "atlas": [u + x, v + y, rw, rh],
                    "sourceCenter": source_uv(face, u + x + rw // 2, v + y + rh // 2),
                    **metrics,
                }
                stream.write(encode(record))
                if metrics["risk"] and metrics["samples"] >= 4:
                    weight = metrics["risk"] * min(1, metrics["samples"] / 16)
                    heapq.heappush(top, (weight, count, record))
                    if len(top) > 24:
                        heapq.heappop(top)

            stats, patch, skipped = region(tile, mask=mask, window=window, emit=emit)
            heat.paste(patch, (u, v))
            totals[mat].merge(stats)
            faces.append({"ids": ids, "rect": face["rect"], "material": mat, **stats.metrics(), **skipped})
    summary = {
        k: {
            **v.metrics(),
            "modes": sorted(modes[k]),
            "bypassedForMapped": ["color", "pattern", "glow"] if "mapped" in modes[k] else [],
        }
        for k, v in totals.items()
    }
    report = {
        "format": "entitystudio.material-audit/1",
        "revision": revision(data),
        "atlas": "atlas.png",
        "heat": "heat.png",
        "lookup": "faces.json",
        "window": window,
        "stride": max(1, window // 2),
        "highFrequencyThreshold": THRESHOLD,
        "windows": "windows.jsonl.gz",
        "windowCount": count,
        "protect": protect or {},
        "materials": summary,
        "priority": [r for _, _, r in sorted(top, reverse=True)],
        "islands": faces,
    }
    heat.save(directory / "heat.png")
    pixels.save(directory / "atlas.png")
    (directory / "faces.json").write_bytes(encode(table))
    (directory / "audit.json").write_bytes(encode(report))
    return report


def samples(dest):
    from PIL import ImageDraw

    from .feedback import _font

    dest = Path(dest)
    board = Image.new("RGB", (1068, 364), "#0d1c28")
    draw = ImageDraw.Draw(board)
    draw.text((22, 14), "MATERIAL STUDY    /    32 x 24 PX", font=_font(19), fill="#e4f4f2")
    report = {"format": "entitystudio.swatches/1", "presets": {}, "controls": {}}
    for i, name in enumerate(materials.PRESETS):
        cfg = materials.parameters(name, seed=42)
        patch = materials.paint((32, 24), cfg)
        patch.save(dest / (name + ".png"))
        report["presets"][name] = materials.diagnose(patch, cfg)
        x = 22 + i * 208
        board.paste(patch.resize((192, 144), Image.Resampling.NEAREST), (x, 52))
        draw.text((x, 205), name.upper(), font=_font(16), fill="#a2ddd8")
        for j, c in enumerate(cfg["palette"] + cfg["reserved"]):
            draw.rectangle((x + 38 * j, 234, x + 38 * j + 34, 255), fill=c)
    for i, name in enumerate(("solid", "scatter", "cluster", "protected")):
        img = Image.new("RGBA", (16, 16), "#1c5964")
        mask = Image.new("L", img.size)
        if name == "scatter":
            for x in range(2, 14, 3):
                for y in range(2, 14, 3):
                    img.putpixel((x, y), (124, 252, 207, 255))
        elif name == "cluster":
            img.paste("#7cfccf", (6, 6, 10, 10))
        elif name == "protected":
            img.putpixel((8, 8), (255, 255, 255, 255))
            mask.putpixel((8, 8), 255)
        img.save(dest / (name + ".png"))
        stats, heat, skipped = region(img, mask=mask)
        heat.save(dest / (name + ".heat.png"))
        report["controls"][name] = {**stats.metrics(), **skipped}
        x = 22 + 260 * i
        board.paste(img.resize((64, 64), Image.Resampling.NEAREST), (x, 280))
        draw.text((x + 78, 287), name.upper(), font=_font(15), fill="#f4f9fa")
        draw.text((x + 78, 312), f"{stats.single} isolated", font=_font(14), fill="#9cb9cc")
    board.save(dest / "swatches.png")
    return report
