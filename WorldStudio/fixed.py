"""Fixed palette worlds. Coordinates are world XYZ, bytes are unsigned in Z/X/Y order."""

from __future__ import annotations

import base64
import gzip
import heapq
import io
import math
import re
import struct
import sys
import zlib
from array import array
from pathlib import Path

from studio_common.notice import licensed_html
from studio_common.project import MB, StudioError, encode, fresh, read, save, sha

MAX = 48 * MB
AIR = {"minecraft:air", "minecraft:cave_air", "minecraft:void_air"}
LOOKS = [
    {"sky": "#82bade", "fog": "#d9e8da", "ambient": "#ffedce", "density": 0.22},
    {"sky": "#172843", "fog": "#746798", "ambient": "#b3dafa", "density": 0.48},
]


def check(ok, message):
    if not ok:
        raise StudioError(message, "fixed")


def xyz(point):
    return (
        type(point) is list
        and len(point) == 3
        and all(type(n) is int and -30000000 <= n <= 30000000 for n in point)
    )


class Volume:
    """Read compact map NBT directly, avoiding a Python integer object for every byte."""

    def __init__(self, raw):
        try:
            if raw.startswith(b"\x1f\x8b"):
                with gzip.GzipFile(fileobj=io.BytesIO(raw)) as f:
                    raw = f.read(MAX + 1)
            check(len(raw) <= MAX, "Map exceeds 48 MiB uncompressed")
            stream = io.BytesIO(raw)

            def take(n):
                check(0 <= n <= MAX, "Invalid NBT field size")
                b = stream.read(n)
                check(len(b) == n, "Truncated map NBT")
                return b

            def count():
                return struct.unpack(">i", take(4))[0]

            def string():
                return take(struct.unpack(">H", take(2))[0]).decode("utf8")

            check(take(1) == b"\x0a", "Expected NBT compound")
            string()
            fields = {}
            while (kind := take(1)[0]) != 0:
                k = string()
                check(k not in fields, "Duplicate NBT key")
                if (kind, k) == (8, "Format"):
                    value = string()
                elif (kind, k) == (11, "Size"):
                    check(count() == 3, "Size must be an int array [x,y,z]")
                    value = list(struct.unpack(">iii", take(12)))
                elif (kind, k) == (9, "Palette"):
                    check(take(1)[0] == 8, "Expected palette of block-state strings")
                    n = count()
                    check(1 <= n <= 65536, "Palette must have 1–65536 states")
                    value = [string() for _ in range(n)]
                elif kind == 7 and k in ("Voxels", "Voxels16"):
                    value = take(count())
                else:
                    raise StudioError("Expected compact ZXY map NBT. Unsupported field " + k)
                fields[k] = value
            check(
                not stream.read(1) and len(fields) == 4 and {"Format", "Palette", "Size"} <= fields.keys(),
                "Incomplete or trailing map NBT",
            )
        except (UnicodeError, EOFError, gzip.BadGzipFile, zlib.error, struct.error) as exc:
            raise StudioError("Invalid map NBT") from exc
        self.palette = fields["Palette"]
        self.size = fields["Size"]
        self.wide = "Voxels16" in fields
        if self.wide:
            check(len(fields["Voxels16"]) % 2 == 0, "Truncated 16-bit indices")
            self.vox = array("H", fields["Voxels16"])
            if sys.byteorder != "big":
                self.vox.byteswap()
        else:
            check(len(self.palette) <= 256, "More than 256 states require Voxels16")
            self.vox = fields["Voxels"]
        self.format = fields["Format"]
        check(
            all(1 <= d <= 2048 for d in self.size) and math.prod(self.size) == len(self.vox),
            "Wrong voxel dimensions",
        )
        check(
            self.palette[0] == "minecraft:air" and max(self.vox) < len(self.palette),
            "Missing air or invalid palette index",
        )
        check(all(s and len(s) <= 1024 for s in self.palette), "Invalid block state")

        def material(s):
            k = s.split("[")[0]
            return 0 if k in AIR else (2 if k in ("minecraft:water", "minecraft:lava") else 1)

        self.material = [material(s) for s in self.palette]
        self.mask = (
            bytes(map(self.material.__getitem__, self.vox))
            if self.wide
            else self.vox.translate(bytes(self.material).ljust(256, b"\0"))
        )
        x, _y, z = self.size
        self.origin = [-(x // 2), 0, -(z // 2)]

    def index(self, point):
        x, y, z = (v - o for v, o in zip(point, self.origin, strict=True))
        w, h, d = self.size
        return (z * w + x) * h + y if 0 <= x < w and 0 <= y < h and 0 <= z < d else None

    def at(self, p):
        i = self.index(p)
        return None if i is None else self.palette[self.vox[i]]

    def components(self, air, support):
        """6-neighbour connectivity over vertical runs. Skip open air or anchored solids."""
        w, h, d = self.size
        check(w * d <= 1_500_000, "Too many map columns")
        pattern = re.compile(b"\0+" if air else b"\1+")
        parents = array("i")
        counts = array("I")
        cells = array("I")
        anchor = bytearray()
        prior = [[] for _ in range(w)]
        pins = {self.index(p) for p in support}

        def root(i):
            while i != parents[i]:
                parents[i] = parents[parents[i]]
                i = parents[i]
            return i

        def join(active, other):
            a = b = 0
            while a < len(active) and b < len(other):
                lo, hi, i = active[a]
                left, right, j = other[b]
                if lo < right and left < hi:
                    u, v = root(i), root(j)
                    if u != v:
                        if counts[u] < counts[v]:
                            u, v = v, u
                        parents[v] = u
                        counts[u] += counts[v]
                        anchor[u] |= anchor[v]
                a += hi <= right
                b += right <= hi

        for z in range(d):
            left = []
            for x in range(w):
                start = (z * w + x) * h
                active = []
                for run in pattern.finditer(self.mask, start, start + h):
                    lo, hi = run.start() - start, run.end() - start
                    i = len(parents)
                    check(i < 3_000_000, "Map exceeds connected-run limit")
                    parents.append(i)
                    counts.append(hi - lo)
                    cells.append(start + lo)
                    edge = lo == 0 or (air and (hi == h or x in (0, w - 1) or z in (0, d - 1)))
                    anchor.append(edge or (not air and any(start + lo <= p < start + hi for p in pins)))
                    active.append((lo, hi, i))
                for other in (left, prior[x]):
                    join(active, other)
                prior[x] = left = active
        if not air and not pins and parents:
            anchor[root(max(range(len(counts)), key=counts.__getitem__))] = 1
        groups = [i for i in range(len(counts)) if parents[i] == i and not anchor[i]]

        def detail(i):
            col, y = divmod(cells[i], h)
            z, x = divmod(col, w)
            p = [a + b for a, b in zip((x, y, z), self.origin)]
            return {"volume": counts[i], "point": p, "state": self.at(p)}

        return {
            "count": len(groups),
            "blocks": sum(counts[i] for i in groups),
            "largest": [detail(i) for i in heapq.nlargest(64, groups, key=counts.__getitem__)],
        }

    def audit(self, doc, structure=None):
        x0, z0, x1, z1 = doc["border"]

        def inside(p):
            return self.index(p) is not None and x0 <= p[0] <= x1 and z0 <= p[2] <= z1

        def marker(p):
            x, y, z = p
            hits = [self.index([x, y + dy, z]) for dy in (-1, 0, 1)]
            state = "clear"
            if not inside(p) or None in hits:
                state = "outside"
            elif self.mask[hits[0]] != 1:
                state = "unsupported"
            elif self.mask[hits[1]] or self.mask[hits[2]]:
                state = "occupied"
            return {"point": p, "status": state, "feet": self.at(p)}

        checks = {k: marker(p) for k, p in {"spawn": doc["spawn"], **doc["portals"]}.items()}
        result = {
            "points": checks,
            "collisions": [],
            "cavities": self.components(True, []),
            "detached": self.components(False, doc["supports"]),
        }

        def inspect(name, points):
            record = {"name": name, "samples": 0, "overlap": 0, "outside": 0, "examples": []}
            for p in points:
                record["samples"] += 1
                i = self.index(p)
                if not inside(p):
                    record["outside"] += 1
                elif self.mask[i]:
                    record["overlap"] += 1
                else:
                    continue
                if len(record["examples"]) < 24:
                    record["examples"].append({"point": p, "state": self.at(p)})
            result["collisions"].append(record)

        for label, (a, b) in doc["clearance"].items():
            inspect(
                label,
                (
                    [x, y, z]
                    for z in range(a[2], b[2] + 1)
                    for x in range(a[0], b[0] + 1)
                    for y in range(a[1], b[1] + 1)
                ),
            )
        if structure:
            from studio_common import nbt

            check(structure.stat().st_size < 16 * MB, "Structure exceeds 16 MiB")
            obj = nbt.decode(structure.read_bytes())
            states = obj.get("palette", [])
            blocks = obj.get("blocks")
            check(
                type(states) is list and states and type(blocks) is list,
                "Expected vanilla structure NBT with palette and blocks",
            )

            def solid():
                for block in blocks:
                    n = block["state"]
                    check(
                        xyz(block["pos"]) and type(n) is int and 0 <= n < len(states),
                        "Invalid structure block",
                    )
                    if states[n]["Name"] not in AIR | {"minecraft:structure_void"}:
                        yield [u + v for u, v in zip(doc["placement"], block["pos"])]

            inspect(structure.name, solid())
        return result


def settings(volume, cfg, *, tiled=False):
    check(type(cfg) is dict, "Settings must be an object")
    origin = cfg.get("origin", volume.origin)
    check(xyz(origin), "Invalid origin")
    volume.origin = origin
    w, h, d = volume.size
    x, y, z = origin
    defaults = {
        "origin": origin,
        "id": "studio:fixed",
        "height": math.ceil(h / 16) * 16,
        "border": [x, z, x + w - 1, z + d - 1],
        "spawn": None,
        "portals": {},
        "supports": [],
        "clearance": {},
        "placement": origin,
        "looks": LOOKS,
    }
    check(not cfg.keys() - defaults.keys(), "Unknown fixed-world settings")
    out = {**defaults, **cfg}
    check(tiled or w * d <= 1_500_000, "Too many map columns")
    if out["spawn"] is None and not tiled:
        # Try a dry column with two empty cells before asking for a manual correction.
        result = None
        best = w + d
        for col in range(w * d):
            dist = abs(col % w - w // 2) + abs(col // w - d // 2)
            if dist >= best:
                continue
            pos = volume.mask.rfind(b"\1\0\0", col * h, (col + 1) * h)
            if pos >= 0:
                result = [x + col % w, y + pos % h + 1, z + col // w]
                best = dist
                if not best:
                    break
        out["spawn"] = result or [x + w // 2, y, z + d // 2]
    check(
        (xyz(out["spawn"]) or (tiled and out["spawn"] is None)) and xyz(out["placement"]),
        "Missing XYZ position",
    )
    check(
        isinstance(out["id"], str) and re.fullmatch(r"[a-z0-9_.-]+:[a-z0-9_./-]+", out["id"]),
        "Invalid dimension ID",
    )
    check(
        type(out["height"]) is int and h <= out["height"] <= 4096 and out["height"] % 16 == 0,
        "Invalid build height",
    )
    border = out["border"]
    check(
        type(border) is list
        and len(border) == 4
        and all(type(n) is int for n in border)
        and x <= border[0] <= border[2] < x + w
        and z <= border[1] <= border[3] < z + d,
        "Border must be inside the map",
    )
    check(
        type(out["portals"]) is dict
        and "spawn" not in out["portals"]
        and len(out["portals"]) <= 64
        and all(xyz(p) and n.strip() for n, p in out["portals"].items()),
        "Invalid portals",
    )
    check(type(out["supports"]) is list and len(out["supports"]) <= 64, "Expected support points")
    for p in out["supports"]:
        if tiled:
            check(
                xyz(p) and x <= p[0] < x + w and y <= p[1] < y + h and z <= p[2] < z + d,
                "Support outside atlas",
            )
            continue
        check(
            xyz(p) and volume.index(p) is not None and volume.mask[volume.index(p)] == 1,
            "Support must be a non-fluid block",
        )
    check(type(out["clearance"]) is dict and len(out["clearance"]) <= 64, "Expected clearance boxes")
    cells = 0
    for box in out["clearance"].values():
        check(
            isinstance(box, list) and len(box) == 2 and all(xyz(p) for p in box), "Expected [[x,y,z],[x,y,z]]"
        )
        spans = [b - a + 1 for a, b in zip(*box)]
        check(min(spans) > 0, "Reversed box")
        cells += math.prod(spans)
    check(cells <= 4_000_000, "Clearance boxes exceed four million cells")
    check(isinstance(out["looks"], list) and len(out["looks"]) == 2, "Two environments required")
    for v in out["looks"]:
        check(
            type(v) is dict
            and set(v) == set(LOOKS[0])
            and type(v["density"]) in (int, float)
            and 0 <= v["density"] <= 1
            and all(
                type(v[k]) is str and re.fullmatch(r"#[0-9a-fA-F]{6}", v[k])
                for k in ("sky", "ambient", "fog")
            ),
            "Invalid environment",
        )
    return out


def build(source, output, files):
    check(
        source.suffix.lower() == ".nbt" and source.is_file() and source.stat().st_size <= MAX,
        "Expected compact map NBT",
    )
    raw = source.read_bytes()
    v = Volume(raw)
    opts = settings(v, read(files["settings"]) if "settings" in files else {})
    findings = v.audit(opts, files.get("structure"))
    info = {
        "format": "world-fixed/2" if v.wide else "world-fixed/1",
        "indexBits": 16 if v.wide else 8,
        "schema": v.format,
        "size": v.size,
        "palette": v.palette,
        "materials": v.material,
        "file": "map.nbt",
        "sha256": sha(raw),
        "layout": "ZXY",
        "nonAir": len(v.vox) - v.mask.count(0),
        "settings": opts,
    }
    pixels = v.vox
    if v.wide and sys.byteorder != "big":
        pixels = pixels[:]
        pixels.byteswap()
    data = encode(
        {"map": info, "audit": findings, "vox": base64.b64encode(gzip.compress(pixels, mtime=0)).decode()}
    )
    html = (
        Path(__file__)
        .with_name("fixed.html")
        .read_text("utf8")
        .replace("/*VOLUME*/{}", data.replace("<", r"\u003c"))
    )
    output.mkdir(parents=True, exist_ok=False)
    fresh(output / "map.nbt", raw)
    save(output / "dimension.json", info)
    save(output / "settings.json", opts)
    save(output / "audit.json", findings)
    fresh(output / "index.html", licensed_html(html).encode("utf8"))
    return {
        "directory": str(output),
        "map": info["sha256"],
        "size": v.size,
        "nonAir": info["nonAir"],
        "cavities": findings["cavities"]["count"],
        "detached": findings["detached"]["count"],
        "points": findings["points"],
        "overlap": sum(r["overlap"] for r in findings["collisions"]),
        "outside": sum(r["outside"] for r in findings["collisions"]),
    }
