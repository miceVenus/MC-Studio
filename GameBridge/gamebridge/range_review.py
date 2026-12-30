"""Run the WorldStudio fixed arena handoff on an explicitly selected private GameBridge."""

from __future__ import annotations

import argparse
import itertools
import math
import sys
import time
import uuid
from pathlib import Path

from .client import Bridge, BridgeError, read, write
from .layout import identity, read_layout
from .take_frames import checked, local
from .take_live import _copy_image
from .take_plan import checksum, confirm_material_camera, digest, require
from .world_review import confirm_frame

GROUPS = {"terrain": ("flat", "slab", "steps", "ridge"), "cover": ("flat", "wall", "slit", "dynamic")}
PROBE = "worldprobe-1.1.0.jar"


def plan(pack, group, case):
    from WorldStudio.arena import blocks, compile_arena

    folder = pack / group / "0"
    site = folder / case
    source = folder / "arena.json"
    cover = folder / "cover.json" if group == "cover" else None
    scene = compile_arena(read(source), case, cover=read(cover) if cover else None)
    require(
        scene == read(site / "placement.json"),
        str(site),
        case,
        "matching compiled placement",
        "stale_revision",
    )
    report = read(site / "report.json")
    info = report["layout"]
    layout = read_layout(site / "layout", revision=info["revision"])
    require(
        report["placementRevision"] == scene["revision"]
        and info["records"] == len(blocks(scene))
        and layout["origin"] == scene["bounds"][:3]
        and len(layout["files"]) == len(scene["chunks"]),
        "layout",
        case,
        "original bounds and revision",
        "layout_mismatch",
    )
    return scene, source, cover, site, info


def check_pack(pack, groups):
    from blockstudio import verify_arena

    checks = read(local(pack, "checksums.json"))
    # In the checkout the probe is in WorldStudio/lab/build/libs. Check the loaded JAR separately.
    for name, signature in checks.items():
        if name.startswith(("terrain/0/", "cover/0/", "block-assets/")):
            checked(pack, name, signature)
    cases = {}
    for group in groups:
        for case in GROUPS[group]:
            s, _, _, site, info = plan(pack, group, case)
            key = f"{group}/0/{case}"
            for file in ("placement.json", "report.json", "layout/layout.json"):
                require(key + "/" + file in checks, key, file, "pinned placement files")
            require(
                s["dimension"] == "minecraft:overworld"
                and s["weather"] == "clear"
                and s["seed"] == "771"
                and s["dayTime"] == 6000
                and s["bounds"] == [122, 79, -165, 134, 89, -90],
                key,
                s["bounds"],
                "seed 771, original 0 degree range at noon",
            )
            cases[group + "/" + case] = dict(
                placement=s["revision"],
                layout=info["revision"],
                chunks=len(s["chunks"]),
                records=info["records"],
            )
    if "cover" in groups:
        s = read(pack / "cover/0/dynamic/placement.json")
        a = verify_arena(pack / "block-assets")
        require(
            a["passed"] and a["revision"] == s["cover"]["placedRevision"],
            "block-assets",
            a.get("revision"),
            s["cover"]["placedRevision"],
        )
        event = read(pack / "block-assets/dynamic.json")["operations"]
        require(
            event
            == [
                dict(
                    tick=85,
                    patch="patches/insert.nbt",
                    origin=[127, 80, -150],
                    requires="empty",
                    expected="wall",
                )
            ],
            "dynamic",
            event,
            "one insertion at tick 85",
        )
    return dict(
        format="gamebridge.range/1",
        ok=True,
        live=False,
        probe=checks["probe/" + PROBE],
        cases=cases,
        checksums=checksum(pack / "checksums.json"),
    )


def slot(scene):
    box = scene["cover"]["anchors"]["slot"]
    return [
        list(p)
        for p in itertools.product(
            *(range(x, y + 1) for x, y in zip(box["min"], box["maxInclusive"], strict=True))
        )
    ]


