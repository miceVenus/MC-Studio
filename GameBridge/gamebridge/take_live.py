"""Explicit capture on one pinned sandbox. Nothing here starts or reopens Minecraft."""

from __future__ import annotations

import json
import math
import shutil
import statistics
import uuid
from contextlib import nullcontext
from pathlib import Path

from .benchmark import summarize
from .client import BridgeError, read, write
from .take_plan import (
    MODES,
    capture_ticks,
    checksum,
    confirm_material_camera,
    digest,
    load,
    material_camera,
    require,
    scenarios,
    scene_names,
    timeline,
)

ERRORS = (BridgeError, ValueError, KeyError, TypeError, OSError)


def _step(b, n):
    receipt = b.step(n)
    require(
        receipt.get("frozen") and receipt["executedTicks"] == n and receipt["ok"],
        "step",
        receipt,
        n,
        "clock_drift",
    )


def _spawn(b, p, kind, distance, layout=None):
    c = b.call
    c("control", action="mode", mode="spectator")
    material = kind == "material"
    if layout:
        from .layout import step

        s = p["camera"]["arena"]["placement"]
        base = s["anchors"]["boss"]
        cam = next(v for v in s["cameras"] if v["distance"] == distance)
        c("teleport", pos=cam["observer"]["pos"], anchor=False)
        step(b, layout, "fixture", id="subject", worldPos=base, type=p["subject"], yaw=s["bossYaw"])
    else:
        c("reset", style="flat")
        base = c("status")["origin"]
        x, y, z = base
        feet = [x, y + 1, z + distance / 2] if material else [x, y, z + p["combat"]["distance"]]
        c("teleport", pos=feet, anchor=False, yaw=180, pitch=0)
        if not material:
            c("control", action="mode", mode="survival" if kind == "combat" else "spectator")
            c("modify", id="observer", hp=20)
        c("spawn", id="subject", type=p["subject"], pos=[0, 0, 0], ai=False, yaw=0)
    _step(b, 25)
    actor = c("inspect", id="subject")
    require(
        math.dist(base, actor["worldPos"]) < 0.01, "subject.feet", actor["worldPos"], base, "subject_moved"
    )
    camera = (
        material_camera(p, base, distance)
        if material
        else dict(mode="first", hud=False, fov=p["camera"]["fov"])
    )
    c("camera", **camera, frames=50 if material else 35)
    return actor, camera.get("worldPos")


def _host(b, p, action, **args):
    return b.call("plugin", plugin=p["plugin"], action=action, id="subject", **args)


def _host_start(b, p, meta):
    info = _host(
        b,
        p,
        "take_start",
        target="observer",
        skill=p["skill"],
        revision=p["revision"],
        seed=p["seed"],
        cast=meta["cast"],
        kind=meta["kind"],
        variant=meta["variant"],
        scene=meta["scene"],
        startGameTime=meta["startGameTime"],
        dimension=meta["dimension"],
        timeline=timeline(p),
    )
    for k, v in {
        "skill": p["skill"],
        "revision": p["revision"],
        "cast": meta["cast"],
        "startGameTime": meta["startGameTime"],
        "actor": meta["actor"],
        "seed": p["seed"],
        "variant": meta["variant"],
    }.items():
        require(info.get(k) == v, "take_start/" + k, info.get(k), v, "host_mismatch")
    return info


def _copy_image(b, path, dest):
    source = Path(path).resolve(strict=True)
    require(
        source.parent == (b.io / "shots").resolve() and source.suffix == ".png",
        "photo.file",
        source.name,
        "local PNG",
        "nonlocal_capture",
    )
    dest.parent.mkdir(exist_ok=True, parents=True)
    shutil.copyfile(source, dest)
    return checksum(dest)


