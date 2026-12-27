"""Lossless chunk-aligned fixed volumes, independent compression and bounded local reads."""

import gzip
import io
import re
import struct
from collections import OrderedDict
from pathlib import Path

from studio_common.exchange import local
from studio_common.project import MB, read, sha

from .fixed import MAX, Volume, check, settings
from .record import chunks, dump


def load_blob(root, key, size=8 * MB):
    check(type(key) is str and re.fullmatch("[a-f0-9]{64}", key), "Invalid tile key")
    src = local(root, "tiles/" + key + ".gz")
    check(src.stat().st_size <= size + 65536, "Tile too large")
    data = src.read_bytes()
    check(sha(data) == key, "Corrupt tile " + key)
    with gzip.GzipFile(fileobj=io.BytesIO(data)) as f:
        plain = f.read(size + 1)
    check(len(plain) <= size, "Tile too large after decoding")
    return plain


class Cache:
    def __init__(self, limit=16):
        check(1 <= limit <= 512, "Invalid cache size")
        self.limit = limit
        self.data = OrderedDict()
        self.loads = 0

    def get(self, key, load):
        if key in self.data:
            self.data.move_to_end(key)
        else:
            self.data[key] = load()
            self.loads += 1
            while len(self.data) > self.limit:
                self.data.popitem(last=False)
        return self.data[key]


def tile_bounds(origin, size):
    x, _, z = origin
    w, _, d = size
    return x, z, x + w - 1, z + d - 1


def partition(source, output, files):
    check(source.suffix == ".nbt" and source.stat().st_size <= MAX, "Expected compact map NBT")
    raw = source.read_bytes()
    volume = Volume(raw)
    cfg = settings(volume, read(files["settings"]) if "settings" in files else {})
    ox, oy, oz = volume.origin
    w, h, d = volume.size
    meta = {
        "format": "world-tiles/1",
        "id": cfg["id"],
        "origin": volume.origin,
        "size": volume.size,
        "palette": volume.palette,
        "source": sha(raw),
        "settings": cfg,
        "tiles": [],
    }
    previous = Tiles(files["previous"]) if "previous" in files else None
    if previous:
        check(
            all(meta[k] == previous.meta[k] for k in ("id", "origin", "size", "palette")),
            "Cannot reuse a different map layout or palette",
        )
    changed = set()
    folder = output / "tiles"
    output.mkdir(parents=True, exist_ok=False)
    folder.mkdir()
    for cx, cz in chunks(*tile_bounds(volume.origin, volume.size)):
        # Zero-pad boundary columns for addressing only. Never sample them as map data.
        buf = bytearray(256 * h)
        high = []
        for z in range(max(oz, cz * 16), min(oz + d, cz * 16 + 16)):
            for x in range(max(ox, cx * 16), min(ox + w, cx * 16 + 16)):
                start = ((z - oz) * w + x - ox) * h
                offset = ((z % 16) * 16 + x % 16) * h
                buf[offset : offset + h] = volume.vox[start : start + h]
                k = volume.mask.rfind(b"\1", start, start + h)
                if k >= 0:
                    high.append(oy + k - start)
        rawHash = sha(buf)
        prev = previous.table.get((cx, cz)) if previous else None
        if prev and prev["data"] == rawHash:
            packed = local(previous.root, "tiles/" + prev["sha256"] + ".gz").read_bytes()
            check(
                sha(packed) == prev["sha256"] and load_blob(previous.root, prev["sha256"], 256 * h) == buf,
                "Cannot reuse corrupt tile",
            )
        else:
            changed.add((cx, cz))
            packed = gzip.compress(buf, compresslevel=5, mtime=0)
        key = sha(packed)
        dest = folder / (key + ".gz")
        if not dest.exists():
            dest.write_bytes(packed)
        meta["tiles"].append(
            {
                "cx": cx,
                "cz": cz,
                "sha256": key,
                "data": rawHash,
                "high": max(high, default=None),
                "low": min(high, default=None),
            }
        )
    dirty = {(x + i, z + j) for x, z in changed for i in (-1, 0, 1) for j in (-1, 0, 1)}
    dirty.intersection_update(chunks(*tile_bounds(volume.origin, volume.size)))
    meta["dirty"] = sorted(dirty)
    meta["changed"] = sorted(changed)
    dump(output / "index.json", meta)
    # One pixel per chunk, highest solid surface. Transparent holes are dark.
    sx, sz = ox // 16, oz // 16
    width = (ox + w - 1) // 16 - sx + 1
    height = (oz + d - 1) // 16 - sz + 1
    svg = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" shape-rendering="crispEdges">'
    ]
    for row in meta["tiles"]:
        top = row["high"]
        color = (
            "#152339"
            if top is None
            else f"hsl({172 - int((top - oy) * 126 / h)},55%,{25 + int((top - oy) * 55 / h)}%)"
        )
        svg.append(
            f'<rect x="{row["cx"] - sx}" y="{row["cz"] - sz}" width="1" height="1" fill="{color}"><title>{row["cx"]}, {row["cz"]} / Y {top}</title></rect>'
        )
    (output / "overview.svg").write_text("".join(svg) + "</svg>", encoding="utf8")
    return {
        "index": str(output / "index.json"),
        "tiles": len(meta["tiles"]),
        "changed": len(changed),
        "dirty": len(dirty),
        "source": meta["source"],
    }


