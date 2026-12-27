"""Cross-check all sampled Y values with the installed WorldStudio reader and optional GameBridge files."""

from __future__ import annotations

import argparse
import hashlib
import json
import struct
import subprocess
from pathlib import Path

from blockstudio import StudioError, TerrainGrid
from blockstudio.common import dumps, load, save
from blockstudio.web_io import check, sha256

# The two decoders never share implementation, only a little-endian stream of positions + block indices.
_NODE = r"""
const fs=require('fs'), crypto=require('crypto');
const w=require(process.argv[1]),g=JSON.parse(fs.readFileSync(process.argv[2],'utf8').replace(/^\uFEFF/,''));
const info=w.validateGrid(g), hash=crypto.createHash('sha256');
for(let i=0;i<info.columns;i++){
  const [x,z]=w.pos(g,i), bytes=Buffer.alloc(8+2*(g.maxY-g.minY));
  bytes.writeInt32LE(x,0); bytes.writeInt32LE(z,4);
  for(let y=g.minY;y<g.maxY;y++) bytes.writeUInt16LE(w.blockAt(g,i,y),8+2*(y-g.minY));
  hash.update(bytes);
}
console.log(JSON.stringify({sha256:hash.digest('hex'),columns:info.columns,dimension:g.dimension,seed:String(g.seed)}));
"""


def roundtrip(path, engine):
    path = Path(path)
    sample = TerrainGrid.read(path)
    summary = sample.summary()
    result = subprocess.run(
        ["node", "-e", _NODE, str(Path(engine).resolve()), str(path.resolve())],
        capture_output=True,
        timeout=180,
        check=True,
    )
    js = json.loads(result.stdout)
    digest = hashlib.sha256()
    n = summary["sampleCount"]
    height = summary["maxY"] - summary["minY"]
    for i in range(n):
        x, z = sample.position(i)
        column = sample.column(x, z)
        check(path.name, f"columns[{i}]", i, column["index"])
        digest.update(struct.pack("<ii", x, z))
        for low, high, index in column["runs"]:
            digest.update(struct.pack("<H", index) * (high - low + 1))
            for y in (low, high):
                check(path.name, f"sample[{x},{y},{z}]", index, sample.probe((x, y, z))["blockIndex"])
    check(path.name, "js.columns", n, js["columns"])
    check(path.name, "js.seed", summary["seed"], js["seed"])
    check(path.name, "js.dimension", summary["dimension"], js["dimension"])
    check(path.name, "positionAndBlockIndexSha256", js["sha256"], digest.hexdigest())
    return {
        "name": path.name,
        "ok": True,
        "checkedCells": n * height,
        "positionAndBlockIndexSha256": digest.hexdigest(),
        "grid": summary,
    }


def external(directory, engine):
    directory = Path(directory)
    record = load(directory / "checks.json")
    sample = TerrainGrid.read(directory)
    check("checks.json", "gridSha256", record["gridSha256"], sample.sha256)
    nbt = record["nbt"]
    detail = sample.compare_nbt(
        directory / "detail.nbt", nbt["request"]["origin"], expected_sha256=nbt["sha256"]
    )
    check("checks.json", "nbt.checkedBlocks", nbt["checkedBlocks"], detail["matched"])
    check("checks.json", "nbt.request.size", nbt["request"]["size"], detail["size"])
    check("detail.nbt", "verified", True, detail["verified"])
    source = load(directory / "source.json")
    evidence = {
        "profile": source["profile"],
        "minecraft": source["minecraft"],
        "loader": source["loader"],
        "world": source["world"],
        "session": source["session"],
        "policy": source["policy"],
        "sourceSha256": sha256(directory / "source.json"),
        "complete": roundtrip(directory / "grid.json", engine),
        "detail": detail,
        "rejected": {},
    }
    if (directory / "generated/grid.json").is_file():
        evidence["explicitGeneration"] = roundtrip(directory / "generated/grid.json", engine)
    for name in ("missing", "cancelled"):
        if not (directory / name / "source.json").exists():
            continue
        try:
            TerrainGrid.read(directory / name)
        except StudioError as e:
            check("source.json", name, "grid_incomplete", e.code)
            evidence["rejected"][name] = e.as_dict()
        else:
            raise AssertionError("An incomplete source must not create a grid")
    return evidence


def cross_check(game, fixtures):
    game = Path(game)
    engine = game / "WorldStudio/engine.js"
    reference = [
        roundtrip(p, engine)
        for p in sorted((Path(fixtures) / "terrain").glob("*.json"))
        if p.stem in ("clear", "wall", "hole", "obstructed", "coarse")
    ]
    vanilla = [
        roundtrip(game / "WorldStudio/out" / name, engine)
        for name in ("vanilla-771.grid.json", "nether.grid.json", "end.grid.json", "test-small.wgrid.json")
        if (game / "WorldStudio/out" / name).exists()
    ]
    bridge = game / "WEB-Studio-Handoff/GameBridge/fixtures/grid"
    gb = external(bridge, engine) if (bridge / "checks.json").exists() else None
    if gb and (bridge.parent / "grid-bigseed/checks.json").is_file():
        gb["largeSeed"] = external(bridge.parent / "grid-bigseed", engine)
        check("grid-bigseed", "seed", "9007199254740993", gb["largeSeed"]["complete"]["grid"]["seed"])
    return {
        "reference": reference,
        "vanilla": vanilla,
        "gameBridge": gb,
        "engineSha256": sha256(engine),
        "byteStream": "x,z as signed 32-bit LE then all block indices from minY to maxY - 1 as unsigned 16-bit LE for each X-fast column",
        "realTargetDimension": "not sampled",
        "ok": True,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--game", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("fixtures", type=Path)
    parser.add_argument("-o", "--out", type=Path, required=True)
    options = parser.parse_args()
    if options.out.exists():
        parser.error("Choose a new result file")
    result = cross_check(options.game, options.fixtures)
    save(options.out, result)
    print(
        dumps(
            {
                "ok": True,
                "worldStudioGrids": len(result["vanilla"]),
                "referenceGrids": len(result["reference"]),
                "gameBridge": bool(result["gameBridge"]),
                "output": str(options.out),
            }
        )
    )