def read_cells(b, s, cells):
    got = b.check_blocks(cells, dimension=s["dimension"], seed=s["seed"])
    require(
        got["ok"] and [row["at"] for row in got["cells"]] == [row["at"] for row in cells],
        "blocks",
        got.get("conflicts", [])[:2],
        "loaded, matching blocks",
        "block_conflict",
    )
    return got


def move_center(b, s):
    x, y, z, X, Y, Z = s["bounds"]
    b.call("teleport", pos=[(x + X + 1) / 2, Y + 6, (z + Z + 1) / 2], anchor=False)
    cells = [dict(at=[cx * 16 + 8, y, cz * 16 + 8]) for cx, cz in s["chunks"]]
    until = time.monotonic() + 45
    while True:
        res = b.check_blocks(cells, dimension=s["dimension"], seed=s["seed"])
        if res["ok"]:
            return res
        if time.monotonic() >= until or any(r["reason"] != "chunk_unloaded" for r in res["conflicts"]):
            raise BridgeError(f"Preload failed: {res['conflicts'][:2]}")
        time.sleep(0.2)


def volume(b, s):
    from WorldStudio.arena import blocks

    cells = [dict(at=list(p)) for p in sorted(blocks(s))]
    states = []
    ticks = set()
    for i in range(0, len(cells), 1800):
        batch = read_cells(b, s, cells[i : i + 1800])
        ticks.add(batch["tick"])
        states.extend([r["at"], r["state"]] for r in batch["cells"])
    require(len(ticks) == 1, "block clock", sorted(ticks), "one frozen tick")
    return dict(gameTime=ticks.pop(), count=len(states), sha256=digest(states), states=states)


def snapshot(b, source, cover, case, out, baseline=None, instance=None):
    from WorldStudio.arena_review import build, capture

    index = capture(b, source, out / "capture", case=case, cover=cover, instance=instance)
    files = {"readback": index}
    if cover:
        files["cover"] = cover
    if baseline:
        files["baseline"] = baseline
    build(source, out / "observed", files, case=case)
    r = read(out / "observed/report.json")
    require(
        r["status"] == "pass"
        and r["serverClipVerified"]
        and not r["missingChunks"]
        and r["scope"] == "worldprobe",
        case,
        r.get("firstFailure") or r.get("clipIssues"),
        "complete frozen WorldProbe match",
        "readback_mismatch",
    )
    return r


def markers(s, ray):
    return dict(
        boss=s["anchors"]["boss"],
        player=s["anchors"]["player"],
        aim=s["anchors"]["aim"],
        origin=s["rays"]["beam"]["start"],
        endpoint=ray["end"],
    )


def annotate(folder, shot, scene, ray, label):
    from PIL import Image, ImageDraw

    from .take_frames import project

    with Image.open(folder / shot["image"]) as raw:
        im = raw.convert("RGB")
    draw = ImageDraw.Draw(im)
    points = markers(scene, ray)
    a, b = points["origin"], points["endpoint"]
    # Sample a 3D segment so a beam crossing the near plane never flips behind the camera.
    projected = [
        project(shot, [x + (y - x) * i / 256 for x, y in zip(a, b, strict=True)]) for i in range(257)
    ]
    line = [tuple(p) for p in projected if p is not None]
    if len(line) > 1:
        draw.line(line, fill="#ffaf39", width=3)
    used = []
    for k, point in points.items():
        q = project(shot, point)
        if q is None or not (0 <= q[0] < im.width and 0 <= q[1] < im.height):
            continue
        x, y = q
        color = "#ff6262" if k == "endpoint" else "#5ff6d3"
        draw.ellipse([x - 4, y - 4, x + 4, y + 4], fill=color, outline="#131a21", width=1)
        # End-on shots put the target and actor on the same screen column.
        sign = -1 if k in ("boss", "origin") else 1
        if not 100 <= x + 90 * sign <= im.width - 100:
            sign = 1 if x < im.width / 2 else -1
        tx = x + 24 * sign
        ty = max(64, min(y, im.height - 16))
        while any(abs(tx - a0) < 100 and abs(ty - b0) < 23 and side == sign for a0, b0, side in used):
            ty += -24 if y > im.height / 2 else 24
        used.append((tx, ty, sign))
        draw.line([(x, y), (tx, ty)], fill=color, width=2)
        draw.text(
            (tx + sign * 5, ty),
            k,
            anchor="lm" if sign > 0 else "rm",
            fill=color,
            stroke_width=2,
            stroke_fill="#141d28",
            font_size=15,
        )
    draw.rectangle((12, 12, im.width - 12, 49), fill="#122133")
    draw.text(
        (25, 20),
        f"{label}   |   world {shot['context']['gameTime']}   |   first block {ray.get('at')}   |   {ray['distance']:.4f} m",
        fill="white",
        font_size=17,
    )
    dst = folder / "overlay" / Path(shot["image"]).name
    dst.parent.mkdir(exist_ok=True)
    im.save(dst, compress_level=2)
    shot.update(overlay=dst.relative_to(folder).as_posix(), overlaySha256=checksum(dst))