class Tiles:
    def __init__(self, path, limit=16):
        path = Path(path)
        self.meta = read(path)
        m = self.meta
        check(m["format"] == "world-tiles/1", "Expected world-tiles/1")
        self.root = path.parent
        self.origin = self.meta["origin"]
        self.palette = m["palette"]
        self.size = m["size"]
        check(
            len(self.size) == 3 and all(type(v) is int and v > 0 for v in self.size) and self.size[1] <= 2048,
            "Invalid size",
        )
        self.table = {(r["cx"], r["cz"]): r for r in m["tiles"]}
        x, z, u, v = tile_bounds(self.origin, self.size)
        check(
            len(self.table) == len(m["tiles"]) == ((u // 16 - x // 16 + 1) * (v // 16 - z // 16 + 1)),
            "Incomplete tile manifest",
        )
        self.cache = Cache(limit)

    def column(self, x, z):
        ox, _oy, oz = self.origin
        w, h, d = self.size
        if not (ox <= x < ox + w and oz <= z < oz + d):
            return None
        k = x // 16, z // 16

        def load():
            row = self.table[k]
            buf = load_blob(self.root, row["sha256"], h * 256)
            check(
                len(buf) == 256 * h and sha(buf) == row["data"] and max(buf) < len(self.palette),
                "Invalid voxel tile",
            )
            return buf

        block = self.cache.get(k, load)
        start = (z % 16 * 16 + x % 16) * h
        return block[start : start + h]


def compact(size, palette, data):
    def string(s):
        raw = s.encode("utf8")
        return struct.pack(">H", len(raw)) + raw

    return gzip.compress(
        b"\x0a\0\0\x08"
        + string("Format")
        + string("studio-window/1")
        + b"\x0b"
        + string("Size")
        + struct.pack(">4i", 3, *size)
        + b"\x09"
        + string("Palette")
        + struct.pack(">Bi", 8, len(palette))
        + b"".join(map(string, palette))
        + b"\x07"
        + string("Voxels")
        + struct.pack(">i", len(data))
        + data
        + b"\0",
        mtime=0,
    )


def window(source, output, bounds):
    import tempfile

    from .fixed import build

    store = Tiles(source)
    x, z, u, v = bounds
    h = store.size[1]
    check(
        1 <= u - x + 1 <= 512 and 1 <= v - z + 1 <= 512 and (u - x + 1) * (v - z + 1) * h < MAX - MB,
        "Expected a window within 47 MiB and 512x512",
    )
    check(store.column(x, z) is not None and store.column(u, v) is not None, "Outside map")
    width = u - x + 1
    data = bytearray(width * (v - z + 1) * h)
    for cx, cz in chunks(*bounds):
        for b in range(max(z, cz * 16), min(v + 1, cz * 16 + 16)):
            for a in range(max(x, cx * 16), min(u + 1, cx * 16 + 16)):
                offset = ((b - z) * width + a - x) * h
                data[offset : offset + h] = store.column(a, b)
    original = store.meta["settings"]

    def inside(p):
        return x <= p[0] <= u and z <= p[2] <= v

    with tempfile.TemporaryDirectory() as temp:
        src = Path(temp) / "window.nbt"
        src.write_bytes(compact([u - x + 1, h, v - z + 1], store.palette, data))
        cfg = Path(temp) / "settings.json"
        dump(
            cfg,
            {
                "origin": [x, store.origin[1], z],
                "id": store.meta["id"],
                "height": original["height"],
                "looks": original["looks"],
                "spawn": original["spawn"] if inside(original["spawn"]) else None,
                "portals": {name: p for name, p in original["portals"].items() if inside(p)},
                "supports": [p for p in original["supports"] if inside(p)],
                "clearance": {
                    name: box for name, box in original["clearance"].items() if all(inside(p) for p in box)
                },
            },
        )
        result = build(src, output, {"settings": cfg})
    return {**result, "tileLoads": store.cache.loads, "scope": "local crop only"}
