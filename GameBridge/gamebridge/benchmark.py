"""Wall-clock client profiling for an existing isolated GameBridge instance."""

from __future__ import annotations

import argparse
import csv
import json
import math
import re
import statistics
import time
import uuid
from pathlib import Path

from .client import Bridge, BridgeError, root

DEFAULTS = ("baseline", "no_glow", "no_animation", "no_particles")
VARIANTS = (*DEFAULTS, "no_lod", *(f"lod_{i}" for i in range(8)))


def _mean(values):
    return statistics.fmean(values) if values else None


def _pct(values, f):
    return values[math.ceil(f * len(values)) - 1] if values else None


def summarize(raw):
    frames = sorted(raw["framesMs"])
    if not frames or min(frames) <= 0 or len(frames) != len(raw["seen"]):
        raise ValueError("Invalid frame samples")
    seconds = raw["elapsedMs"] / 1000
    slow = frames[-math.ceil(len(frames) / 100) :]
    jvm = raw["jvm"]

    def rate(k, div):
        return jvm[k] / div / seconds if jvm.get(k) is not None else None

    timing = raw.get("modelTiming")
    warnings = []
    if timing is None and raw["variant"] not in ("scene", "scene_fenced"):
        warnings.append("model_timing_unavailable")
    if raw.get("vsync"):
        warnings.append("vsync_enabled")
    accurate = all(x == raw["expected"] for x in raw["seen"])
    if timing and timing["draws"] < sum(raw["seen"]):
        accurate = False
        warnings.append("missing_model_submission")
    if not accurate:
        warnings.append("incomplete_render_count")
    if not raw["supported"]:
        warnings.append("unsupported_switch")
    if len(frames) < 100:
        warnings.append("short_one_percent_tail")
    if not raw["gpuMs"]:
        warnings.append("gpu_unavailable")
    if not raw["serverMspt"]:
        warnings.append("server_unavailable")
    if raw["elapsedMs"] < raw["requestedMs"]:
        warnings.append("sample_cap")
    return {
        "count": raw["expected"],
        "variant": raw["variant"],
        "frames": len(frames),
        "animationMsPerFrame": timing["animationNs"] / 1e6 / len(frames)
        if timing
        else None,
        "meshSubmitMsPerFrame": timing["submissionNs"] / 1e6 / len(frames)
        if timing
        else None,
        "poseSolves": timing["solves"] if timing else None,
        "modelDraws": timing["draws"] if timing else None,
        "tiers": timing["tiers"] if timing else None,
        "valid": accurate
        and raw["supported"]
        and raw["elapsedMs"] >= raw["requestedMs"],
        "minRendered": min(raw["seen"]),
        "warnings": warnings,
        "meanMs": _mean(frames),
        "p95Ms": _pct(frames, 0.95),
        "p99Ms": _pct(frames, 0.99),
        "fps": 1000 / _mean(frames),
        "onePercentLow": 1000 / _mean(slow),
        "gpuMs": _mean(raw["gpuMs"]),
        "gpuSamples": len(raw["gpuMs"]),
        "processCpuCores": rate("processCpuNs", 1e9),
        "renderCpuMsPerFrame": jvm["renderCpuNs"] / 1e6 / len(frames)
        if jvm.get("renderCpuNs") is not None
        else None,
        "allocatedMiBPerSec": rate("allocatedBytes", 2**20),
        "renderAllocatedMiBPerSec": rate("renderAllocatedBytes", 2**20),
        "gcCount": jvm.get("gcCount"),
        "gcMs": jvm.get("gcMs"),
        "mspt": _mean(raw["serverMspt"]),
        "p95Mspt": _pct(sorted(raw["serverMspt"]), 0.95),
        "serverTicks": len(raw["serverMspt"]),
    }


