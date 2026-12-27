"""Run a plain Minecraft column probe using existing local, named 1.21.1 classes."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import time
from collections import Counter
from pathlib import Path
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
DIMS = ("minecraft:overworld", "minecraft:the_nether", "minecraft:the_end")


def checked(root: Path, glob: str) -> Path:
    candidates = list(root.glob(glob))
    if len(candidates) != 1:
        raise ValueError(f"Expected one {glob} in {root}, found {len(candidates)}")
    return candidates[0].resolve()


def sample(
    *,
    output: Path,
    cache: Path,
    jdk: Path,
    dimension=DIMS[0],
    seed=771,
    center=(0, 0),
    size=64,
    step=8,
    y=64,
    count=1,
    timeout=900,
):
    if not 1 <= count <= 500:
        raise ValueError("Count must be in [1, 500]")
    if dimension not in DIMS or not 4 <= size <= 512 or not 1 <= step <= 4096:
        raise ValueError("Invalid dimension, size or stride")
    if any(abs(v) + size * step // 2 > 29_999_984 for v in center) or not -(1 << 63) <= seed < 1 << 63:
        raise ValueError("Coordinate or seed outside the supported range")
    output = Path(output).resolve()
    if output.exists():
        raise ValueError(f"Already exists: {output}")
    intermediate = Path(cache).resolve() / "intermediate_results"
    server = Path(cache).resolve() / "artifacts/minecraft_1.21.1_server.jar"
    jar = checked(intermediate, "rename_*_output.jar")
    java = Path(jdk).resolve() / "bin"
    start = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix="ws-vanilla-") as d:
        temp = Path(d)
        deps = temp / "deps"
        deps.mkdir()
        target = temp / ("grids" if count > 1 else "grid.json")
        if count > 1:
            target.mkdir()
        # Take only the original Minecraft server distribution's libraries and data.
        with ZipFile(server) as source:
            for info in source.infolist():
                if not info.filename.endswith(".jar"):
                    continue
                if info.filename.startswith("META-INF/libraries/"):
                    dest = deps / Path(info.filename).name
                elif info.filename == "META-INF/versions/1.21.1/server-1.21.1.jar":
                    dest = temp / "resources.jar"
                else:
                    continue
                with source.open(info) as inp, dest.open("xb") as out:
                    shutil.copyfileobj(inp, out)
        if not (temp / "resources.jar").exists():
            raise ValueError("Expected a vanilla 1.21.1 distribution")
        with ZipFile(jar) as source:
            if "net/minecraft/world/level/levelgen/RandomState.class" not in source.namelist():
                raise ValueError("A Mojang-named development jar is required")
            if any(
                entry.startswith(("net/neoforged/", "net/minecraftforge/")) for entry in source.namelist()
            ):
                raise ValueError("The sampling fixture must be free of mod loaders")
        cp = os.pathsep.join(map(str, (temp, jar, temp / "resources.jar", deps / "*")))
        env = {
            k: v
            for k, v in os.environ.items()
            if k.upper() not in {"JDK_JAVA_OPTIONS", "JAVA_TOOL_OPTIONS", "_JAVA_OPTIONS", "CLASSPATH"}
        }
        exe = ".exe" if os.name == "nt" else ""
        cmds = [
            [
                java / ("javac" + exe),
                "-encoding",
                "UTF-8",
                "-proc:none",
                "--release",
                "21",
                "-cp",
                cp,
                "-d",
                temp,
                HERE / "VanillaProbe.java",
            ],
            [
                java / ("java" + exe),
                "-Djava.awt.headless=true",
                "-Xmx1600m",
                "-XX:ActiveProcessorCount=4",
                "-cp",
                cp,
                "VanillaProbe",
                dimension,
                seed,
                *center,
                size,
                step,
                y,
                target,
                count,
            ],
        ]
        for cmd in cmds:
            result = subprocess.run(
                [str(x) for x in cmd],
                cwd=temp,
                capture_output=True,
                env=env,
                timeout=timeout,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            if result.returncode:
                raise RuntimeError((result.stderr + result.stdout)[-3900:])
        output.parent.mkdir(exist_ok=True, parents=True)
        if count > 1:
            rows = []
            totals = Counter()
            for file in target.glob("seed-*.grid.json"):
                raw = file.read_bytes()
                data = json.loads(raw)
                if len(data["columns"]) != size * size:
                    raise ValueError(f"Missing columns in {file.name}")
                counts = Counter(data["biomes"][n] for n in data["biome"])
                rows.append(
                    {
                        "seed": data["seed"],
                        "filename": file.name,
                        "sha256": hashlib.sha256(raw).hexdigest(),
                        "columns": len(data["columns"]),
                        "biomeCounts": counts,
                    }
                )
                totals.update(counts)
            if len(rows) != count:
                raise ValueError("The vanilla probe did not finish")
            rows.sort(key=lambda row: int(row["seed"]))
            stats = {
                "source": "vanilla-1.21.1-base",
                "dimension": dimension,
                "start": str(seed),
                "size": size,
                "step": step,
                "center": list(center),
                "noiseY": y,
                "count": count,
                "columns": count * size * size,
                "biomeCounts": totals,
                "skipped": ["structure layout", "spawn", "surface rules", "mob simulation", "chunk timing"],
                "total_seconds": round(time.perf_counter() - start, 2),
            }
            (target / "report.json").write_text(
                json.dumps({**stats, "rows": rows}, indent=2), encoding="utf-8"
            )
            shutil.copytree(target, output)
            return {"output": str(output), **stats}
        grid = json.loads(target.read_text("utf-8"))
        with output.open("x", encoding="utf-8") as out:
            json.dump(grid, out, separators=(",", ":"))
    return {
        "path": str(output),
        "dimension": grid["dimension"],
        "columns": len(grid["columns"]),
        "biomes": grid["biomes"],
        "blocks": grid["blocks"],
        "source": grid["source"],
        "total_seconds": round(time.perf_counter() - start, 2),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--cache", type=Path, required=True, help="Local NeoFormRuntime cache (not the modpack)"
    )
    parser.add_argument("--jdk", type=Path, required=True)
    parser.add_argument("--dimension", choices=DIMS, default=DIMS[0])
    parser.add_argument("--seed", type=int, default=771)
    parser.add_argument("--center", type=int, nargs=2, default=(0, 0))
    parser.add_argument("--size", type=int, default=64)
    parser.add_argument(
        "--count", type=int, default=1, help="Consecutive seeds, multiple seeds require an output directory"
    )
    parser.add_argument("--timeout", type=int, default=900)
    parser.add_argument("--step", type=int, default=8)
    parser.add_argument("--y", type=int, default=64)
    parser.add_argument("-o", "--output", type=Path, required=True)
    print(json.dumps(sample(**vars(parser.parse_args())), ensure_ascii=False))
