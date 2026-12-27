"""GB-D. Sample real columns off the arena and compare an independent NBT detail capture."""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "BlockStudio"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from blockstudio.nbt import decode
from gamebridge.client import Bridge, BridgeError, read, write
from gamebridge.placements import digest

BASE = Path(__file__).resolve().parents[1]


def verify(b, out, *, generate=False):
    s = b.call("status")
    assert s["profile"] == "minimal" and s["frozen"]
    out.mkdir(exist_ok=False, parents=True)
    options = {
        "dimension": "minecraft:overworld",
        "seed": s["seedText"],
        "x0": -56,
        "z0": -56,
        "size": 32,
        "step": 1,
        "noiseY": 64,
    }
    snapshots = []

    def monitor(info):
        snapshots.append([info["processed"], info["total"]])

    one = b.sample_grid(**options, batch=64, progress=monitor)
    assert one["complete"] and one["requestedChunks"] == 0 and len(snapshots) > 1
    for name in ("grid.json", "source.json"):
        shutil.copyfile(Path(one["directory"]) / name, out / name)
    grid = read(out / "grid.json")
    script = """const fs=require("node:fs"),engine=require(process.argv[1]),g=JSON.parse(fs.readFileSync(process.argv[2]));
const meta=engine.validateGrid(g);const N=g.columns.length;
if(engine.cell(g,g.x0,g.z0)!==0 || engine.cell(g,g.x0+g.step,g.z0)!==1 ||
   engine.cell(g,g.x0,g.z0+g.step)!==g.size ||
   engine.blockAt(g,0,g.minY-1)!==-1 || engine.blockAt(g,N-1,g.maxY)!==-1) throw Error("coordinates");
console.log(JSON.stringify({...meta,first:engine.pos(g,0),last:engine.pos(g,N-1),seed:g.seed}));"""
    check = json.loads(
        subprocess.check_output(
            [
                "node",
                "-e",
                script,
                str(BASE.parent / "WorldStudio/engine.js"),
                str(out / "grid.json"),
            ]
        )
    )
    assert check["seed"] == s["seedText"] and check["columns"] == 1024
    req = {
        "dimension": options["dimension"],
        "seed": options["seed"],
        "origin": [-49, -64, -49],
        "size": [4, 128, 4],
    }
    detail = b.call("grid", action="capture", **req)
    raw = (b.io / detail["file"]).read_bytes()
    assert digest(raw) == detail["sha256"]
    (out / "detail.nbt").write_bytes(raw)
    doc = decode(raw)
    assert doc["size"] == req["size"]
    tested = 0
    for rec in doc["blocks"]:
        x, y, z = [a + b for a, b in zip(req["origin"], rec["pos"], strict=True)]
        idx = (x - grid["x0"]) + (z - grid["z0"]) * grid["size"]
        arr = grid["columns"][idx]
        expected = grid["blocks"][
            next(arr[j + 1] for j in range(0, len(arr), 2) if y <= arr[j])
        ]
        actual = doc["palette"][rec["state"]]["Name"]
        assert expected == actual, (x, y, z, expected, actual)
        tested += 1
    assert tested == 2048
    rejections = []
    for change in [
        {"dimension": "gamebridge:not_installed"},
        {"seed": str(int(options["seed"]) - 1)},
    ]:
        try:
            b.call("grid", action="start", **{**options, **change})
        except BridgeError as e:
            rejections.append(str(e))
        else:
            raise AssertionError("Unexpected acceptance " + str(change))
    assert "Unknown dimension" in rejections[0] and "seed" in rejections[1]
    mixed = b.sample_grid(
        **{**options, "x0": -24, "z0": -24, "size": 8, "step": 160}, out=out / "missing"
    )
    assert (
        mixed["state"] == "incomplete"
        and 0 < mixed["missingColumns"] < 64
        and mixed["requestedChunks"] == 0
    )
    assert not (out / "missing/grid.json").exists()
    assert (
        sum(r["count"] for r in read(out / "missing/source.json")["missing"])
        == mixed["missingColumns"]
    )
    cancelled = b.sample_grid(
        **options, batch=1, out=out / "cancelled", progress=lambda r: r["processed"] < 1
    )
    assert (
        cancelled["state"] == "cancelled" and not (out / "cancelled/grid.json").exists()
    )
    assert b.call("grid", action="status")["state"] == "idle"
    repeated = b.sample_grid(**options, batch=128)
    assert repeated["output"]["grid.json"] == one["output"]["grid.json"]
    gen = None
    if generate:
        gen = b.sample_grid(
            **{**options, "x0": -1024, "z0": -2048, "size": 4},
            policy="generate",
            out=out / "generated",
        )
        assert gen["complete"] and gen["requestedChunks"] >= 1
    report = {
        "ok": True,
        "request": options,
        "worldStudio": check,
        "progress": snapshots,
        "gridSha256": one["output"]["grid.json"],
        "nbt": {
            "request": req,
            "path": "detail.nbt",
            "sha256": detail["sha256"],
            "checkedBlocks": tested,
        },
        "rejections": rejections,
        "missingColumns": mixed["missingColumns"],
        "cancelled": cancelled["state"],
        "activeAfterCancel": 0,
        "retrySameGrid": True,
        "explicitGeneration": gen and gen["requestedChunks"],
    }
    write(out / "checks.json", report)
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--name", default="lab")
    p.add_argument("--out", type=Path, default=BASE / "out" / "grid")
    p.add_argument(
        "--generate",
        action="store_true",
        help="Explicitly generate one distant chunk in the private test world",
    )
    args = p.parse_args()
    verify(Bridge(args.name), args.out, generate=args.generate)
