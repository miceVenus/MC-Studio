"""Batch reads from an isolated world. Publish grids only after validating every column."""

from __future__ import annotations

import json
import re
import tempfile
import time
from pathlib import Path

from .client import BridgeError, check_name
from .placements import digest, expect


def collect(bridge, status, out=None):
    job = check_name(status["jobId"])
    expect(status["folder"], job, "grid.folder")
    index = status["output"]
    complete = status["state"] == "complete"
    expect(
        set(index),
        {"source.json", "grid.json"} if complete else {"source.json"},
        "grid.output",
    )
    raw = {}
    for name, sha in index.items():
        f = (bridge.io / job / name).resolve()
        if (
            f.parent.parent != bridge.io.resolve()
            or f.parent.name != job
            or not f.is_file()
        ):
            raise BridgeError(f"Missing or non-local grid member {name}")
        raw[name] = f.read_bytes()
        expect(digest(raw[name]), sha, name + ".sha256")
    source = json.loads(raw["source.json"])
    for key in (
        "dimension",
        "seed",
        "size",
        "step",
        "x0",
        "z0",
        "noiseY",
        "jobId",
        "state",
        "missingColumns",
    ):
        expect(source.get(key), status[key], "source.json." + key)
    expect(source.get("session"), bridge.meta["session"], "source.json.session")
    expect(source["format"], "web-grid-source/1", "source.json.format")
    expect(source["complete"], complete, "source.json.complete")
    if complete:
        check_grid(json.loads(raw["grid.json"]), source)
        expect(index["grid.json"], source["gridSha256"], "source.json.gridSha256")
        expect(
            source["dependencies"][0]["sha256"],
            index["grid.json"],
            "source.json.dependencies[0].sha256",
        )
    dest = bridge.io / job
    if out is not None:
        dest = Path(out).resolve()
        if dest.exists():
            raise ValueError(
                f"{dest} already exists. Choose a fresh sample folder to keep the previous result."
            )
        dest.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
            staged = Path(tmp) / job
            staged.mkdir()
            for name, contents in raw.items():
                (staged / name).write_bytes(contents)
            staged.rename(dest)
    return {
        **status,
        "directory": str(dest),
        "complete": complete,
        "source": str(dest / "source.json"),
        "grid": str(dest / "grid.json") if complete else None,
    }


def check_grid(grid, source):
    expect(grid.get("format"), "studio-grid/1", "grid.format")
    expect(grid.get("source"), "external", "grid.source")
    for key in (
        "dimension",
        "seed",
        "size",
        "step",
        "x0",
        "z0",
        "minY",
        "maxY",
        "noiseY",
        "sea",
    ):
        expect(grid[key], source[key], "grid." + key)
    if (
        not isinstance(grid["seed"], str)
        or not re.fullmatch(r"-?(?:0|[1-9][0-9]{0,18})", grid["seed"])
        or not -(2**63) <= int(grid["seed"]) < 2**63
    ):
        raise ValueError("grid.seed must be a signed 64-bit decimal string")
    if not all(
        type(grid[k]) is int
        for k in ("size", "step", "x0", "z0", "minY", "maxY", "noiseY", "sea")
    ):
        raise ValueError("grid dimensions and sample coordinates must be integers")
    if (
        not 4 <= grid["size"] <= 512
        or not 1 <= grid["step"] <= 4096
        or grid["minY"] >= grid["maxY"]
    ):
        raise ValueError("grid size, step or vertical range outside sampler limits")
    for key in ("blocks", "biomes"):
        if (
            not isinstance(grid[key], list)
            or not grid[key]
            or not all(isinstance(n, str) and n for n in grid[key])
        ):
            raise ValueError(f"grid.{key} must be a nonempty palette of registry IDs")
    for key in ("columns", "biome"):
        expect(len(grid[key]), grid["size"] ** 2, "grid." + key + ".length")
    for i, record in enumerate(grid["columns"]):
        if not (
            isinstance(record, list)
            and record
            and len(record) % 2 == 0
            and record[-2] == grid["maxY"] - 1
            and type(grid["biome"][i]) is int
            and 0 <= grid["biome"][i] < len(grid["biomes"])
        ):
            raise ValueError(f"grid.columns[{i}] invalid biome or height")
        prev = grid["minY"] - 1
        for end, block in zip(record[::2], record[1::2], strict=True):
            if (
                type(end) is not int
                or type(block) is not int
                or not prev < end
                or not 0 <= block < len(grid["blocks"])
            ):
                raise ValueError(f"grid.columns[{i}] invalid segment {end}, {block}")
            prev = end


def sample_grid(bridge, *, out=None, timeout=300, progress=None, **options):
    if (
        "seed" in options
        and "expectedSeed" in options
        and str(options["seed"]) != str(options["expectedSeed"])
    ):
        raise ValueError(
            "grid.seed and grid.expectedSeed disagree. Specify one expected seed."
        )
    if out is not None and Path(out).exists():
        raise ValueError(
            f"Sample destination already exists: {out}. Use a new directory."
        )
    for field in ("seed", "expectedSeed"):
        if field in options:
            options[field] = str(options[field])
    r = bridge.call("grid", action="start", **options)
    job = r["jobId"]
    deadline = time.monotonic() + timeout
    try:
        while r["state"] == "running":
            if progress and progress(r) is False:
                r = bridge.call("grid", action="cancel", jobId=job)
                break
            if time.monotonic() > deadline:
                raise BridgeError(
                    f"Grid {job} timed out after {r['processed']} columns"
                )
            time.sleep(0.06)
            r = bridge.call("grid", action="status", jobId=job)
    except BaseException:
        try:
            bridge.call("grid", action="cancel", jobId=job)
        except (BridgeError, OSError):
            pass
        raise
    if r["state"] == "failed":
        raise BridgeError(f"Grid {job} failed: {r.get('error')}")
    return collect(bridge, r, out)
