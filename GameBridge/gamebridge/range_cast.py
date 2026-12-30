"""Real survival target and a calibrated sloping ray in a single backed-up layout."""

from __future__ import annotations

import math
import uuid
from collections import defaultdict

from .client import read, write
from .layout import identity, step
from .range_review import photo, read_cells, slot, snapshot, world_summary
from .take_combat import attacks, battle_observations, visibility
from .take_evidence import _capture, _trace, stats
from .take_frames import checked
from .take_live import _save_trace, _step
from .take_plan import require, timeline

# The handoff defines the arena and the request tick. Window timings belong to the calibration.
TIMES = {
    "lock": 13,
    "warning": 74,
    "fire": 96,
    "duration": 23,
    "resetOffset": 13,
    "tail": 8,
    "transition": 138,
    "last": 151,
}
NAMES = {"flat": "T1", "wall": "T3", "dynamic": "T4", "slit": "slit"}


def bind_range(b, scene, receipt, pack):
    desc = dict(**identity(receipt), **scene["rays"]["beam"], aim=scene["anchors"]["aim"], slot=slot(scene))
    args = dict(range=desc)
    if scene["case"] == "dynamic":
        entry = read(pack / "block-assets/dynamic.json")["operations"][0]
        key = "block-assets/patches/insert.nbt"
        sha = read(pack / "checksums.json")[key]
        src = checked(pack, key, sha)
        folder = b.io / receipt["instanceId"]
        require(
            folder.resolve().parent == b.io.resolve() and not folder.is_symlink(),
            "layout",
            folder.name,
            "local layout",
        )
        with (folder / "insert.nbt").open("xb") as f:
            f.write(src.read_bytes())
        desc.update(patch=dict(world=entry["origin"], sha256=sha))
        args["wallAt"] = entry["tick"]
    return args


def checkpoint(b, s, instance, t):
    # Two independent reads while frozen. WorldProbe uses the native BlockGetter clipper.
    gate = read_cells(b, s, [dict(at=p) for p in slot(s)])
    rays = {
        "beam": s["rays"]["beam"],
        "center": dict(start=s["anchors"]["beamOrigin"], end=s["cover"]["anchors"]["center"]["point"]),
    }
    observed = b.call(
        "plugin", plugin="worldprobe", action="arena", seed=s["seed"], dimension=s["dimension"], rays=rays
    )
    require(
        gate["tick"] == observed["gameTime"] == instance["startGameTime"] + t
        and observed["dimension"] == instance["dimension"]
        and observed["seed"] == s["seed"]
        and observed["dayTime"] == s["dayTime"]
        and observed["weather"] == s["weather"]
        and all(r["status"] in ("clear", "blocked") for r in observed["rays"].values()),
        "probe",
        observed["gameTime"],
        instance["startGameTime"] + t,
        "probe_clock",
    )
    return dict(
        tick=t,
        gameTime=gate["tick"],
        slot=[dict(cell=row["at"], state=row["state"]) for row in gate["cells"]],
        probe=observed,
    )


def confirm_initial(s, result):
    # BlockStudio deliberately withholds "passed" for a single empty pre-cast sample.
    dynamic = s["case"] == "dynamic"
    require(
        result["scope"] == "initial_geometry"
        and result["source"] == "worldprobe"
        and result["placementRevision"] == s["revision"]
        and result["initial_matches"] is True
        and result["requires_cast"] == dynamic
        and (dynamic or result["passed"])
        and not result["issues"],
        s["case"],
        result.get("first_failure") or result["outcome"],
        "matching initial geometry",
    )


