"""Bind material takes to a WorldStudio flat control. Replays need no live layout or Studio checkout."""

from __future__ import annotations

import math
from contextlib import contextmanager
from pathlib import Path

from ._shared import arena as placement
from .client import read, write
from .layout import identity, read_layout
from .take_plan import DISTANCES, digest, load, require
from .world_review import aim


def validate_arena(p):
    binding = p["camera"]["arena"]
    s = binding["placement"]
    require(
        s["format"] == "world-arena-placement/1"
        and s["group"] == "control"
        and s["case"] == "flat"
        and "cover" not in s
        and s["dimension"] == "minecraft:overworld"
        and str(p["seed"]) == s["seed"]
        and s["weather"] == "clear"
        and s["revision"] == placement.placement_revision(s)
        and s["anchorRevision"] == placement.anchor_revision(s)
        and sorted(v["distance"] for v in s["cameras"]) == list(DISTANCES),
        "arena",
        s.get("id"),
        "matching WorldStudio flat control and four cameras",
        "stale_revision",
    )
    base = s["anchors"]["boss"]
    for v in s["cameras"]:
        cam = v["camera"]
        eye = v["eye"]
        expected = aim(v)
        require(
            cam["mode"] == "free"
            and cam["hud"] is False
            and cam["worldPos"] == eye
            and set(cam) == {"mode", "worldPos", "yaw", "pitch", "fov", "hud"}
            and cam["fov"] == p["camera"]["fov"]
            and v["target"] == s["anchors"]["focus"]
            and v["observer"]["anchor"] is False
            and math.dist(v["observer"]["pos"], eye) <= 32
            and abs(math.hypot(eye[0] - base[0], eye[2] - base[2]) - v["distance"]) < 0.001
            and abs(eye[1] - base[1] - p["camera"]["height"]) < 0.001
            and abs(cam["pitch"] - expected["pitch"]) < 0.01
            and abs((cam["yaw"] - expected["yaw"] + 180) % 360 - 180) < 0.01,
            v["id"],
            cam,
            "free camera aimed at the placement focus",
            "camera_drift",
        )


def bind(source, directory):
    from .range_review import enable_studios

    enable_studios()
    from WorldStudio.arena import blocks, compile_arena

    p = load(source)
    site = Path(directory).resolve(strict=True)
    s = read(site / "placement.json")
    report = read(site / "report.json")
    info = report["layout"]
    compiled = compile_arena(read(site.parent / "arena.json"), "flat")
    layout = read_layout(site / "layout", revision=info["revision"])
    require(
        s == compiled
        and report["placementRevision"] == s["revision"]
        and report["status"] in ("pass", "planned")
        and layout["origin"] == s["bounds"][:3]
        and len(layout["files"]) == len(s["chunks"])
        and info["records"] == len(blocks(s)),
        "arena",
        s.get("revision"),
        "original flat layout and matching arena recipe",
        "stale_revision",
    )
    camera = s["cameras"][0]
    arena = dict(placement=s, layout=info["revision"])
    require(
        p["camera"].get("arena", arena) == arena, "arena", s["revision"], "pinned placement", "stale_revision"
    )
    return load(
        {
            **p,
            "camera": dict(
                p["camera"],
                arena=arena,
                fov=camera["camera"]["fov"],
                height=round(camera["eye"][1] - s["anchors"]["boss"][1], 8),
            ),
        }
    )


def verify_run(folder, run, arena):
    require(
        "layout" in run and run.get("restored"),
        "layout",
        run.get("errors"),
        "completed rollback",
        "restore_mismatch",
    )
    info = run["layout"]
    start = read(folder / "receipt.json")
    end = read(folder / "restore.json")
    before = read(folder / "before.json")
    after = read(folder / "after.json")
    require(
        run["mode"] == "material"
        and identity(start) == identity(end) == info
        and info["session"] == run["environment"]["session"]
        and info["layoutSha256"] == info["revision"] == arena["layout"]
        and start["state"] == "complete"
        and start["policy"] == "loaded"
        and not start["translated"]
        and end["state"] == "restored"
        and start["placed"] == end["restored"] == len(arena["placement"]["chunks"])
        and start["origin"] == arena["placement"]["bounds"][:3]
        and start["seed"] == arena["placement"]["seed"]
        and start["dimension"] == arena["placement"]["dimension"]
        and before["states"] == after["states"]
        and len(before["states"]) == start["records"]
        and before["sha256"] == after["sha256"] == digest(before["states"]),
        "layout",
        info["instanceId"],
        "verified material layout and rollback",
        "mixed_capture",
    )


@contextmanager
def placed(b, p, site, folder, run, status):
    from WorldStudio.arena import blocks

    from .range_review import move_center, restore_case, volume

    binding = p["camera"]["arena"]
    s = binding["placement"]
    require(
        b.meta.get("extended")
        and not status["actors"]
        and status["capabilities"]["layout"].get("materialFixture"),
        "arena",
        status["level"],
        "idle extended benchmark with material fixtures",
    )
    staged = []

    def stage(row):
        staged.append(row)
        write(folder / "identity.json", row)

    b.call("control", action="mode", mode="spectator")
    move_center(b, s)
    before = volume(b, s)
    write(folder / "before.json", before)
    try:
        b.call("time", value=s["dayTime"])
        b.call("weather", rain=False, thunder=False)
        receipt = b.place_layout(
            Path(site) / "layout",
            revision=binding["layout"],
            policy="loaded",
            dimension=s["dimension"],
            seed=s["seed"],
            staged=stage,
        )
        write(folder / "receipt.json", receipt)
        require(
            receipt["state"] == "complete" and not receipt["translated"],
            "layout",
            receipt["state"],
            "complete",
        )
        run["layout"] = identity(receipt)
        actual = volume(b, s)
        design = blocks(s)
        require(
            actual["states"] == [[list(k), design[k]] for k in sorted(design)],
            "blocks",
            actual["sha256"],
            "flat control matches placement",
            "block_conflict",
        )
        run["placedSHA256"] = actual["sha256"]
        yield run["layout"]
    finally:
        try:
            after = restore_case(b, s, staged, folder)
            run["restored"] = before["states"] == after["states"]
            require(run["restored"], "restore", after["sha256"], before["sha256"], "restore_mismatch")
        finally:
            b.call("time", value=status["dayTime"])
            b.call("weather", rain=status["weather"] == "rain", thunder=status["weather"] == "thunder")
