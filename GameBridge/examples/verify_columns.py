"""Check every block ID in a frozen unit-step 32x32 grid against six independent NBT captures."""

from __future__ import annotations

import argparse
import json
import sys
from bisect import bisect_left
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "BlockStudio"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from blockstudio.nbt import decode
from gamebridge.client import Bridge, read, write
from gamebridge.grid import check_grid
from gamebridge.placements import digest, expect


def verify(bridge, folder):
    source = read(folder / "source.json")
    grid = read(folder / "grid.json")
    check_grid(grid, source)
    status = bridge.call("status")
    for key, value in (
        ("seed", status["seedText"]),
        ("dimension", status["dimension"]),
        ("world", status["level"]),
        ("session", status["session"]),
        ("gridSha256", digest((folder / "grid.json").read_bytes())),
    ):
        expect(source[key], value, key)
    if not (status["frozen"] and grid["step"] == 1 and grid["size"] == 32):
        raise ValueError("Requires a frozen lab and contiguous 32 by 32 sample")
    output = folder / "columns"
    output.mkdir(exist_ok=False)
    parts = []
    checked = 0
    for y0 in range(grid["minY"], grid["maxY"], 128):
        height = min(128, grid["maxY"] - y0)
        for offset in (0, 16):
            origin = [grid["x0"] + offset, y0, grid["z0"]]
            size = [16, height, 32]
            response = bridge.call(
                "grid",
                action="capture",
                dimension=grid["dimension"],
                seed=grid["seed"],
                origin=origin,
                size=size,
            )
            raw = (bridge.io / response["file"]).read_bytes()
            expect(digest(raw), response["sha256"], "detail.sha256")
            doc = decode(raw)
            expect(doc["size"], size, "nbt.size")
            present = set()
            for rec in doc["blocks"]:
                x, y, z = rec["pos"]
                if (x, y, z) in present or not (
                    0 <= x < 16 and 0 <= y < height and 0 <= z < 32
                ):
                    raise ValueError("Duplicate or invalid record")
                present.add((x, y, z))
                col = grid["columns"][x + offset + 32 * z]
                expected = grid["blocks"][col[2 * bisect_left(col[::2], y + y0) + 1]]
                expect(
                    doc["palette"][rec["state"]]["Name"],
                    expected,
                    f"block {(x + origin[0], y + y0, z + origin[2])}",
                )
            expect(len(present), height * 16 * 32, "block count")
            checked += len(present)
            dest = output / f"sample-{len(parts)}.nbt"
            dest.write_bytes(raw)
            parts.append(
                {
                    "path": dest.name,
                    "sha256": response["sha256"],
                    "origin": origin,
                    "size": size,
                    "checked": len(present),
                }
            )
    end = bridge.call("status")
    expect(end["gameTime"], status["gameTime"], "frozen gameTime")
    proof = {
        "ok": True,
        "checkedBlocks": checked,
        "session": status["session"],
        "gameTime": status["gameTime"],
        "parts": parts,
        "world": source["world"],
        "seed": source["seed"],
        "gridSha256": source["gridSha256"],
    }
    write(output / "checks.json", proof)
    return proof


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--name", default="lab")
    p.add_argument("folder", type=Path)
    args = p.parse_args()
    result = verify(Bridge(args.name), args.folder)
    print(json.dumps({k: v for k, v in result.items() if k != "parts"}))
