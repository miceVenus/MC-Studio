"""Paired in-game scene measurements, including raw samples and independent coverage checks."""

from __future__ import annotations

import random
import statistics
import sys
from collections import defaultdict
from pathlib import Path

from gamebridge.benchmark import summarize

from .live import Live
from .templates import selector
from .validation import dump, number, require

EYE = [4, 16, 29]
LOOK = [0, 1.75, 0]
FIELDS = (
    "meanMs",
    "fps",
    "onePercentLow",
    "p50Ms",
    "p95Ms",
    "p99Ms",
    "maxFrameMs",
    "longFramePct",
    "gpuMs",
    "mspt",
    "p95Mspt",
    "allocatedMiBPerSec",
    "renderAllocatedMiBPerSec",
    "renderCpuMsPerFrame",
    "submissionsPerFrame",
    "syncBytesPerSec",
    "syncPacketsPerSec",
    "builtVerticesPerFrame",
    "evaluationsPerFrame",
    "uploadsPerFrame",
    "gcMs",
)
SETUP = ("width", "height", "fov", "vsync", "gpu", "java", "fpsCap", "variant")


def schedule(pairs, counts):
    number(pairs, "pairs", 1, 20, integer=True)
    rows = [("control", 0, "static", 0), ("control", 0, "static", 0)]
    for k in range(pairs):
        order = ("idle", "static") if k % 2 else ("static", "idle")
        rows.extend(("pair", k + 1, name, 0) for name in order)
    for count in counts:
        number(count, "active", 1, 1000, integer=True)
        rows.append(("stress", 0, f"active_{count}", count))
    return rows


def percentile_bounds(values):
    """Percentile bootstrap on whole paired windows, not correlated individual frames."""
    if len(values) < 5:
        return None
    rng = random.Random(704)
    samples = sorted(statistics.median(rng.choices(values, k=len(values))) for _ in range(4000))
    return [samples[99], samples[3899]]


def aggregate(rows, count, *, threshold=5):
    groups = defaultdict(list)
    pairs = defaultdict(dict)
    controls = []
    problems = []
    for i, r in enumerate(rows):
        if not r["valid"]:
            problems.append(f"invalid_window_{i}")
        if r["kind"] == "control":
            controls.append(r["meanMs"])
            continue
        groups[r["case"]].append(r)
        if r["kind"] == "pair":
            pairs[r["pair"]][r["case"]] = r["meanMs"]
    require(
        len(controls) == 2 and pairs and all(set(k) == {"static", "idle"} for k in pairs.values()),
        "Expected a full control and paired measurements",
    )
    deltas = [(row["idle"] / row["static"] - 1) * 100 for row in pairs.values()]
    extra = statistics.median(deltas)
    ci = percentile_bounds(deltas)
    drift = 100 * (controls[1] / controls[0] - 1)
    metrics = {}
    for case, samples in groups.items():
        out = metrics[case] = {}
        for key in FIELDS:
            data = [r[key] for r in samples if r.get(key) is not None]
            out[key] = statistics.median(data) if data else None
        out["windows"] = len(samples)
    notes = []
    if abs(drift) > threshold:
        notes.append("static_control_drift")
    if any(r.get("p99Ms", 0) > 10 * r["meanMs"] for r in rows):
        notes.append("long_frame_bursts")
    if any("vsync_enabled" in r.get("warnings", []) for r in rows):
        notes.append("vsync_enabled")
    if ci is None or min(r.get("sampleMs", 0) for r in rows) < 8000:
        notes.append("short_run")
    if ci and ci[0] <= threshold < ci[1]:
        notes.append("interval_crosses_target")
    if count != 1000:
        notes.append("nonstandard_count")
    eligible = not problems and not {
        "short_run",
        "vsync_enabled",
        "static_control_drift",
        "nonstandard_count",
    }.intersection(notes)
    return {
        "valid": not problems,
        "problems": problems,
        "notes": notes,
        "median": metrics,
        "controlDeltaPct": drift,
        "pairedMeanFrameTimeDeltaPct": deltas,
        "medianDeltaPct": extra,
        "bootstrap95Pct": ci,
        "targetPct": threshold,
        "withinTarget": extra <= threshold if eligible else None,
        "upperWithinTarget": ci[1] <= threshold if eligible else None,
    }