def _photo(b, p, meta, tick, folder):
    attempts = []
    for attempt in range(3):
        try:
            shot = b.call(
                "photo", name="take_" + uuid.uuid4().hex, frames=3 if not attempt else 8, timeoutFrames=240
            )
            name = f"raw/{tick:04}.png"
            signature = _copy_image(b, shot.pop("file"), folder / name)
            state = shot["entities"].get("subject", {})
            draw = state.get("draw", {})
            visual = state.get("visual") or {}
            if meta["kind"] == "material":
                if "arena" in p["camera"]:
                    confirm_material_camera(shot, material_camera(p, meta["subjectFeet"], meta["distance"]))
                require(
                    shot["renderSettings"].get("clouds") == "off",
                    "/clouds",
                    shot["renderSettings"].get("clouds"),
                    "off",
                    "not_ready",
                )
                require(
                    draw or visual.get("bridgeFrame") == shot["frame"],
                    "/draw",
                    None,
                    "same-frame subject",
                    "missing_draw",
                )
                if p["driver"] == "host":
                    require(
                        visual.get("skillTick") == tick
                        and visual.get("bridgeFrame") == shot["frame"]
                        and visual.get("cast") == meta["cast"]
                        and visual.get("frame") is not None
                        and visual.get("renderedFrame") == visual.get("frame"),
                        "/visual/skillTick",
                        visual.get("skillTick"),
                        tick,
                        "unsynced_render",
                    )
                else:
                    color = "blue" if meta["variant"] == "B" else "red"
                    require(draw.get("wool") == color, "/draw/wool", draw.get("wool"), color, "not_ready")
            return dict(tick=tick, shot=shot, image=name, sha256=signature, attempts=attempts)
        except ERRORS as exc:
            attempts.append(dict(attempt=attempt + 1, reason=str(exc)))
    return dict(tick=tick, attempts=attempts, missing=True)


def _save_trace(b, tr, folder):
    path = Path(tr["file"]).resolve(strict=True)
    require(path.parent == b.io.resolve() and path.suffix == ".jsonl", "trace", path.name, "session trace")
    shutil.copyfile(path, folder / "trace.jsonl")
    images = {}
    for line in path.read_text("utf8").splitlines():
        row = json.loads(line)
        if row["event"] != "client.frame":
            continue
        name = row["data"]["file"]
        require(Path(name).name == name and name.startswith("auto_"), "frame", name, "local frame")
        dest = folder / "shots" / name
        images[name] = _copy_image(b, b.io / "shots" / name, dest)
    return {"file": "trace.jsonl", "traceId": tr["traceId"], "sha256": checksum(path), "shots": images}


def _performance(b, p, meta, folder):
    data = []
    fenced = b.call("status")["capabilities"]["profile_frames"].get("sceneFenced", False)
    probe = dict(cast=meta["cast"])
    for i, enabled in enumerate((False, True, True, False)):
        if p["driver"] == "vanilla":
            b.call("take_probe", action="toggle", enabled=enabled, **probe)
        else:
            ack = _host(b, p, "take_effects", enabled=enabled, **probe)
            require(
                ack.get("enabled") is enabled and ack.get("cast") == meta["cast"],
                "take_effects",
                ack,
                enabled,
                "unsupported_switch",
            )
        b.call("camera", mode="first", frames=8, hud=False, fov=p["camera"]["fov"])
        before = b.call("take_probe", action="status", **probe)["draws"]
        b.call("resume")
        try:
            raw = b.call(
                "profile_frames",
                subjects=[],
                variant="scene_fenced" if fenced else "scene",
                pos=[4, 3, 12],
                look=[0, 1, 4],
                **p.get("performance", dict(warmupMs=1500, durationMs=4000)),
            )
        finally:
            b.call("freeze")
        after = b.call("take_probe", action="status", **probe)["draws"]
        file = f"frames-{i}.json"
        write(folder / file, raw)
        row = summarize(raw)
        row.update(
            enabled=enabled,
            raw=file,
            sha256=checksum(folder / file),
            samples=len(raw["framesMs"]),
            medianMs=statistics.median(raw["framesMs"]),
            capture="disabled",
        )
        if p["driver"] == "vanilla":
            row["draws"] = after - before
            row["valid"] &= (after > before) == enabled
        data.append(row)
    return data