def positions(count, spacing):
    cols = math.ceil(math.sqrt(count * 1.35))
    cols = min(count, cols)
    rows = math.ceil(count / cols)
    return [
        [
            (i % cols - (min(count - (i // cols) * cols, cols) - 1) * 0.5) * spacing,
            0,
            (i // cols - (rows - 1) * 0.5) * spacing,
        ]
        for i in range(count)
    ]


def _save(dest, name, data):
    (dest / name).write_text(
        json.dumps(data, indent=2, allow_nan=False) + "\n", encoding="utf8"
    )


def execute(bridge, plan, dest):
    status = bridge.call("status")
    if not status.get("capabilities", {}).get("profile_frames", {}).get("installed"):
        raise BridgeError(
            "The running lab needs a GameBridge build with profile_frames"
        )
    if len(status["actors"]) + max(plan["counts"]) > 128:
        raise BridgeError("Actor capacity exceeded")
    dest = Path(dest).absolute()
    dest.mkdir(parents=True, exist_ok=False)
    _save(dest, "plan.json", {"config": plan, "lab": status})
    rows = []
    token = "bench_" + uuid.uuid4().hex[:10]
    cleanup = []
    try:
        bridge.call("freeze")
        for count in plan["counts"]:
            subjects = []
            try:
                for i, pos in enumerate(positions(count, plan["spacing"])):
                    name = token + "_" + str(i)
                    bridge.call(
                        "spawn",
                        id=name,
                        type=plan["entity"],
                        pos=pos,
                        ai=plan["ai"],
                        checkSpace=True,
                        yaw=0,
                    )
                    subjects.append(name)
                for repeat in range(plan["repeat"]):
                    by_variant = {}
                    variants = plan["variants"]
                    # Rotate variant order to mitigate steady temperature or JIT bias on repeated trials.
                    offset = repeat % len(variants)
                    for variant in variants[offset:] + variants[:offset]:
                        bridge.call("resume")
                        try:
                            raw = bridge.call(
                                "profile_frames",
                                subjects=subjects,
                                pos=plan["camera"],
                                look=plan["look"],
                                variant=variant,
                                warmupMs=plan["warmupMs"],
                                durationMs=plan["durationMs"],
                            )
                        finally:
                            bridge.call("freeze")
                        file = f"{count:03}-{repeat + 1:02}-{variant}.json"
                        _save(dest, file, raw)
                        row = {
                            **summarize(raw),
                            "repeat": repeat + 1,
                            "raw": file,
                            "savedMs": None,
                        }
                        rows.append(row)
                        by_variant[variant] = row
                    base = by_variant["baseline"]
                    if base["valid"]:
                        for row in by_variant.values():
                            if row["valid"]:
                                row["savedMs"] = base["meanMs"] - row["meanMs"]
                    _save(dest, "results.json", rows)
            finally:
                for name in reversed(subjects):
                    try:
                        bridge.call("remove", id=name)
                    except (BridgeError, OSError, ValueError) as e:
                        cleanup.append(str(e))
    finally:
        if not status["frozen"]:
            bridge.call("resume")
        if cleanup:
            _save(dest, "cleanup-errors.json", cleanup)
    with (dest / "results.csv").open("w", newline="", encoding="utf-8-sig") as f:
        table = csv.DictWriter(f, fieldnames=list(rows[0]))
        table.writeheader()
        table.writerows(rows)
    return {
        "ok": not cleanup and all(r["valid"] for r in rows),
        "directory": str(dest),
        "results": rows,
        "cleanupErrors": cleanup,
    }


def command(argv, name, timeout):
    parser = argparse.ArgumentParser(prog="gamebridge benchmark")
    parser.add_argument("entity")
    parser.add_argument("--counts", type=int, nargs="+", default=[1, 10, 30, 50])
    parser.add_argument(
        "--variants", nargs="+", choices=VARIANTS, default=list(DEFAULTS)
    )
    parser.add_argument("--spacing", type=float, default=2.5)
    parser.add_argument("--camera", nargs=3, type=float, default=[0, 9, 21])
    parser.add_argument("--look", nargs=3, type=float, default=[0, 1.5, 0])
    parser.add_argument("--duration", type=float, default=8)
    parser.add_argument("--warmup", type=float, default=2)
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--ai", action="store_true")
    parser.add_argument(
        "--plan",
        action="store_true",
        help="Print parameters without connecting to Minecraft",
    )
    a = parser.parse_args(argv)
    if (
        not re.fullmatch("[a-z0-9_.-]+:[a-z0-9_./-]+", a.entity)
        or a.entity == "minecraft:player"
    ):
        raise ValueError("Supply a registered non-player living entity ID")
    if not (
        1 <= a.repeat <= 20
        and 0.5 <= a.duration <= 120
        and 0 <= a.warmup <= 60
        and 0.1 <= a.spacing <= 32
        and all(1 <= n <= 128 for n in a.counts)
        and len(set(a.counts)) == len(a.counts)
    ):
        raise ValueError("Invalid count, repetition, timing or spacing")
    if (
        any(not -160 <= x <= 160 for x in a.camera)
        or any(not -32 <= x <= 32 for x in a.look)
        or any(
            abs(x) > 21 for n in a.counts for p in positions(n, a.spacing) for x in p
        )
    ):
        raise ValueError("Layout exceeds the lab boundaries")
    plan = {
        "entity": a.entity,
        "counts": a.counts,
        "variants": list(dict.fromkeys(["baseline", *a.variants])),
        "camera": a.camera,
        "look": a.look,
        "warmupMs": round(a.warmup * 1000),
        "durationMs": round(a.duration * 1000),
        "spacing": a.spacing,
        "ai": a.ai,
        "repeat": a.repeat,
    }
    if a.plan:
        return plan
    dest = a.out or root() / "out" / ("benchmark-" + time.strftime("%Y%m%d-%H%M%S"))
    return execute(Bridge(name, timeout), plan, dest)
