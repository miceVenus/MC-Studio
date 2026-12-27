"""Lossless square partitions of a studio-grid/1. Tile origins are world coordinates."""

from __future__ import annotations

import argparse
import json
import tempfile
from pathlib import Path

from studio_common.exchange import (
    ExchangeError,
    checked_document,
    document,
    expect,
    record,
    signed_seed,
    verify_inputs,
)
from studio_common.project import StudioError, encode, fresh, read, revision, save

from . import Project


def header(grid):
    return {k: v for k, v in grid.items() if k not in ("x0", "z0", "size", "biome", "columns", "noise")}


def validate(grid):
    expect("grid.json", "seed", grid.get("seed"), signed_seed(grid.get("seed")))
    expect("grid.json", "format", grid.get("format"), "studio-grid/1")
    Project(grid).validate()


def split(grid, tile):
    validate(grid)
    size = grid["size"]
    if not 4 <= tile <= size or size % tile:
        raise StudioError("Partition size must divide the grid width and be at least 4")
    for z in range(0, size, tile):
        for x in range(0, size, tile):
            idx = [(z + j) * size + x + i for j in range(tile) for i in range(tile)]

            def take(values, indices=idx):
                return [values[k] for k in indices]

            yield {
                **header(grid),
                "x0": grid["x0"] + x * grid["step"],
                "z0": grid["z0"] + z * grid["step"],
                "size": tile,
                "columns": take(grid["columns"]),
                "biome": take(grid["biome"]),
                "noise": {key: take(values) for key, values in grid["noise"].items()},
            }


def export(source, output, tile=8):
    grid = checked_document(source, "studio-grid/1")
    output = Path(output).resolve()
    if output.exists():
        raise FileExistsError(output)
    if type(tile) is not int:
        raise StudioError("Partition size must be an integer")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        staged = Path(temp) / "tiles"
        staged.mkdir()
        deps = []
        for i, part in enumerate(split(grid, tile)):
            f = staged / f"tile-{i:04d}.json"
            fresh(f, (encode(part) + "\n").encode("utf-8"))
            deps.append(record(f, "worldstudio:tile/" + str(i)))
        manifest = document(
            "world-grid-parts/1",
            "worldstudio:tiles",
            deps,
            x0=grid["x0"],
            z0=grid["z0"],
            size=grid["size"],
            seed=grid["seed"],
            dimension=grid["dimension"],
            step=grid["step"],
            tile=tile,
            original=revision(grid),
            order="x-fast",
        )
        save(staged / "index.json", manifest)
        result = join(staged)
        expect(source, "roundTrip", revision(result), revision(grid))
        staged.rename(output)
    return manifest


def join(folder):
    file = Path(folder) / "index.json"
    doc = checked_document(file, "world-grid-parts/1")
    expect(file, "revision", doc.get("revision"), revision({k: v for k, v in doc.items() if k != "revision"}))
    expect(file, "order", doc["order"], "x-fast")
    size, tile, step = doc["size"], doc["tile"], doc["step"]
    if (
        any(type(v) is not int for v in (size, tile, step))
        or not 4 <= tile <= size <= 512
        or size % tile
        or not 1 <= step <= 4096
    ):
        raise ExchangeError(file, "tile", "完整的方形分区", tile)
    files = verify_inputs(file, doc)
    expect(file, "dependencies", len(files), (size // tile) ** 2)
    grid = None
    keys = None
    for path in files.values():
        part = checked_document(path, "studio-grid/1")
        for k, val in {
            "size": tile,
            "step": step,
            "seed": doc["seed"],
            "dimension": doc["dimension"],
        }.items():
            expect(path, k, part.get(k), val)
        if grid is None:
            keys = sorted(part["noise"])
            grid = {
                **header(part),
                "size": size,
                "x0": doc["x0"],
                "z0": doc["z0"],
                "biome": [None] * size**2,
                "columns": [None] * size**2,
                "noise": {key: [None] * size**2 for key in keys},
            }
        expect(path, "header", header(part), header(grid))
        expect(path, "noise", sorted(part["noise"]), keys)
        dx, dz = part["x0"] - doc["x0"], part["z0"] - doc["z0"]
        if any(
            type(v) is not int or v % (tile * step) or not 0 <= v <= (size - tile) * step for v in (dx, dz)
        ):
            raise ExchangeError(path, "x0 / z0", "对齐分区边界", [dx, dz])
        for k, v in (("columns", part["columns"]), ("biome", part["biome"]), *part["noise"].items()):
            expect(path, k, len(v), tile**2)
        for i, col in enumerate(part["columns"]):
            j = dx // step + i % tile + size * (dz // step + i // tile)
            if grid["columns"][j] is not None:
                raise ExchangeError(path, "columns", "不重叠的分区", j)
            grid["columns"][j] = col
            grid["biome"][j] = part["biome"][i]
            for key in keys:
                grid["noise"][key][j] = part["noise"][key][i]
    validate(grid)
    expect(file, "original", revision(grid), doc["original"], "重组内容发生变化，请重新获取整组分区")
    return grid


def compare(a, b):
    validate(a)
    validate(b)
    expect("joined.json", "header", header(b), header(a))
    expect("joined.json", "columns", len(b["columns"]), len(a["columns"]))
    size, step = a["size"], a["step"]
    for i, col in enumerate(a["columns"]):
        expect("joined.json", f"columns[{i}]", b["columns"][i], col)
    expect("joined.json", "revision", revision(b), revision(a))
    probes = [0, size // 2 - 1, size // 2, size * (size // 2) - 1, size * (size // 2), size**2 - 1]
    return {
        "ok": True,
        "seed": a["seed"],
        "dimension": a["dimension"],
        "source": a["source"],
        "sha256Canonical": revision(a),
        "size": size,
        "step": step,
        "columns": size**2,
        "blockCells": size**2 * (a["maxY"] - a["minY"]),
        "minY": a["minY"],
        "maxYExclusive": a["maxY"],
        "noiseY": a["noiseY"],
        "noise": list(a["noise"]),
        "checks": [
            "world origin",
            "tile coverage",
            "seed text",
            "palette indices",
            "all inclusive Y runs",
            "biomes",
            "noise values",
        ],
        "probes": [
            {
                "index": i,
                "xz": [a["x0"] + i % size * step, a["z0"] + i // size * step],
                "firstRun": a["columns"][i][:2],
                "lastRun": a["columns"][i][-2:],
                "biome": a["biome"][i],
            }
            for i in probes
        ],
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("command", choices=["split", "join", "compare"])
    p.add_argument("source", type=Path)
    p.add_argument("target", type=Path)
    p.add_argument("--tile", type=int, default=8)
    a = p.parse_args()
    if a.command == "split":
        m = export(a.source, a.target, a.tile)
        return {"revision": m["revision"], "tiles": len(m["dependencies"])}
    if a.command == "join":
        grid = join(a.source)
        fresh(a.target, (encode(grid) + "\n").encode("utf-8"))
        return {"revision": revision(grid), "seed": grid["seed"]}
    return compare(read(a.source), read(a.target))


if __name__ == "__main__":
    try:
        print(json.dumps(main(), ensure_ascii=False))
    except (ValueError, RuntimeError, OSError, TypeError, KeyError) as e:
        print(json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
        raise SystemExit(2) from e