def _scene(b, p, kind, variant, scene, folder, layout=None):
    folder.mkdir()
    distance = 15 if scene.startswith("control") else int(scene[1:]) if kind == "material" else 0
    actor, eye = _spawn(b, p, kind, distance, layout)
    clock = timeline(p)
    ticks = capture_ticks(p, scene) if kind != "performance" else []
    tr = b.call(
        "trace",
        name="take" + uuid.uuid4().hex,
        every=0,
        captureEvents=["vfx.rendered", "vfx.visible"] if kind == "combat" else [],
        captureLimit=180,
    )
    cast = "cast_" + uuid.uuid4().hex
    meta = dict(
        scene=scene,
        cast=cast,
        kind=kind,
        variant=variant,
        actor=actor["uuid"],
        eye=eye,
        distance=distance,
        subjectFeet=actor["worldPos"],
        ticks=ticks,
        frames=[],
        cleanup=[],
        errors=[],
    )
    if layout:
        meta["layout"] = layout
    started = False
    armed = False
    try:
        status = b.call("status")
        meta.update(
            session=status["session"],
            observer=status["observer"],
            dimension=status["dimension"],
            startGameTime=status["gameTime"],
            startSceneTick=status["tick"],
            traceId=tr["traceId"],
        )
        params = scenarios(p)[scene] if kind == "combat" else {}
        arm = b.call(
            "take_probe",
            action="arm",
            kind=kind,
            cast=cast,
            id="subject",
            variant=variant,
            fixture=p["driver"] == "vanilla",
            **params,
            **{k: clock[k] for k in ("last", "warning", "fire", "reset", "stop", "fade")},
        )
        armed = True
        require(
            arm["actor"] == meta["actor"] and arm["startGameTime"] == meta["startGameTime"],
            "/arm",
            arm,
            "same cast start",
            "clock_drift",
        )
        if p["driver"] == "host":
            started = True
            meta["host"] = _host_start(b, p, meta)
        if kind == "performance":
            meta["windows"] = _performance(b, p, meta, folder)
        else:
            previous = 0
            for t in ticks:
                if t > previous:
                    if kind == "combat" and t >= clock["warning"] and previous < clock["fade"]:
                        for at in range(previous + 1, t + 1):
                            _step(b, 1)
                            # Let the client draw this tick before another server tick can replace it.
                            if at < t and at < clock["fade"]:
                                b.call("camera", mode="first", frames=2, hud=False, fov=p["camera"]["fov"])
                    else:
                        _step(b, t - previous)
                previous = t
                frame = _photo(b, p, meta, t, folder)
                meta["frames"].append(frame)
                if t % 10 == 0:
                    write(folder / "progress.json", dict(tick=t, scene=scene, frames=len(meta["frames"])))
            if kind == "combat" and ticks[-1] < clock["last"]:
                _step(b, clock["last"] - ticks[-1])
            meta["probe"] = b.call("take_probe", action="status", cast=cast)
    except ERRORS as exc:
        meta["errors"].append(getattr(exc, "issue", dict(code="capture_failed", message=str(exc))))
    finally:

        def clean(key, fn):
            try:
                fn()
                meta["cleanup"].append(key)
            except ERRORS as exc:
                meta["errors"].append(dict(code="cleanup_failed", action=key, message=str(exc)))

        if started:
            clean("host", lambda: _host(b, p, "take_stop", cast=cast))
        if armed:
            clean("disarm", lambda: b.call("take_probe", action="stop", cast=cast))
        clean("trace", lambda: b.call("trace", stop=True))
        clean("archive", lambda: meta.update(trace=_save_trace(b, tr, folder)))
        write(folder / "record.json", meta)
    return meta