def model_check(pack, static, moving, part):
    require(static in pack.blocks and moving in pack.blocks, "Missing static or animated benchmark ID")
    a, b = pack.blocks[static], pack.blocks[moving]
    require(
        a.form == b.form == "custom" and not a.components and not a.has_entity and b.rig,
        "Expected a plain static custom block and an L2 block",
    )
    require(part in b.rig["parts"], "Select an existing part for the stress test")
    require(
        len(b.rig["parts"]) == 1 and b.rig["parts"][part]["mode"] == "toggle",
        "Choose one L2 toggle part per benchmark block",
    )
    require(not b.components.get("inventory", {}).get("loot"), "Use an empty inventory for measurements")
    va, vb = [i.views[selector(i.defaults)] for i in (a, b)]
    require(
        va.model == [{**c, "bone": None} for c in vb.model]
        and va.textures == vb.textures
        and va.light == vb.light
        and a.defaults == b.defaults
        and va.collision == vb.collision
        and va.outline == vb.outline
        and a.cfg["layer"] == b.cfg["layer"]
        and not a.alternates,
        "The control must bake the exact same default geometry, materials, properties and shapes",
    )
    return {
        "cubes": len(va.model),
        "faces": sum(len(c["faces"]) for c in va.model),
        "movingFaces": b.rig["summary"][0]["faces"],
    }


def observe(raw, tag, before, after, count, *, layout="open"):
    result = summarize(raw)
    result.update(kind=tag[0], pair=tag[1], case=tag[2], active=tag[3], sampleMs=raw["requestedMs"])
    s, e = before["server"], after["server"]
    tick_count = e["gameTime"] - s["gameTime"]
    page_a, page_b = before["client"], after["client"]

    def delta(field):
        return page_b.get("totals", {}).get(field, 0) - page_a.get("totals", {}).get(field, 0)

    frames = delta("frames")
    dynamic = tag[2] != "static"
    expected = count if dynamic else 0
    messages = e["packets"] - s["packets"]
    size = e["bytes"] - s["bytes"]
    seconds = max(after["wall"] - before["wall"], 0.001)
    result.update(
        count=count,
        p50Ms=statistics.median(raw["framesMs"]),
        maxFrameMs=max(raw["framesMs"]),
        longFramePct=100 * sum(ms >= 50 for ms in raw["framesMs"]) / len(raw["framesMs"]),
        expectedRoots=expected,
        windowTicks=tick_count,
        counterSeconds=seconds,
        syncPackets=messages,
        syncBytes=size,
        syncBytesPerSec=size / seconds,
        syncPacketsPerSec=messages / seconds,
        builtVerticesPerFrame=delta("vertices") / max(frames, 1),
        submissionsPerFrame=delta("draws") / max(frames, 1),
        uploadsPerFrame=delta("uploads") / max(frames, 1),
        evaluationsPerFrame=delta("evaluations") / max(frames, 1),
        rootFrames=frames,
        layout=layout,
    )
    candidates = []
    for page in [page_a, page_b]:
        frame = page.get("frame", {})
        actual = frame.get("stationary", 0) + frame.get("animated", 0)
        candidates.append(actual if dynamic else 0)
        if (
            page["cells"] != count
            or page["roots"] != expected
            or page["renderers"]
            or (dynamic and not (1 <= actual <= count if layout == "rooms" else actual == count))
        ):
            result["warnings"].append("incorrect_block_coverage")
            result["valid"] = False
    result["partsInFrustumPages"] = candidates
    if candidates[0] != candidates[1] and not tag[3]:
        result["warnings"].append("frustum_changed")
        result["valid"] = False
    if dynamic and (frames < len(raw["framesMs"]) or delta("draws") == 0):
        result["warnings"].append("incomplete_page_frames")
        result["valid"] = False
    if e["denied"] != s["denied"] or tick_count <= 0:
        result["warnings"].append("rejected_or_stalled")
        result["valid"] = False
    if not tag[3] and (s["queue"] or e["queue"] or delta("evaluations") or delta("uploads") or messages):
        result["warnings"].append("idle_activity")
        result["valid"] = False
    if tag[3] and (
        messages == 0
        or delta("evaluations") == 0
        or e["actions"] == s["actions"]
        or (layout == "open" and not 0.95 * tag[3] <= result["evaluationsPerFrame"] <= 1.05 * tag[3])
    ):
        result["warnings"].append("missing_activity")
        result["valid"] = False
    return result


