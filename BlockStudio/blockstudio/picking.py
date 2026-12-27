"""Portable per-image visibility records. No browser or current source file needed to query."""

from __future__ import annotations

import hashlib
import io
import math
import struct
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

from .common import dumps, integer, loads, require
from .history import History
from .state import STEPS, add, pos, scale, within

FORMAT = "blockstudio.pick/1"
RUN = struct.Struct("<III")
AXES = (*STEPS, (0, 1, 0), (0, -1, 0))


def _write(archive, key, data):
    info = zipfile.ZipInfo(key)
    info.create_system = 3
    info.external_attr = 0o600 << 16
    archive.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=4)


def snapshot(scene):
    """One index per render batch. Each view receives its own copy for portability."""
    states = sorted({c.state for c in scene.grid.values()}, key=str)
    slots = {state: i for i, state in enumerate(states)}
    owners = ["", *scene.groups]
    groups = {s: i for i, s in enumerate(owners)}
    operations = list(scene.operations)
    indices = {s: i for i, s in enumerate(operations)}
    palette = []
    for state in states:
        info = scene.catalog.physical(state)
        palette.append(
            {
                "id": state.id,
                "state": str(state),
                "properties": dict(state.properties),
                "resolved": info["state"],
                "name": info.get("name", state.id),
                "kind": "air" if state.air else "block",
            }
        )
    parts = defaultdict(list)
    for (x, y, z), c in scene.grid.items():
        bucket = parts[x // 16, y // 16, z // 16]
        # 12-bit linear index inside a 16-cube, independent of project size.
        row = [
            (y % 16) * 256 + (z % 16) * 16 + x % 16,
            slots[c.state],
            groups[c.group],
            indices.get(c.node, -1),
        ]
        if c.generated:
            row.append(indices[c.generated])
        bucket.append(row)
    doc = {
        "format": FORMAT,
        "scene": scene.id,
        "revision": History.digest(scene.source),
        "project_revision": scene.project_revision,
        "dependencies": scene.dependencies,
        "size": scene.size,
        "origin": scene.origin,
        "palette": palette,
        "groups": [{"path": g, **scene.groups.get(g, {"uid": "", "source": "nodes"})} for g in owners],
        "operations": [scene.operations[k] for k in operations],
    }
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as z:
        _write(z, "scene.json", dumps(doc))
        for (x, y, z0), rows in sorted(parts.items()):
            _write(z, f"cells/{x}_{y}_{z0}", dumps(sorted(rows)))
    return stream.getvalue()


def sidecar(index, png, raw, camera):
    stream = io.BytesIO(index)
    info = {"sha256": hashlib.sha256(png).hexdigest(), "camera": camera}
    require(raw and len(raw) % RUN.size == 0, "Bad ID buffer", "renderer")
    with zipfile.ZipFile(stream, "a") as z:
        _write(z, "frame.json", dumps(info))
        _write(z, "pixels", raw)
    return stream.getvalue()


class PickMap:
    """Pixel (0,0) is top-left. Load only the chunks touched by a query."""

    def __init__(self, image):
        self.image = Path(image)
        self.path = self.image.with_suffix(".bspick")
        require(
            self.path.is_file(),
            "No matching .bspick sidecar. Render the image again.",
            "missing_pick",
            path=str(self.path),
        )
        self.archive = zipfile.ZipFile(self.path)
        try:
            self.frame = loads(self._read("frame.json", 1 << 20))
            require(
                hashlib.sha256(self.image.read_bytes()).hexdigest() == self.frame["sha256"],
                "PNG changed since rendering. Use original unscaled PNG coordinates.",
                "stale_image",
            )
            doc = self.doc = loads(self._read("scene.json", 128 << 20))
            require(doc["format"] == FORMAT, "Unknown pick index", "version")
            self.size = pos(doc["size"], lo=1, hi=1024)
            self.origin = pos(doc["origin"])
            camera = self.frame["camera"]
            self.width = integer(camera["width"], 1, 4096)
            self.height = integer(camera["height"], 1, 4096)
            self.rows = []
            self.pixels = self._read("pixels", self.width * self.height * RUN.size)
            require(len(self.pixels) % RUN.size == 0, "Truncated pixel runs", "pick")
            x = 0
            for k, (n, cell, _normal) in enumerate(RUN.iter_unpack(self.pixels)):
                if not x:
                    self.rows.append(k * RUN.size)
                x += n
                require(
                    n > 0 and x <= self.width and cell <= math.prod(self.size),
                    "Invalid pixel mapping",
                    "pick",
                )
                if x == self.width:
                    x = 0
            require(x == 0 and len(self.rows) == self.height, "Incomplete pixel mapping", "pick")
            self.rows.append(len(self.pixels))
            self.chunks = {}
        except Exception:
            self.close()
            raise

    def _read(self, key, limit):
        require(self.archive.getinfo(key).file_size <= limit, "Index entry too large", "pick")
        return self.archive.read(key)

    def __enter__(self):
        return self

    def close(self):
        self.archive.close()

    def __exit__(self, *args):
        self.close()

    def _block(self, p, full=True):
        result = {"pos": p, "world": add(p, self.origin)}
        if not within(p, self.size):
            return {**result, "kind": "outside"}
        x, y, z = p
        key = f"cells/{x // 16}_{y // 16}_{z // 16}"
        if key not in self.chunks:
            rows = loads(self._read(key, 1 << 20)) if key in self.archive.NameToInfo else []
            self.chunks[key] = {r[0]: r for r in rows}
        row = self.chunks[key].get((y % 16) * 256 + (z % 16) * 16 + x % 16)
        if row is None:
            return {**result, "kind": "untouched"}
        mat = self.doc["palette"][row[1]]
        group = self.doc["groups"][row[2]]
        if not full:
            return {**result, "state": mat["state"], "kind": mat["kind"], "group": group["path"]}
        ops = self.doc["operations"]
        return {
            **result,
            **mat,
            "group": group["path"],
            "component": group,
            "node": ops[row[3]] if row[3] >= 0 else None,
            "generated_by": ops[row[-1]] if row[-1] >= 0 else None,
        }

    def _summary(self):
        return {
            "scene": self.doc["scene"],
            "revision": self.doc["revision"],
            "image": str(self.image),
            "project_revision": self.doc.get("project_revision", self.doc["revision"]),
            "width": self.width,
            "height": self.height,
        }

    def _point(self, cell):
        sx, _, sz = self.size
        i = cell - 1
        return i % sx, i // (sx * sz), (i // sx) % sz

    def _range(self, x0, y0, x1, y1):
        integer(x0, 0, self.width - 1)
        integer(y0, 0, self.height - 1)
        integer(x1, x0, self.width - 1)
        integer(y1, y0, self.height - 1)
        for y in range(y0, y1 + 1):
            x = 0
            for k in range(self.rows[y], self.rows[y + 1], RUN.size):
                n, cell, normal = RUN.unpack_from(self.pixels, k)
                if x + n > x0 and cell:
                    yield max(x0, x), y, min(x + n, x1 + 1) - max(x, x0), cell, normal
                x += n
                if x > x1:
                    break

    def pick(self, x, y, *, radius=1, cube=False):
        integer(radius, 0, 8)
        base = {**self._summary(), "pixel": [x, y]}
        hit = next(self._range(x, y, x, y), None)
        if not hit:
            return {**base, "hit": False}
        p = self._point(hit[3])
        normal = [(((hit[4] >> k) & 1023) - 511) / 511 for k in (0, 10, 20)]
        length = math.hypot(*normal)
        require(length > 0.5, "Unknown surface normal", "pick")
        if cube:
            from itertools import product

            require(radius <= 3, "Cube queries support radius up to three", "limit")
            around = [q for q in product(range(-radius, radius + 1), repeat=3) if q != (0, 0, 0)]
        else:
            around = [tuple(d * r for d in axis) for r in range(1, radius + 1) for axis in AXES]
        return {
            **base,
            "hit": True,
            **self._block(p),
            "normal": [round(t / length, 6) for t in normal],
            "neighbors": [self._block(add(p, q), False) for q in around],
        }

    def region(self, x0, y0, x1, y1, *, limit=16):
        """Aggregate a visible image rectangle without returning thousands of blocks."""
        integer(limit, 1, 256)
        counts = Counter()
        samples = {}
        for x, y, n, c, _ in self._range(x0, y0, x1, y1):
            counts[c] += n
            if c not in samples or n > samples[c][0]:
                samples[c] = n, (x + n // 2, y)
        groups = Counter()
        for c, n in counts.items():
            groups[self._block(self._point(c), False)["group"]] += n
        return {
            **self._summary(),
            "region": [x0, y0, x1, y1],
            "blocks": len(counts),
            "pixels": sum(counts.values()),
            "groups": groups.most_common(limit),
            "matches": [
                {"pixel": samples[c][1], "pixels": n, **self._block(self._point(c))}
                for c, n in counts.most_common(limit)
            ],
        }

    def project(self, p, *, world=False):
        """Return a visible pixel inside a local or world voxel, or report occlusion."""
        p = add(pos(p), scale(self.origin, -1)) if world else pos(p)
        require(
            within(p, self.size),
            "Coordinate outside image's scene",
            "out_of_bounds",
            pos=p,
            world=add(p, self.origin),
        )
        x, y, z = p
        result = {**self._summary(), "pos": p, "world": add(p, self.origin)}
        wanted = 1 + (y * self.size[2] + z) * self.size[0] + x
        hits = [
            (i, j, n) for i, j, n, c, _ in self._range(0, 0, self.width - 1, self.height - 1) if c == wanted
        ]
        if not hits:
            return {**result, "visible": False, "pixels": 0}
        pixels = sum(row[2] for row in hits)
        center = sum(j * n for _, j, n in hits) / pixels
        i, j, n = max(hits, key=lambda row: (row[2], -abs(row[1] - center)))
        return {**result, "visible": True, "pixel": [i + n // 2, j], "pixels": pixels}


def pick(image, x, y, **options):
    with PickMap(image) as reader:
        return reader.pick(x, y, **options)