def camera_spec(s, cam):
    return dict(
        eye=cam["eye"] if cam else s["anchors"]["eye"],
        target=cam["target"] if cam else s["anchors"]["focus"],
        mode="free" if cam else "first_person",
        fov=(cam or s["playerView"])["camera"]["fov"],
    )


def photo(b, s, folder, name, ray, clock, *, cam=None, slot_states=None, reference=None, cast=None):
    from WorldStudio.arena import blocks

    free = cam is not None
    pose = cam or s["playerView"]
    if free:
        b.call("teleport", **cam["observer"])
    config = pose["camera"]
    b.call("camera", **config, frames=36 if reference is None else 5)
    info = dict(
        session=b.meta["session"],
        seed=s["seed"],
        dimension=s["dimension"],
        observer=b.call("status")["observer"],
        gameMode="spectator" if free else "survival",
    )
    camera = camera_spec(s, cam)
    # Verify changed cells, both sides of the chunk seam and one point per visible floor section.
    x, y, z, X, Y, Z = s["bounds"]
    states = blocks(s)
    gate = {p: v for p, v in states.items() if v not in ("minecraft:air",) and p[1] > y}
    for cx, cz in s["chunks"]:
        point = (max(x, cx * 16), y, max(z, cz * 16))
        if math.dist(point, camera["eye"]) <= 55:
            gate[point] = states[point]
    if "cover" in s:
        for pos in slot(s):
            gate[tuple(pos)] = states[tuple(pos)]
    if slot_states:
        for row in slot_states:
            gate[tuple(row["cell"])] = row["state"]
    wanted = [dict(at=list(k), state=v) for k, v in gate.items()]
    proof = {k: info[k] for k in ("session", "seed", "dimension")}
    proof["cells"] = wanted
    shot = b.call(
        "photo",
        name="range_" + uuid.uuid4().hex,
        observer=info["observer"],
        frames=4,
        timeoutFrames=540,
        terrain={"review": proof, "stableFrames": 6, "radius": 1, "minSections": 0},
    )
    confirm_frame(shot, camera, info, reference)
    if free and s["case"] == "flat":
        confirm_material_camera(shot, cam["camera"])
    require(
        shot["context"]["gameTime"] == clock
        and shot["dayTime"] == s["dayTime"]
        and not shot["rain"]
        and not shot["thunder"]
        and shot.get("matrices")
        and not shot["boxes"]
        and not shot["guides"],
        "frame",
        shot["context"],
        "unmarked frozen frame at the requested time",
        "camera_drift",
    )
    shot["image"] = "raw/" + name + ".png"
    shot["sha256"] = _copy_image(b, shot.pop("file"), folder / shot["image"])
    shot.update(placementRevision=s["revision"], instance=cast, ray=ray)
    annotate(folder, shot, s, ray, s["group"] + " / " + s["case"] + " / " + name)
    write(folder / (name + ".json"), shot)
    return shot


def world_summary(report):
    return dict(
        status=report["status"],
        scope=report["scope"],
        revision=report["placementRevision"],
        verified=report["serverClipVerified"],
        changes=report.get("changesFromBaseline", []),
        gameTime=report["observed"]["gameTime"],
        beam=report["observed"]["rays"]["beam"],
        rays=len(report["observed"]["rays"]),
        mismatches=report["mismatchCount"],
    )