def collect(b, s, source, cover, folder, baseline, pack, receipt, meta):
    from blockstudio import compare_arena

    cast = meta["cast"]
    case = s["case"]
    clock = timeline({"timeline": TIMES})
    params = bind_range(b, s, receipt, pack)
    arm = b.call(
        "take_probe",
        action="arm",
        cast=cast,
        id="subject",
        kind="combat",
        fixture=True,
        **params,
        **{k: clock[k] for k in ("last", "warning", "fire", "reset", "stop", "fade")},
    )
    meta.update(startGameTime=arm["startGameTime"], parameters=params)
    require(arm["actor"] == meta["actor"], "subject", arm["actor"], meta["actor"])
    instance = {k: meta[k] for k in ("cast", "actor", "dimension", "startGameTime")}
    report = snapshot(b, source, cover, case, folder, baseline, instance)
    meta["geometry"] = world_summary(report)
    initial = compare_arena(s["cover"]["placedCase"], report)
    write(folder / "initial-geometry.json", initial)
    confirm_initial(s, initial)
    ticks = read(pack / "block-assets/dynamic.json")["required_ticks"]
    previous = 0
    ref = None
    config = s["playerView"]["camera"]
    for tick in ticks:
        if tick > previous:
            if tick >= clock["warning"] and previous < clock["fade"]:
                for at in range(previous + 1, tick + 1):
                    _step(b, 1)
                    if at < tick and clock["warning"] <= at < clock["fade"]:
                        b.call("camera", **config, frames=2)
            else:
                _step(b, tick - previous)
        previous = tick
        check = checkpoint(b, s, instance, tick)
        meta["checks"].append(check)
        if case == "dynamic" and tick in (84, 85, 86):
            # The original dynamic placement describes an empty slot, even after insertion.
            # Keep the original identity; use the placed wall as a second, explicit reference.
            where = folder / "ticks" / str(tick)
            where.mkdir(parents=True)
            state = "dynamic" if tick < 85 else "wall"
            snap = snapshot(b, source, cover, state, where, baseline, instance)
            require(snap["observed"]["skillTick"] == tick, "frozen tick", snap["observed"]["skillTick"], tick)
            write(
                where / "binding.json",
                dict(
                    instance=instance,
                    layout=identity(receipt),
                    original=s["revision"],
                    comparison=state,
                    comparisonRevision=snap["placementRevision"],
                    sample=check,
                ),
            )
        name = f"tick-{tick:03}"
        shot = photo(
            b,
            s,
            folder,
            name,
            check["probe"]["rays"]["beam"],
            check["gameTime"],
            slot_states=check["slot"],
            reference=ref,
            cast=instance,
        )
        require(
            shot["context"]["traceId"] == meta["traceId"] and shot["context"]["caseTick"] == tick,
            "frame trace",
            shot["context"],
            tick,
            "mixed_capture",
        )
        if ref is None:
            ref = shot
        meta["images"].append(name)
        write(folder / "progress.json", dict(tick=tick, gameTime=check["gameTime"]))
    meta["probe"] = b.call("take_probe", action="status", cast=cast)
    require(
        meta["probe"]["samples"] == clock["last"] + 1 and not meta["probe"].get("error"),
        "trace",
        meta["probe"],
        "all ticks",
    )


def _slot_values(rows):
    values = {tuple(v["cell"]): v["state"] for v in rows}
    require(len(values) == len(rows), "slot", "duplicate", "unique cells")
    return values


def frame_table(s, meta, rows):
    samples = {}
    rays = {}
    expected_slot = {tuple(v) for v in slot(s)}
    for row in rows:
        d = row["data"]
        event = row["event"]
        if event not in ("take.sample", "take.ray"):
            continue
        t = d["skillTick"]
        table = samples if event == "take.sample" else rays
        require(t not in table, f"{event}/{t}", t, "unique tick")
        table[t] = d
    times = list(range(TIMES["last"] + 1))
    require(list(samples) == list(rays) == times, "timeline", len(samples), len(times), "missing_frame")
    checks = {v["tick"]: v for v in meta["checks"]}
    spec = s["cover"]["placedCase"]
    require(
        len(checks) == len(meta["checks"]) and set(spec["ticks"]) <= checks.keys(),
        "snapshots",
        list(checks),
        spec["ticks"],
    )
    frames = []
    for t in times:
        sample = samples[t]
        ray = rays[t]
        actual = _slot_values(sample["slot"])
        require(
            sample["instanceId"] == meta["layout"]["instanceId"]
            and actual.keys() == expected_slot
            and sample["mode"] == "survival"
            and not sample["invulnerable"]
            and sample["fixture"]
            and sample["anchored"]
            and ray["targetUuid"] == sample["observer"] == meta["observer"]
            and math.dist(sample["feet"], s["anchors"]["player"]) < 0.02
            and math.dist(sample["subjectFeet"], s["anchors"]["boss"]) < 0.02
            and math.dist(ray["origin"], s["anchors"]["beamOrigin"]) < 1e-6,
            f"sample/{t}",
            sample["feet"],
            "same slot, source and survival target",
            "mixed_capture",
        )
        entry = dict(
            tick=t,
            gameTime=meta["startGameTime"] + t,
            slot=sample["slot"],
            first=ray.get("block"),
            endpoint=ray["endpoint"],
        )
        if t in checks:
            check = checks[t]
            probe = check["probe"]["rays"]
            beam = probe["beam"]
            require(
                check["gameTime"] == entry["gameTime"]
                and _slot_values(check["slot"]) == actual
                and beam.get("at") == entry["first"]
                and math.dist(beam["end"], entry["endpoint"]) < 1e-5,
                f"independent/{t}",
                beam,
                entry,
                "probe_mismatch",
            )
            entry["center_clear"] = probe["center"]["status"] == "clear"
        frames.append(entry)
    return frames, samples, rays


