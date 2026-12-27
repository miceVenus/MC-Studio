"""Read WorldStudio's X-fast RLE terrain as an immutable reference, never as template writes."""

from __future__ import annotations

import hashlib
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType

from .analysis import _png
from .common import dumps, integer, save
from .physics import FLUIDS
from .state import AIR, pos
from .web_io import check, context, fail, read_doc, sha256, verify_dependencies

GRID = "studio-grid/1"
SOURCE = "web-grid-source/1"
GRID_KEYS = "format source dimension seed size step x0 z0 minY maxY sea noiseY biomes blocks biome columns noise layerY".split()
SOURCE_TYPES = ("reference", "vanilla-1.21.1-base", "external")
RESERVED = {
    "constructor",
    "prototype",
    "natural",
    "hazard",
    "height",
    "biome",
    "surface",
    "solid",
    "caves",
    "ore",
}
RESOURCE = re.compile(r"[a-z][a-z0-9_.-]*:[a-z0-9_-]+(?:[/.][a-z0-9_-]+)*")
SEED = re.compile(r"-?(0|[1-9][0-9]{0,18})")
NOISE = re.compile(r"[a-z][a-z0-9_.-]{0,63}")
RESAMPLE = "Request a complete, matching studio-grid/1 sample from WorldStudio. Do not fill gaps with air."


def _seed(value, file="grid.json"):
    if isinstance(value, str) and SEED.fullmatch(value) and -(1 << 63) <= int(value) < (1 << 63):
        return str(int(value))
    if type(value) is int and -(1 << 53) < value < (1 << 53):
        return str(value)
    fail(
        file,
        "seed",
        "signed 64-bit decimal string or lossless JSON integer",
        value,
        "Use a decimal string for large seeds to prevent rounding.",
        "grid_seed",
    )


def _integer(file, field, n, lo, hi):
    if type(n) is not int or not lo <= n <= hi:
        fail(file, field, f"integer in [{lo},{hi}]", n, RESAMPLE, "grid_range")
    return n


def _array(file, key, seq, size):
    if not isinstance(seq, (tuple, list)) or len(seq) != size:
        fail(
            file,
            key,
            f"array with {size} entries",
            len(seq) if isinstance(seq, (list, tuple)) else type(seq).__name__,
            RESAMPLE,
            "grid_incomplete",
        )


def _resource(file, key, v):
    if not isinstance(v, str) or len(v) > 120 or not RESOURCE.fullmatch(v):
        fail(file, key, "WorldStudio resource ID", v, RESAMPLE, "grid_resource")