def terrain_case(b, s, source, case, folder, baseline):
    r = snapshot(b, source, None, case, folder, baseline)
    clock = r["observed"]["gameTime"]
    beam = r["observed"]["rays"]["beam"]
    shots = []
    for cam in s["cameras"]:
        shot = photo(b, s, folder, cam["id"], beam, clock, cam=cam)
        shots.append(shot["image"])
    b.call("teleport", **s["playerView"]["teleport"])
    b.call("control", action="mode", mode="survival")
    shot = photo(b, s, folder, "player", beam, clock)
    return dict(geometry=world_summary(r), images=shots + [shot["image"]])


def restore_case(b, s, staged, folder):
    # Repositioning can fail after a disconnect or a bad camera. Still try to restore our own job.
    try:
        b.call("freeze")
        b.call("control", action="mode", mode="spectator")
        move_center(b, s)
    finally:
        active = b.call("layout", action="status")
        if active["state"] != "idle":
            require(
                staged and identity(active) == staged[0],
                "layout",
                identity(active),
                "our staged instance",
                "foreign_layout",
            )
            restored = b.reset_layout(staged[0])
            write(folder / "restore.json", restored)
            require(restored["state"] == "restored", "reset", restored.get("error"), "restored")
    require(b.call("layout", action="status")["state"] == "idle", "layout", "active", "idle")
    after = volume(b, s)
    write(folder / "after.json", after)
    return after


def run_case(b, pack, group, case, root):
    s, source, cover, site, info = plan(pack, group, case)
    folder = root / group / case
    folder.mkdir(parents=True)
    baseline = root / group / "flat/capture/readback/index.json" if case != "flat" else None
    require(b.call("layout", action="status")["state"] == "idle", "layout", "busy", "idle")
    b.call("control", action="mode", mode="spectator")
    write(folder / "loaded.json", move_center(b, s))
    before = volume(b, s)
    write(folder / "before.json", before)
    staged = []

    def stage(row):
        staged.append(row)
        write(folder / "identity.json", row)

    summary = dict(group=group, case=case, ok=False, placement=s["revision"], records=before["count"])
    try:
        receipt = b.place_layout(
            site / "layout",
            revision=info["revision"],
            dimension=s["dimension"],
            seed=s["seed"],
            policy="loaded",
            staged=stage,
        )
        write(folder / "receipt.json", receipt)
        require(
            receipt["state"] == "complete"
            and receipt["placed"] == len(s["chunks"])
            and not receipt["translated"],
            "place",
            receipt.get("error"),
            "all original layout parts",
            "place_failed",
        )
        summary.update(instanceId=receipt["instanceId"], chunks=receipt["placed"])
        if group == "terrain":
            result = terrain_case(b, s, source, case, folder, baseline)
        else:
            from .range_cast import cover_case

            result = cover_case(b, s, source, cover, case, folder, baseline, pack, receipt)
        summary.update(result)
        summary["ok"] = True
    finally:
        try:
            after = restore_case(b, s, staged, folder)
            summary.update(
                restored=before["states"] == after["states"], before=before["sha256"], after=after["sha256"]
            )
            require(summary["restored"], "restore", after["sha256"], before["sha256"], "restore_mismatch")
        finally:
            summary["ok"] &= summary.get("restored", False)
            write(folder / "summary.json", summary)
    return summary