def export_capture(folder, s, meta, rows, result):
    by_tick = defaultdict(list)
    for r in rows:
        if r["event"] != "begin":
            t = r["data"].get("skillTick", r["tick"])
            by_tick[t].append(
                dict(
                    seq=r["seq"], event=r["event"], arrivalTick=r["tick"], uuid=r.get("uuid"), data=r["data"]
                )
            )
    entries = [dict(tick=t, observations=by_tick[t]) for t in range(TIMES["last"] + 1)]
    if s["case"] != "slit":
        battle_observations(entries, result, NAMES[s["case"]])
    for name in meta["images"]:
        shot = read(folder / (name + ".json"))
        entry = entries[shot["context"]["caseTick"]]
        checked(folder, shot["image"], shot["sha256"])
        checked(folder, shot["overlay"], shot["overlaySha256"])
        entry.update(
            camera={
                k: shot[k]
                for k in (
                    "matrices",
                    "worldEye",
                    "frame",
                    "yaw",
                    "pitch",
                    "fov",
                    "width",
                    "height",
                    "worldFov",
                )
            },
            player=shot["image"],
            overlay=shot["overlay"],
        )
    _capture(
        folder,
        dict(
            driver="vanilla",
            revision=s["revision"],
            timeline=TIMES,
            skill="gamebridge:range_calibration",
            seed=int(s["seed"]),
        ),
        meta,
        entries,
    )