def record(b, source, out, *, mode, variant="A", arena=None):
    from .take_arena import bind, placed

    p = bind(source, arena) if arena else load(source)
    require(
        ("arena" not in p["camera"] and not arena) or (arena and mode == "material"),
        "arena",
        mode,
        "supply --arena only with material takes",
    )
    require(mode in MODES, "/mode", mode, MODES)
    require(variant in (("A", "B") if mode == "material" else ("A",)), "/variant", variant, "A or material B")
    status = b.call("status")
    cfg = status["worldSettings"]["effective"]
    require(
        status["preset"] == "benchmark"
        and status["profile"] == "minimal"
        and status["level"].startswith("GB_")
        and status["dimension"] == "minecraft:overworld"
        and status["origin"] == [0.5, 208, 0.5],
        "environment",
        status["preset"],
        "disposable benchmark overworld with original arena",
        "wrong_world",
    )
    require(
        status["frozen"]
        and not status.get("activeStep")
        and not (b.last_receipt or {}).get("traceId")
        and status["simulationRate"] == 20,
        "environment",
        "busy",
        "idle frozen lab at 20 TPS",
    )
    require(
        not cfg["rules"]["doDaylightCycle"] and not cfg["rules"]["doWeatherCycle"],
        "rules",
        "advancing",
        "fixed time and weather",
    )
    require(int(status["seedText"]) == p["seed"], "/seed", status["seedText"], p["seed"])
    require(
        status["capabilities"].get("take_probe", {}).get("installed"),
        "capabilities",
        None,
        "take_probe",
        "missing_bridge",
        "Build GameBridge and start a fresh benchmark client.",
    )
    if p["driver"] == "host":
        require(
            status["capabilities"].get(p["plugin"], {}).get("server"),
            "/plugin",
            p["plugin"],
            "server lab.v1",
            "missing_plugin",
            "Install the host lab adapter in a new isolated instance.",
        )
    if b.meta.get("extended"):
        require(b.call("layout", action="status")["state"] == "idle", "layout", "active", "idle")
    view = b.call("observe", limit=1)
    require(
        not view["player"]["held"] and not view["player"]["passenger"],
        "player",
        "busy",
        "release input and dismount",
    )
    folder = Path(out).resolve()
    folder.mkdir(parents=True, exist_ok=False)
    write(folder / "plan.json", p)
    env = {
        k: status[k]
        for k in (
            "level",
            "origin",
            "session",
            "minecraft",
            "loader",
            "profile",
            "seedText",
            "worldSettings",
            "dimension",
        )
    }
    env["mods"] = b.meta["mods"]
    run = dict(
        format="gamebridge.record/1",
        mode=mode,
        variant=variant,
        planHash=digest(p),
        environment=env,
        scenes={},
        errors=[],
        cleanup=[],
    )
    jobs = scene_names(p, mode, variant)
    write(folder / "run.json", run)
    try:
        with placed(b, p, arena, folder, run, status) if arena else nullcontext() as layout:
            for scene in jobs:
                try:
                    meta = _scene(b, p, mode, variant, scene, folder / scene, layout)
                finally:
                    if layout and "subject" in b.call("status")["actors"]:
                        b.call("remove", id="subject")
                run["scenes"][scene] = checksum(folder / scene / "record.json")
                write(folder / "run.json", run)
                if any(e["code"] == "cleanup_failed" for e in meta["errors"]):
                    break
    except ERRORS as exc:
        run["errors"].append(getattr(exc, "issue", dict(code="run_failed", message=str(exc))))
    finally:
        for op, args in (
            ("freeze", {}),
            ("input", {"action": "clear"}),
            ("control", {"action": "mode", "mode": "spectator"}),
            ("reset", {"style": "flat"}),
            (
                "teleport",
                {
                    "pos": status["observerWorld"],
                    "anchor": False,
                    "yaw": view["camera"]["yaw"],
                    "pitch": view["camera"]["pitch"],
                },
            ),
            (
                "camera",
                {"mode": "first", "hud": not view["gui"]["hidden"], "fov": view["camera"]["settingFov"]},
            ),
            ("control", {"action": "mode", "mode": cfg["gameMode"]}),
        ):
            if arena and op == "reset":
                continue
            try:
                b.call(op, **args)
                run["cleanup"].append(op)
            except ERRORS as exc:
                run["errors"].append(dict(code="cleanup_failed", action=op, message=str(exc)))
        run["complete"] = (
            len(run["scenes"]) == len(jobs)
            and not run["errors"]
            and not any(read(folder / name / "record.json")["errors"] for name in run["scenes"])
        )
        write(folder / "run.json", run)
    return run