def _validate(doc, file):
    if not isinstance(doc, dict):
        fail(file, "$", "grid object", type(doc).__name__, RESAMPLE)
    check(file, "format", GRID, doc.get("format"), RESAMPLE, "version")
    for k in doc:
        if k not in GRID_KEYS:
            fail(
                file,
                k,
                "studio-grid/1 fields only",
                k,
                "Put extra provenance in a web-grid-source/1 sidecar.",
            )
    for k in GRID_KEYS[:-1]:
        if k not in doc:
            fail(file, k, "required grid field", None, RESAMPLE, "grid_incomplete")
    if doc["source"] not in SOURCE_TYPES:
        fail(file, "source", SOURCE_TYPES, doc["source"], RESAMPLE)
    _resource(file, "dimension", doc["dimension"])
    _seed(doc["seed"], file)

    def num(key, lo, hi):
        return _integer(file, key, doc[key], lo, hi)

    n = num("size", 4, 512) ** 2
    num("step", 1, 4096)
    for key in ("x0", "z0"):
        num(key, -30_000_000, 30_000_000)
    lo = num("minY", -8192, 8191)
    hi = num("maxY", lo + 1, 8192)
    for key in ("sea", "noiseY"):
        num(key, -8192, 8192)
    for key in ("blocks", "biomes"):
        ids = doc[key]
        if not isinstance(ids, (list, tuple)) or not 1 <= len(ids) <= 4096:
            fail(file, key, "palette with 1 to 4096 entries", type(ids).__name__, RESAMPLE)
        for i, rid in enumerate(ids):
            _resource(file, f"{key}[{i}]", rid)
    _array(file, "biome", doc["biome"], n)
    _array(file, "columns", doc["columns"], n)
    total = 0
    for i, column in enumerate(doc["columns"]):
        _integer(file, f"biome[{i}]", doc["biome"][i], 0, len(doc["biomes"]) - 1)
        field = f"columns[{i}]"
        if not isinstance(column, (list, tuple)) or not column or len(column) % 2:
            fail(
                file,
                field,
                "pairs of inclusive end Y and block ID index",
                column,
                RESAMPLE,
                "grid_incomplete",
            )
        total += len(column)
        if total > 6_400_000:
            fail(
                file,
                field,
                "at most 6,400,000 RLE values per grid",
                total,
                "Split the sample into smaller grids.",
            )
        start = lo
        for j in range(0, len(column), 2):
            start = 1 + _integer(file, f"{field}[{j}]", column[j], start, hi - 1)
            _integer(file, f"{field}[{j + 1}]", column[j + 1], 0, len(doc["blocks"]) - 1)
        check(file, f"{field}[{len(column) - 2}]", hi - 1, column[-2], RESAMPLE, "grid_incomplete")
    noise = doc["noise"]
    if not isinstance(noise, dict) or len(noise) > 32:
        fail(file, "noise", "object with 0 to 32 layers", type(noise).__name__, RESAMPLE)
    for name, layer in noise.items():
        if not isinstance(name, str) or not NOISE.fullmatch(name) or name in RESERVED:
            fail(file, "noise", "non-reserved WorldStudio layer name", name, RESAMPLE)
        _array(file, "noise." + name, layer, n)
        for i, v in enumerate(layer):
            _integer(file, f"noise.{name}[{i}]", v, -(1 << 31), (1 << 31) - 1)
    layers = doc.get("layerY", {})
    if not isinstance(layers, dict):
        fail(file, "layerY", "mapping of layer name to Y", layers, RESAMPLE)
    for name, y in layers.items():
        if name not in noise:
            fail(file, "layerY." + str(name), "name of an existing noise layer", name, RESAMPLE)
        _integer(file, "layerY." + name, y, lo, hi - 1)


def _provenance(path, doc, sidecar, content):
    p = Path(sidecar)
    origin = read_doc(p, SOURCE)
    with context(p.name, hint=RESAMPLE):
        _resource(p.name, "id", origin.get("id"))
        if not isinstance(origin.get("revision"), str) or not origin["revision"].strip():
            fail(p.name, "revision", "nonempty revision", origin.get("revision"), RESAMPLE)
        if not path.resolve().is_relative_to(p.parent.resolve()):
            fail(p.name, "dependencies", "a relative path to the grid", path.name, RESAMPLE)
        key = path.resolve().relative_to(p.parent.resolve()).as_posix()
        deps = verify_dependencies(p.parent, origin, p.name, required=[key])
        check(p.name, "dependencies.grid.sha256", content, deps[key]["sha256"], RESAMPLE)
        if "gridSha256" in origin:
            check(p.name, "gridSha256", content, origin["gridSha256"], RESAMPLE)
        for field in ("source", "dimension", "size", "step", "x0", "z0", "minY", "maxY", "sea", "noiseY"):
            if field in origin:
                check(p.name, field, doc[field], origin[field], RESAMPLE)
        for field, expected in (
            ("state", "complete"),
            ("order", "x-fast"),
            ("missingColumns", 0),
            ("remaining", 0),
        ):
            if field in origin:
                check(p.name, field, expected, origin[field], RESAMPLE)
        if "columns" in origin:
            check(p.name, "columns", doc["size"] ** 2, origin["columns"], RESAMPLE)
        if "seed" in origin:
            check(p.name, "seed", _seed(doc["seed"]), _seed(origin["seed"], p.name), RESAMPLE)
        if "complete" in origin:
            check(p.name, "complete", True, origin["complete"], RESAMPLE)
        return origin["revision"]