def evaluate(s, meta, folder, *, verify=False):
    from blockstudio import compare_arena

    def record(name, data):
        if verify:
            require(read(folder / name) == data, name, "changed", "matches original trace", "modified_file")
        else:
            write(folder / name, data)

    rows = _trace(folder, meta)
    frames, samples, rays = frame_table(s, meta, rows)
    spec = s["cover"]["placedCase"]
    variant = "empty" if s["case"] == "flat" else s["case"]
    block = dict(
        format="blockstudio.arena-readback/1",
        source="server",
        id=spec["id"],
        revision=s["cover"]["placedRevision"],
        variant=variant,
        instance=meta["layout"]["instanceId"],
        frames=frames,
        **{k: meta[k] for k in ("cast", "actor", "dimension", "startGameTime")},
    )
    record("readback.json", block)
    comparison = compare_arena(spec, block)
    if not verify:
        write(folder / "comparison.json", comparison)
    require(
        comparison["live_status"] == "passed",
        "compare",
        comparison.get("first_failure") or comparison["issues"][:2],
        "passed",
    )
    if variant == "dynamic":
        walls = [r for r in rows if r["event"] == "take.wall"]
        require(
            len(walls) == 1
            and walls[0]["data"]["sha256"] == meta["parameters"]["range"]["patch"]["sha256"]
            and walls[0]["tick"] == comparison["confirmed_insert_tick"] == meta["parameters"]["wallAt"]
            and sorted(walls[0]["data"]["worldCells"]) == sorted(slot(s))
            and walls[0]["data"]["readGameTime"] == walls[0]["gameTime"] - 1,
            "wall",
            comparison["confirmed_insert_tick"],
            "observed empty then full with matching NBT event",
        )
    linked, other = attacks(rows, meta, rays)
    hits = [v["tick"] for v in linked if v["netLost"] > 0]
    pose = s["playerView"]["teleport"]
    # A floor hit behind the aim point provides no cover.
    visible_rays = {t: dict(ray, blocked=not ray["clear"]) for t, ray in rays.items()}
    issues = []
    visual = visibility(
        rows,
        meta,
        visible_rays,
        timeline({"timeline": TIMES}),
        issues,
        samples,
        s["playerView"]["camera"]["fov"],
        yaw=pose["yaw"],
        pitch=pose["pitch"],
    )
    if any(phase["missingPixelTicks"] for phase in visual["phases"].values()):
        issues.append(dict(code="missing_pixel_samples"))
    expected = [] if variant in ("wall", "dynamic") else [96, 109]
    if hits != expected or [v["tick"] for v in linked] != expected or other:
        issues.append(dict(code="unexpected_damage", actual=hits, expected=expected))
    if (
        samples[0]["hp"] != 20
        or samples[TIMES["last"]]["hp"] != 20 - 2 * len(expected)
        or any(not hit["accepted"] or hit["netLost"] != 2 for hit in linked)
    ):
        issues.append(dict(code="unexpected_hp", final=samples[TIMES["last"]]["hp"]))
    summary = dict(
        geometry=meta["geometry"],
        calibration=True,
        cast=meta["cast"],
        actor=meta["actor"],
        startGameTime=meta["startGameTime"],
        samples=len(frames),
        checks=len(meta["checks"]),
        images=len(meta["images"]),
        liveStatus=comparison["live_status"],
        confirmedInsertTick=comparison["confirmed_insert_tick"],
        attempts=linked,
        hitTicks=hits,
        otherAttacks=other,
        finalHP=samples[TIMES["last"]]["hp"],
        phases=visual["phases"],
        proofFrames=len(visual["frames"]),
        issues=issues,
    )
    if variant == "dynamic":
        summary["window"] = [
            dict(
                tick=t,
                gameTime=frames[t]["gameTime"],
                first=frames[t]["first"],
                endpoint=frames[t]["endpoint"],
                stone=sum(v["state"] == "minecraft:stone" for v in frames[t]["slot"]),
                changedPixels=next((f["changedPixels"] for f in visual["frames"] if f["tick"] == t), None),
            )
            for t in (84, 85, 86)
        ]
    result = dict(
        **summary,
        visibility=visual,
        stillCosts=stats([read(folder / (n + ".json"))["captureMs"] for n in meta["images"]]),
    )
    record("combat.json", result)
    require(not issues, "cast", issues[:3], "complete pixel evidence and expected native damage")
    if not verify:
        export_capture(folder, s, meta, rows, result)
    return summary


def cover_case(b, s, source, cover, case, folder, baseline, pack, receipt):
    actor = step(b, receipt, "fixture", worldPos=s["anchors"]["boss"], id="subject", yaw=s["bossYaw"])
    try:
        b.call("teleport", **s["playerView"]["teleport"])
        b.call("control", action="mode", mode="survival")
        b.call("modify", id="observer", hp=20)
        _step(b, 25)
        b.call("camera", **s["playerView"]["camera"], frames=42)
        status = b.call("status")
        cast = "range_" + uuid.uuid4().hex
        meta = dict(
            layout=identity(receipt),
            cast=cast,
            actor=actor["uuid"],
            observer=status["observer"],
            images=[],
            checks=[],
            session=status["session"],
            dimension=status["dimension"],
            scene=case,
            placementRevision=s["revision"],
        )
        tr = b.call(
            "trace",
            name="range" + uuid.uuid4().hex,
            every=0,
            captureEvents=["vfx.rendered"],
            captureLimit=100,
        )
        meta["traceId"] = tr["traceId"]
        try:
            collect(b, s, source, cover, folder, baseline, pack, receipt, meta)
        finally:
            try:
                if "startGameTime" in meta:
                    b.call("take_probe", action="stop", cast=cast)
            finally:
                b.call("trace", stop=True)
                meta["trace"] = _save_trace(b, tr, folder)
                write(folder / "record.json", meta)
    finally:
        b.call("remove", id="subject")
    return evaluate(s, meta, folder)