def execute(b, pack, root, groups, report):
    status = b.call("status")
    conf = status["worldSettings"]["effective"]
    require(
        b.meta.get("extended")
        and status["profile"] == "minimal"
        and status["preset"] == "benchmark"
        and status["capabilities"]["layout"].get("rangeProbe")
        and status["level"].startswith("GB_")
        and status["seedText"] == "771"
        and status["frozen"]
        and status["dimension"] == "minecraft:overworld"
        and status["simulationRate"] == 20
        and status["origin"] == [0.5, 208, 0.5]
        and not status["actors"]
        and not status.get("activeStep")
        and not (b.last_receipt or {}).get("traceId")
        and not conf["rules"]["doDaylightCycle"]
        and not conf["rules"]["doWeatherCycle"]
        and conf["gameMode"] == "spectator",
        "world",
        status["level"],
        "new idle frozen --extended benchmark, seed 771",
        "wrong_world",
    )
    require(
        len(b.meta["mods"]) == 2
        and b.meta["mods"].get(PROBE) == report["probe"]
        and "worldprobe" in status["plugins"],
        "mods",
        list(b.meta["mods"]),
        "GameBridge and the exact WorldProbe handoff JAR",
    )
    require(b.call("layout", action="status")["state"] == "idle", "layout", "active", "idle")
    view = b.call("observe", limit=1)
    require(not view["player"]["held"] and not view["player"]["passenger"], "observer", "busy", "idle player")
    root.mkdir(parents=True, exist_ok=False)
    report.update(live=True, ok=False, session=status["session"], mods=b.meta["mods"], results={}, cleanup=[])
    write(root / "environment.json", status)
    write(root / "report.json", report)
    key = "setup"
    try:
        b.call("time", value=6000)
        b.call("weather", rain=False, thunder=False)
        for g in groups:
            for case in GROUPS[g]:
                key = g + "/" + case
                write(root / "progress.json", dict(case=key))
                report["results"][key] = run_case(b, pack, g, case, root)
                write(root / "report.json", report)
        report["ok"] = True
    except Exception as exc:
        report["firstFailure"] = dict(case=key, issue=getattr(exc, "issue", str(exc)))
    finally:
        for op, params in (
            ("freeze", {}),
            ("control", dict(action="mode", mode="spectator")),
            ("time", dict(value=status["dayTime"])),
            ("weather", dict(rain=status["weather"] == "rain")),
            (
                "teleport",
                dict(
                    pos=status["observerWorld"],
                    anchor=False,
                    yaw=view["camera"]["yaw"],
                    pitch=view["camera"]["pitch"],
                ),
            ),
            ("camera", dict(mode="first", hud=not view["gui"]["hidden"], fov=view["camera"]["settingFov"])),
        ):
            try:
                b.call(op, **params)
                report["cleanup"].append(op)
            except (BridgeError, OSError, ValueError) as exc:
                report["ok"] = False
                report.setdefault("cleanupErrors", []).append(str(exc))
        write(root / "report.json", report)
    return dict(
        ok=report["ok"],
        results=list(report["results"]),
        firstFailure=report.get("firstFailure"),
        cleanupErrors=report.get("cleanupErrors", []),
        output=str(root),
    )


def enable_studios():
    from .workspace import enable

    enable()
    checkout = Path(__file__).resolve().parents[2]
    for folder, marker in (
        (checkout, "WorldStudio/arena_review.py"),
        (checkout / "BlockStudio", "blockstudio/arena_check.py"),
    ):
        if (folder / marker).is_file() and str(folder) not in sys.path:
            sys.path.insert(0, str(folder))


def command(words, name, timeout):
    enable_studios()
    parser = argparse.ArgumentParser(prog="gamebridge range-review")
    parser.add_argument("pack", type=Path)
    parser.add_argument("--group", choices=(*GROUPS, "all"), default="all")
    parser.add_argument("--out", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--execute", action="store_true", help="Run in a new, isolated benchmark world.")
    mode.add_argument("--verify", type=Path, help="Recheck an existing recording without a game session.")
    args = parser.parse_args(words)
    pack = args.pack.resolve(strict=True)
    groups = tuple(GROUPS) if args.group == "all" else (args.group,)
    report = check_pack(pack, groups)
    if args.verify:
        from .range_verify import verify

        return verify(pack, args.verify.resolve(strict=True), report)
    if not args.execute:
        return report
    if args.out is None:
        raise ValueError("--execute requires a new --out directory")
    return execute(Bridge(name, timeout=max(timeout, 60)), pack, args.out.resolve(), groups, report)