def bench(
    pack,
    name,
    out,
    *,
    static="static_drawer",
    moving="walnut_drawer",
    part="main",
    count=1000,
    pairs=6,
    active=(1, 3, 100),
    warmup=5000,
    duration=15000,
    fenced=False,
    require_target=False,
    layout="open",
):
    import time

    number(count, "count", 1, 1000, integer=True)
    number(warmup, "warmup", 0, 60000, integer=True)
    number(duration, "duration", 500, 120000, integer=True)
    require(all(n <= count for n in active), "Expected active count <= total blocks")
    plan = schedule(pairs, active)
    require(layout in ("open", "rooms"), "Use layout open or rooms")
    rooms = layout == "rooms"
    eye, look, fov = ([0.45, 1.65, 20.2], [0, 0.84, 18.2], 66) if rooms else (EYE, LOOK, 55)
    model = model_check(pack, static, moving, part)
    live = Live(pack, name)
    mode = "scene_fenced" if fenced else "scene"
    cap = "sceneFenced" if fenced else "scene"
    require(
        live.status["capabilities"].get("profile_frames", {}).get(cap),
        "Rebuild GameBridge with scene profiling support",
    )
    require(
        not live.status["actors"] and not live.ask("pages", client=True)["roots"],
        "Use a fresh session without actors or other animated blocks",
    )
    origin = [0, 0, 0]
    out = Path(out).resolve()
    out.mkdir(parents=True, exist_ok=False)
    info = {
        **live.metadata(),
        "format": "propstudio.bench/1",
        "windows": plan,
        "model": model,
        "static": static,
        "moving": moving,
        "part": part,
        "count": count,
        "eye": eye,
        "look": look,
        "fov": fov,
        "warmupMs": warmup,
        "durationMs": duration,
        "mode": mode,
        "arena": {
            "layout": layout,
            "columns": 25,
            "rows": 10,
            "layers": 4,
            "rowSpacing": 4 if rooms else 3,
            "floorSpacing": 4 if rooms else 1,
        },
    }
    (out / "plan.json").write_bytes(dump(info))
    live.call("camera", mode="free", pos=eye, look=look, hud=False, fov=fov)
    rows = []
    setup = None
    occupied = False

    def counters(key):
        client = live.ask("pages", client=True, pos=origin, block=key, count=count, layout=layout)
        server = live.ask("metrics")
        return {"client": client, "server": server, "wall": time.monotonic()}

    try:
        for i, tag in enumerate(plan):
            key = static if tag[2] == "static" else moving
            target = 0 if key == static else count
            print(f"  {i + 1}/{len(plan)}  {tag[0]} {tag[1]}   {tag[2]}", file=sys.stderr, flush=True)
            if occupied and tag[0] == "stress":
                live.ask("clear")
                live.step(2)
                occupied = False
            grid = live.ask("grid", pos=origin, count=count, block=key, layout=layout)
            occupied = True
            require(
                grid == {"cells": count, "data": target, "tickers": 0},
                f"Incorrect placement or unexpected ticker: {grid}",
            )
            live.step(5)
            if tag[3]:
                live.ask("loop", count=tag[3], part=part)
                live.step(2)
            live.ready(
                lambda key=key: counters(key),
                lambda v, target=target: (
                    v["client"]["cells"] == count
                    and v["client"]["roots"] == target
                    and (
                        not target
                        or (
                            (1 if rooms else target)
                            <= v["client"]["frame"]["stationary"] + v["client"]["frame"]["animated"]
                            <= target
                            and v["client"]["frame"]["rebuilt"] == v["client"]["frame"]["fallback"] == 0
                        )
                    )
                ),
                "Waiting for complete client grid",
            )
            image = out / (tag[2] + ".png")
            if not image.exists():
                image.write_bytes(live.screenshot(f"props_{tag[2]}", eye, look, fov).read_bytes())
            before = counters(key)
            try:
                live.call("resume")
                raw = live.call(
                    "profile_frames",
                    subjects=[],
                    pos=eye,
                    look=look,
                    variant=mode,
                    warmupMs=warmup,
                    durationMs=duration,
                )
            finally:
                live.call("freeze")
            after = counters(key)
            if tag[3]:
                live.ask("loop", count=0)
            config = {k: raw.get(k) for k in SETUP}
            setup = setup or config
            require(config == setup, "Camera, GPU or client settings changed mid-test")
            summary = observe(raw, tag, before, after, count, layout=layout)
            summary["file"] = f"{i + 1:02d}-{tag[2]}.json"
            (out / summary["file"]).write_bytes(
                dump(
                    {"raw": raw, "before": before, "after": after, "grid": grid, "summary": summary},
                    compact=True,
                )
            )
            rows.append(summary)
    finally:
        if occupied:
            live.ask("clear")
            live.step(2)
    stats = aggregate(rows, count)
    report = {**info, "configuration": setup, "statistics": stats, "results": rows}
    (out / "report.json").write_bytes(dump(report))
    ok = stats["valid"] and (not require_target or stats["upperWithinTarget"] is True)
    return {"ok": ok, "report": str(out / "report.json"), "configuration": setup, **stats}