@dataclass(frozen=True, slots=True)
class TerrainGrid:
    """Read-only, validated terrain. The public methods never mutate a scene, marker or NBT."""

    _data: MappingProxyType
    sha256: str
    provenance: str | None = None

    @classmethod
    def from_dict(cls, doc, *, dimension=None, seed=None):
        """Freeze a supplied grid as an independent reference. Large seeds must be decimal strings."""
        _validate(doc, "grid.json")
        raw = dumps(doc).encode("utf8")
        return cls._freeze(doc, "grid.json", dimension, seed, hashlib.sha256(raw).hexdigest(), None)

    @classmethod
    def read(cls, path, *, dimension=None, seed=None, provenance=None):
        """Read a complete sample and validate a supplied sidecar or the adjacent grid.json + source.json pair."""
        p = Path(path)
        if p.is_dir():
            p = p / "grid.json"
        if not p.is_file() and p.name == "grid.json" and (p.parent / "source.json").is_file():
            meta = read_doc(p.parent / "source.json", SOURCE)
            if meta.get("complete") is False:
                fail(
                    "source.json",
                    "complete",
                    True,
                    {
                        "state": meta.get("state"),
                        "missingColumns": meta.get("missingColumns"),
                        "remaining": meta.get("remaining"),
                        "known": False,
                    },
                    RESAMPLE,
                    "grid_incomplete",
                )
        doc = read_doc(p, GRID)
        _validate(doc, p.name)
        digest = sha256(p)
        if provenance is None and p.name == "grid.json" and (p.parent / "source.json").is_file():
            provenance = p.parent / "source.json"
        version = _provenance(p, doc, provenance, digest) if provenance else None
        return cls._freeze(doc, p.name, dimension, seed, digest, version)

    @classmethod
    def _freeze(cls, doc, file, dimension, seed, digest, version):
        if dimension is not None:
            check(file, "dimension", dimension, doc["dimension"], RESAMPLE, "grid_dimension")
        if seed is not None:
            check(file, "seed", _seed(seed), _seed(doc["seed"], file), RESAMPLE, "grid_seed")
        frozen = dict(doc)
        frozen["seed"] = _seed(doc["seed"], file)
        for k in ("blocks", "biome", "biomes"):
            frozen[k] = tuple(doc[k])
        frozen["columns"] = tuple(tuple(c) for c in doc["columns"])
        frozen["noise"] = MappingProxyType({k: tuple(v) for k, v in doc["noise"].items()})
        if "layerY" in doc:
            frozen["layerY"] = MappingProxyType(dict(doc["layerY"]))
        return cls(MappingProxyType(frozen), digest, version)

    def summary(self):
        d = self._data
        return {
            **{k: d[k] for k in GRID_KEYS[:12]},
            "sha256": self.sha256,
            "sourceRevision": self.provenance,
            "noiseLayers": list(d["noise"]),
            "layerY": dict(d.get("layerY", {})),
            "first": self.position(0),
            "last": self.position(len(d["columns"]) - 1),
            "sampleCount": len(d["columns"]),
            "space": "world",
            "readOnly": True,
            "collision": "blockIdOnly",
            "gaps": d["step"] > 1,
            "interpolation": False,
            "exportedToStructure": False,
        }

    def position(self, index):
        """Return world [x,z]. X varies first."""
        d = self._data
        i = integer(index, 0, len(d["columns"]) - 1)
        return [d["x0"] + (i % d["size"]) * d["step"], d["z0"] + (i // d["size"]) * d["step"]]

    def _lookup(self, x, z):
        d = self._data
        step = d["step"]
        dx, dz = integer(x) - d["x0"], integer(z) - d["z0"]
        extent = (d["size"] - 1) * step
        if min(dx, dz) < 0 or max(dx, dz) > extent:
            return None, "outside"
        if dx % step or dz % step:
            return None, "gap"
        return dx // step + d["size"] * (dz // step), None

    def _id(self, i, y):
        d = self._data
        if not d["minY"] <= y < d["maxY"]:
            return None
        column = d["columns"][i]
        lo, hi = 0, len(column) // 2
        while lo < hi:
            mid = (lo + hi) // 2
            if y <= column[mid * 2]:
                hi = mid
            else:
                lo = mid + 1
        return column[lo * 2 + 1]

    def block(self, world):
        """Return a block ID, or None for unsampled X/Z, gaps, or out-of-range Y. Air is explicit."""
        x, y, z = pos(world, lo=-(1 << 31), hi=(1 << 31) - 1)
        i, _ = self._lookup(x, z)
        idx = self._id(i, y) if i is not None else None
        return self._data["blocks"][idx] if idx is not None else None

    def probe(self, world):
        """Query one exact world cell, with sampling index and biome information."""
        x, y, z = pos(world, lo=-(1 << 31), hi=(1 << 31) - 1)
        i, reason = self._lookup(x, z)
        row = {"world": [x, y, z], "known": False}
        if i is None:
            return {**row, "reason": reason}
        idx = self._id(i, y)
        if idx is None:
            return {**row, "reason": "outside_y"}
        d = self._data
        return {
            **row,
            "known": True,
            "index": i,
            "blockIndex": idx,
            "block": d["blocks"][idx],
            "biome": d["biomes"][d["biome"][i]],
            "biomeY": d["noiseY"],
            "noise": {k: v[i] for k, v in d["noise"].items()},
        }

    def column(self, x, z, *, expand=False):
        """Get inclusive [start,end,index] runs and optionally each block from minY through maxY-1."""
        i, reason = self._lookup(x, z)
        if i is None:
            return {"x": x, "z": z, "known": False, "reason": reason}
        d = self._data
        start = d["minY"]
        runs = []
        column = d["columns"][i]
        for k in range(0, len(column), 2):
            end, idx = column[k : k + 2]
            runs.append([start, end, idx])
            start = end + 1
        result = {
            "x": x,
            "z": z,
            "index": i,
            "known": True,
            "minY": d["minY"],
            "maxY": d["maxY"],
            "runs": runs,
            "palette": {str(k): d["blocks"][k] for k in sorted({r[2] for r in runs})},
        }
        if expand:
            result["blocks"] = [d["blocks"][idx] for start, end, idx in runs for _ in range(start, end + 1)]
        return result

    def compare_nbt(self, path, origin, *, expected_sha256=None, limit=32):
        """Compare only written cells, including explicit air. Exact IDs do not imply matching block states."""
        from .compiler import compile_scene
        from .state import add
        from .templates import import_template

        integer(limit, 0, 256)
        origin = pos(origin)
        file = Path(path)
        with context(file.name):
            raw = file.read_bytes()
            digest = hashlib.sha256(raw).hexdigest()
            if expected_sha256 is not None:
                check(file.name, "sha256", expected_sha256, digest)
            scene = compile_scene(import_template(raw, "blockstudio:terrain_probe"))
        unknown = 0
        matches = 0
        issues = []
        for local, cell in scene.grid.items():
            world = add(local, origin)
            actual = self.block(world)
            if actual == cell.state.id:
                matches += 1
                continue
            if actual is None:
                unknown += 1
            if len(issues) < limit:
                issues.append(
                    {
                        "world": list(world),
                        "local": list(local),
                        "expected": cell.state.id,
                        "actual": actual,
                        "state": str(cell.state),
                        "reason": "unsampled" if actual is None else "different_id",
                    }
                )
        total = len(scene.grid)
        mismatched = total - matches - unknown
        return {
            "origin": list(origin),
            "size": list(scene.size),
            "sha256": digest,
            "gridSha256": self.sha256,
            "verified": total > 0 and total == matches,
            "scope": "writtenBlockIds",
            "records": total,
            "matched": matches,
            "mismatched": mismatched,
            "unknown": unknown,
            "issues": issues,
            "truncated": len(issues) < total - matches,
        }

    def map(self, output, *, y=None, projection=None, report=None, width=768):
        """Write a north-up XZ PNG. A hatch denotes gaps, never an interpolated cell."""
        d = self._data
        if y is not None:
            integer(y, d["minY"], d["maxY"] - 1)
        size = d["size"]
        pitch = min(d["step"], 4)
        scale = max(1, integer(width, 16, 4096) // (pitch * size))
        pitch *= scale
        w = (size - 1) * pitch + scale
        overlay = {}
        legend = {
            "air": "#132131",
            "terrain": "#749883",
            "gap": "#26384a",
            "water": "#387bbc",
            "lava": "#ff9454",
            "bearing": "#58bfa2",
            "bridge": "#6c94ca",
            "overhang": "#9580bf",
            "entrance": "#f8db79",
            "missing_support": "#f29554",
            "blocked_entrance": "#f35668",
            "entrance_drop": "#f390a8",
            "unknown": "#a6adba",
        }
        colors = {key: bytes.fromhex(hexcolor[1:]) for key, hexcolor in legend.items()}
        if projection:
            check("projection", "space", "world", projection.get("space"))
            if projection.get("dimension"):
                check("projection", "dimension", d["dimension"], projection["dimension"])
            for c in projection["foundation"]["columns"]:
                overlay[c["x"], c["z"]] = c["role"]
            for e in projection["entrances"]:
                for z in range(e["at"][2], e["to"][2] + 1):
                    for x in range(e["at"][0], e["to"][0] + 1):
                        overlay[x, z] = "entrance"
        if report:
            check("report", "gridSha256", self.sha256, report["gridSha256"])
            for issue in report["issues"]:
                if issue.get("world"):
                    x, _, z = issue["world"]
                    overlay[x, z] = issue["rule"]
        background = [b"\x26\x38\x4a", b"\x30\x42\x52"]

        def color(i):
            key = overlay.get(tuple(self.position(i)))
            if key:
                return colors[key]
            if y is not None:
                block = d["blocks"][self._id(i, y)]
            else:
                rle = d["columns"][i]
                block = next(
                    (
                        d["blocks"][rle[j]]
                        for j in range(len(rle) - 1, -1, -2)
                        if d["blocks"][rle[j]] not in AIR
                    ),
                    "minecraft:air",
                )
            if block in AIR:
                return colors["air"]
            if block in ("minecraft:water", "minecraft:lava"):
                return colors[block.split(":")[1]]
            if y is None:
                j = len(rle) - 1
                while d["blocks"][rle[j]] in AIR:
                    j -= 2
                h = max(-38, min(48, round((rle[j - 1] - d["sea"]) * 0.9)))
                return bytes(v + h for v in colors["terrain"])
            return colors["terrain"]

        def rows():
            for row in range(w):
                z, v = divmod(row, pitch)
                band = bytearray()
                for x in range(size):
                    bg = background[(x + z + row // scale) % 2]
                    band.extend((color(z * size + x) if v < scale else bg) * scale)
                    if x < size - 1:
                        band.extend(bg * (pitch - scale))
                yield bytes(band)

        save(output, _png(w, w, rows()))
        return {
            "output": str(output),
            "width": w,
            "height": w,
            "layer": y if y is not None else "surface",
            "originXZ": self.position(0),
            "north": "-Z",
            "samplePitchPx": pitch,
            "sampleSizePx": scale,
            "sampleStep": d["step"],
            "gapsCompressed": d["step"] > 4,
            "legend": legend,
        }


def assess_site(source, grid, origin, *, dimension, seed=None, instance_id=None, limit=128):
    """Screen declared supports and entrances against exact samples. This is not placement authority."""
    from .web import _projection

    plan, scene = _projection(source, origin, dimension=dimension, instance_id=instance_id)
    return _screen(plan, scene, grid, seed=seed, limit=limit)


def _screen(plan, scene, grid, *, seed, limit):
    integer(limit, 0, 4096)
    dimension = plan["dimension"]
    instance_id = plan.get("instanceId")
    d = grid.summary() if grid is not None else None
    if d:
        check("grid.json", "dimension", dimension, d["dimension"], RESAMPLE, "grid_dimension")
        if seed is not None:
            check("grid.json", "seed", _seed(seed), d["seed"], RESAMPLE, "grid_seed")
    result = {
        "structureId": plan["id"],
        "revision": plan["revision"],
        "instanceId": instance_id,
        "dimension": dimension,
        "space": "world",
        "origin": plan["origin"],
        "stage": "offline",
        "gridSha256": d["sha256"] if d else None,
        "source": d["source"] if d else None,
        "seed": d["seed"] if d else None,
        "step": d["step"] if d else None,
        "precision": "blockIdOnly",
        "requiresStateOrGameForCollision": True,
        "issues": [],
        "checkedColumns": 0,
        "skippedColumns": 0,
    }
    counts = Counter()

    def record(rule, uid, world, actual, hint):
        counts[rule] += 1
        if len(result["issues"]) < limit:
            result["issues"].append(
                {
                    "rule": rule,
                    "severity": "unknown" if rule == "unknown" else "error",
                    "markerUid": uid,
                    "world": list(world) if world is not None else None,
                    "actual": actual,
                    "hint": hint,
                }
            )

    foundation = plan["foundation"]
    if not d or d["step"] > 1:
        record("unknown", None, None, "missing grid" if not d else "coarse sampling", RESAMPLE)
    elif not foundation["zones"] and not plan["entrances"]:
        record("unknown", None, None, "no declared checks", "Declare a foundation or entrance region.")
    else:
        # The template wins where it explicitly writes a block or clears a cell. Terrain remains immutable.
        budget = 4_194_304

        def state(p):
            nonlocal budget
            budget -= 1
            if budget < 0:
                fail(
                    "geometry.json",
                    "foundation/entrances",
                    "up to 4194304 probes",
                    "larger area",
                    "Use smaller entrance and support masks.",
                    "limit",
                )
            local = tuple(v - o for v, o in zip(p, plan["origin"]))
            cell = scene.grid.get(local)
            if cell is not None:
                return cell.state.id
            return grid.block(p)

        def support(x, y, z, uid, drop, rule):
            for j in range(drop + 1):
                world = (x, y - 1 - j, z)
                block = state(world)
                if block is None or block in FLUIDS:
                    record("unknown", uid, world, block, RESAMPLE)
                    return
                if block not in AIR:
                    return
            record(
                rule,
                uid,
                (x, y - 1, z),
                {"airDepthAtLeast": drop + 1},
                "Review the support depth and terrain in WorldStudio.",
            )

        for col in foundation["columns"]:
            if col["role"] != "bearing":
                result["skippedColumns"] += 1
                continue
            result["checkedColumns"] += 1
            support(col["x"], col["bottom"], col["z"], col["markerUid"], col["maxDrop"], "missing_support")
        for box in plan["entrances"]:
            x0, y0, z0 = box["at"]
            x1, y1, z1 = box["to"]
            for z in range(z0, z1 + 1):
                for x in range(x0, x1 + 1):
                    result["checkedColumns"] += 1
                    for y in range(y0, y1 + 1):
                        world = (x, y, z)
                        block = state(world)
                        if block is None:
                            record("unknown", box["uid"], world, None, RESAMPLE)
                            break
                        if block not in AIR:
                            record(
                                "blocked_entrance",
                                box["uid"],
                                world,
                                block,
                                "Review the entrance clearance and target origin in WorldStudio.",
                            )
                            break
                    else:
                        support(x, y0, z, box["uid"], box["maxStep"], "entrance_drop")
    result.update(
        counts=dict(counts),
        total=sum(counts.values()),
        truncated=sum(counts.values()) > limit,
        status="conflict" if sum(counts.values()) > counts["unknown"] else "unknown" if counts else "clear",
    )
    return result
