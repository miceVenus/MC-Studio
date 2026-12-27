"""GB-E stress run. A generated diagnostic pattern covers the full box. No external game assets."""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "BlockStudio"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from blockstudio.nbt import encode
from gamebridge.client import Bridge, read, write
from gamebridge.placements import digest, marker_digest

ROOT = Path(__file__).resolve().parents[1]

ORIGIN = [-80, 56, -64]
SIZE = [160, 96, 128]
TYPES = [
    "minecraft:calcite",
    "minecraft:polished_andesite",
    "minecraft:smooth_basalt",
    "minecraft:polished_diorite",
]
COUNT = 160 * 96 * 128


def build(folder):
    shapes = []
    for n in range(len(TYPES)):
        blocks = [
            {"pos": [x, y, z], "state": (n + (y // 8)) % 4}
            for y in range(96)
            for z in range(16)
            for x in range(16)
        ]
        shapes.append(
            encode(
                {
                    "DataVersion": 3955,
                    "size": [16, 96, 16],
                    "palette": [{"Name": name} for name in TYPES],
                    "entities": [],
                    "blocks": blocks,
                }
            )
        )
    parts = []
    for z in range(8):
        for x in range(10):
            payload = shapes[(x + z * 3) % 4]
            f = folder / f"cell-{x}-{z}.nbt"
            f.write_bytes(payload)
            parts.append(
                {
                    "id": f"gamebridge:capacity/{x}_{z}",
                    "offset": [16 * x, 0, 16 * z],
                    "chunk": [x - 5, 0, z - 4],
                    "world": [16 * x - 80, 56, 16 * z - 64],
                    "size": [16, 96, 16],
                    "entities": [],
                    "blocks": 16 * 16 * 96,
                    "air": 0,
                    "path": f.name,
                    "sha256": digest(payload),
                }
            )
    doc = {
        "id": "gamebridge:capacity",
        "format": "blockstudio.chunks/1",
        "origin": ORIGIN,
        "size": SIZE,
        "data_version": 3955,
        "nbt_metadata": {},
        "height": None,
        "chunks": parts,
        "records": COUNT,
        "markers": {},
        "marker_sha256": marker_digest({}),
    }
    write(folder / "layout.json", doc)


def compare(grid):
    count = 0
    for z in range(128):
        for x in range(160):
            col = grid["columns"][x + z * 160]
            index = 0
            for y in range(96):
                while col[index] < 56 + y:
                    index += 2
                actual = grid["blocks"][col[index + 1]]
                expected = TYPES[(x // 16 + 3 * (z // 16) + y // 8) % 4]
                if actual != expected:
                    raise AssertionError((x - 80, 56 + y, z - 64, expected, actual))
                count += 1
    return count


def verify(b, out):
    s = b.call("status")
    if not (
        s["frozen"]
        and s["profile"] == "minimal"
        and b.meta.get("extended")
        and not s["plugins"]
        and b.call("layout", action="status")["state"] == "idle"
        and len(b.meta["mods"]) == 1
    ):
        raise ValueError("Run in an idle, fresh --extended GameBridge-only lab")
    out.mkdir(exist_ok=False, parents=True)
    doc = {
        "profile": s["profile"],
        "mods": b.meta["mods"],
        "session": s["session"],
        "seed": s["seedText"],
        "origin": ORIGIN,
        "size": SIZE,
        "fixture": "synthetic four-block diagnostic pattern",
        "timings": {},
    }

    def measure(label, func):
        start = time.monotonic()
        value = func()
        doc["timings"][label] = round(time.monotonic() - start, 3)
        print(label, doc["timings"][label], flush=True)
        return value

    def grid():
        result = b.sample_grid(
            dimension=s["dimension"],
            seed=s["seedText"],
            x0=-80,
            z0=-64,
            size=160,
            noiseY=60,
            step=1,
            batch=256,
            policy="generate",
            timeout=320,
        )
        assert result["complete"]
        return result

    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp)
        build(stage)
        before = measure("baseline", grid)
        placed = measure(
            "placement",
            lambda: b.place_layout(
                stage, policy="generate", seed=s["seedText"], batch=3
            ),
        )
        write(out / "placement.json", placed)
        try:
            assert (
                placed["state"] == "complete"
                and placed["records"] == COUNT
                and placed["placed"] == 80
            ), placed.get("error")
            sample = measure("readback", grid)
            doc["verifiedBlocks"] = measure(
                "comparison", lambda: compare(read(Path(sample["grid"])))
            )
            doc["placedGrid"] = sample["output"]["grid.json"]
        finally:
            restored = measure("reset", lambda: b.reset_layout(placed, batch=3))
            write(out / "reset.json", restored)
            assert restored["state"] == "restored" and restored["restored"] == 80
        after = measure("restoredReadback", grid)
        doc.update(
            before=before["output"]["grid.json"],
            after=after["output"]["grid.json"],
            parts=placed["placed"],
            sampleVolume=160 * 160 * 384,
            matchedAfterReset=before["output"]["grid.json"]
            == after["output"]["grid.json"],
        )
        doc["ok"] = doc["verifiedBlocks"] == COUNT and doc["matchedAfterReset"]
        write(out / "checks.json", doc)
        if not doc["ok"]:
            raise AssertionError("Reset changed sample")
        print(json.dumps(doc))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--name", required=True)
    parser.add_argument("--out", type=Path, default=ROOT / "out" / "capacity")
    args = parser.parse_args()
    verify(Bridge(args.name, timeout=90), args.out)
