"""Generate the independent model build and run paired, observed GameBridge frame windows."""

from __future__ import annotations

import csv
import json
import math
import uuid
from pathlib import Path

from .compiler import home
from .schema import read, require, validate


def register(sub):
    p = sub.add_parser(
        "benchmark", help="Plan or measure paired model runs in GameBridge"
    )
    p.add_argument("entity", help="Local short name or registered namespace:path")
    p.add_argument("--name", default="lab", help="Existing benchmark session")
    p.add_argument(
        "--launch",
        action="store_true",
        help="Build and start an isolated optimized standalone test mod",
    )
    p.add_argument(
        "--plan", action="store_true", help="Preflight only, no launch or measurement"
    )
    p.add_argument("--source", type=Path)
    p.add_argument("--performance", type=Path)
    p.add_argument("--motion", type=Path)
    p.add_argument("--counts", nargs="+", type=int, default=[1, 10, 30, 100])
    p.add_argument("--distances", nargs="+", type=float)
    p.add_argument("--spacing", type=float)
    p.add_argument("--compare-lod", action="store_true")
    p.add_argument("--variants", nargs="+", default=[])
    p.add_argument("--repeat", type=int, default=1)
    p.add_argument("--duration", type=float, default=8)
    p.add_argument("--warmup", type=float, default=2)
    p.add_argument("--out", type=Path)


def comparison(rows):
    pairs = []
    for base in rows:
        if base["variant"] != "baseline":
            continue
        for other in rows:
            if other["variant"] != "no_lod" or other["repeat"] != base["repeat"]:
                continue
            ok = (
                base["valid"]
                and other["valid"]
                and bool(base["tiers"] and other["tiers"])
            )
            item = {
                "repeat": base["repeat"],
                "count": base["count"],
                "valid": ok,
                "reduced": any(
                    int(k) > 0 and v for k, v in (base["tiers"] or {}).items()
                ),
            }
            for k in (
                "meanMs",
                "animationMsPerFrame",
                "meshSubmitMsPerFrame",
                "gpuMs",
                "mspt",
            ):
                item[k + "Saved"] = (
                    other[k] - base[k]
                    if ok and None not in (other[k], base[k])
                    else None
                )
            pairs.append(item)
    return pairs


def execute(a):
    from . import workspace
    from .toolchain import bridge

    bridge()
    from gamebridge.client import Bridge, alive

    from gamebridge import benchmark, launcher

    require(
        a.launch or not any((a.source, a.performance, a.motion)),
        "Model inputs require --launch",
    )
    src = None
    if a.source or ":" not in a.entity or a.launch:
        src = read(a.source) if a.source else workspace.source(a.entity)
        validate(src)
        require(
            src["id"].split(":")[-1] == a.entity.split(":")[-1],
            "Entity source mismatch",
        )
    entity = (
        "benchrig:" + src["id"].split(":")[-1]
        if a.launch
        else src["id"]
        if src
        else a.entity
    )
    width = src["body"]["width"] if src else 2.25
    height = src["body"]["height"] if src else 3
    space = width + 0.15 if a.spacing is None else a.spacing
    require(not src or space > width, "Spacing must exceed collision width")
    require(
        len(set(a.counts)) == len(a.counts) and all(1 <= n <= 128 for n in a.counts),
        "Invalid counts",
    )
    require(
        not a.distances
        or len(set(a.distances)) == len(a.distances)
        and all(0 < d <= 155 for d in a.distances),
        "Distances must be unique in (0,155]",
    )
    variants = list(
        dict.fromkeys(["baseline", *a.variants, *(["no_lod"] if a.compare_lod else [])])
    )
    tasks = []
    for n in a.counts:
        # Fit the group into a 70-degree vertical field with margin for the nearest row.
        extent = max(abs(v) for point in benchmark.positions(n, space) for v in point)
        fit = math.ceil(max(8, 2.15 * extent + max(height, width)))
        distances = a.distances or (
            [fit] if n < max(a.counts) else sorted({fit, 64, 96})
        )
        for distance in distances:
            y = height * 0.5 + distance * 0.25
            plan = benchmark.command(
                [
                    entity,
                    "--plan",
                    "--counts",
                    str(n),
                    "--spacing",
                    str(space),
                    "--variants",
                    *variants,
                    "--camera",
                    "0",
                    str(y),
                    str(distance),
                    "--look",
                    "0",
                    str(height * 0.5),
                    "0",
                    "--duration",
                    str(a.duration),
                    "--warmup",
                    str(a.warmup),
                    "--repeat",
                    str(a.repeat),
                ],
                a.name,
                90,
            )
            tasks.append({"distance": distance, "plan": plan})
    require(
        len(tasks) * len(variants) * a.repeat <= 512,
        "Reduce the number of measurement windows",
    )
    if a.plan:
        return {
            "ok": True,
            "measured": False,
            "launch": a.launch,
            "entity": entity,
            "scenarios": tasks,
        }
    dest = (a.out or home() / "out" / ("benchmark-" + uuid.uuid4().hex[:10])).resolve()
    dest.mkdir(parents=True, exist_ok=False)
    name = a.name
    if a.launch:
        from .runtime_export import export_runtime

        project = export_runtime(
            src,
            "benchrig",
            "dev.benchrig",
            "standalone",
            dest / "runtime",
            performance=read(a.performance) if a.performance else True,
            motion=read(a.motion) if a.motion else None,
            build=True,
        )
        launcher.build()
        name = "model-" + uuid.uuid4().hex[:10]
        launcher.create(name, mods=[project["jar"]], preset="benchmark", wait=False)
    b = Bridge(name, timeout=90)
    rows = []
    report = {
        "entity": entity,
        "ok": True,
        "measured": False,
        "results": rows,
        "lod": [],
        "folder": str(dest),
    }
    try:
        state = b.wait_ready(320)
        require(
            state.get("preset") == "benchmark",
            "Use a fresh Benchmark preset with an empty flat arena",
        )
        require(
            not state["actors"] and state["dimension"] == "minecraft:overworld",
            "Expected empty overworld benchmark arena",
        )
        report["world"] = state.get("worldSettings")
        for i, t in enumerate(tasks):
            folder = dest / f"scene-{i + 1:02}"
            result = benchmark.execute(b, t["plan"], folder)
            report["ok"] &= result["ok"]
            report["measured"] = True
            for row in result["results"]:
                rows.append(
                    {
                        **row,
                        "distance": t["distance"],
                        "raw": folder.name + "/" + row["raw"],
                    }
                )
            report["lod"].extend(
                dict(pair, distance=t["distance"])
                for pair in comparison(result["results"])
            )
            (dest / "report.json").write_text(
                json.dumps(report, indent=2, allow_nan=False), encoding="utf8"
            )
            with (dest / "report.csv").open("w", newline="", encoding="utf-8-sig") as f:
                table = csv.DictWriter(f, fieldnames=list(rows[0]))
                table.writeheader()
                table.writerows(rows)
            if result["cleanupErrors"]:
                break
    finally:
        if a.launch and alive(b.meta["pid"]):
            b.stop()
    return report
