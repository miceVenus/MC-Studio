"""Apply one bounded WorldStudio patch, collect paired images and restore by receipt."""

from __future__ import annotations

import argparse
import hashlib
import math
import shutil
import uuid
from pathlib import Path

from .client import Bridge, read, write
from .layout import identity
from .review_plan import plan_source, require, vector

ERRORS = (OSError, ValueError, TypeError, RuntimeError, KeyError, IndexError)


def binding(bridge, plan, session, seed, versions, entry):
    meta = bridge.meta
    require(meta["session"] == session and str(meta["seed"]) == str(seed), "Unconfirmed session or seed")
    require(
        meta.get("extended")
        and meta["profile"] == "minimal"
        and meta.get("reopen") is False
        and not meta.get("worldId"),
        "Use a fresh minimal --extended test instance",
    )
    root = bridge.run
    require(read(root / "instance.json") == meta, "Instance metadata changed")
    status = bridge.call("status")
    cap = status["capabilities"]["layout"]
    require(
        cap["installed"]
        and cap.get("guarded")
        and status["session"] == session
        and status["level"] == "GB_" + meta["id"]
        and status["seedText"] == str(seed)
        and not status["worldSettings"]["reopened"],
        "Invalid or unguarded test world",
    )
    actual = bridge.call("checkpoint")["versions"]
    require(
        actual["minecraft"] == meta["minecraft"]
        and "neoforge-" + actual["neoforge"] == meta["loader"]
        and all(actual.get(k) == v for k, v in versions.items()),
        "Runtime or required mod version mismatch",
    )
    installed = {}
    for path in (root / "mods").glob("*.jar"):
        with path.open("rb") as fd:
            installed[path.name] = hashlib.file_digest(fd, "sha256").hexdigest()
    require(installed == meta["mods"], "Session mod files changed")
    return {
        **plan,
        "session": session,
        "seed": str(seed),
        "observer": status["observer"],
        "level": status["level"],
        "mods": installed,
        "versions": actual,
        "entry": entry,
        "gameMode": status["worldSettings"]["effective"]["gameMode"],
    }


def check_position(status, info):
    require(
        status["session"] == info["session"]
        and status["observer"] == info["observer"]
        and status["level"] == info["level"]
        and status["seedText"] == info["seed"]
        and status["dimension"] == info["dimension"]
        and status["frozen"],
        "Review context changed",
    )
    require(status["worldSettings"]["effective"]["gameMode"] == info["gameMode"], "Player mode changed")
    corner = status["blockOrigin"]
    require(
        any(
            o + s - 1 < c + lo or o > c + hi
            for o, s, c, (lo, hi) in zip(
                info["origin"], info["size"], corner, ((-22, 22), (-3, 16), (-22, 22))
            )
        ),
        "Layout overlaps arena. Choose a distant --entry.",
    )


def enter(bridge, info):
    status = bridge.call("freeze")
    if info["entry"] is not None:
        bridge.call("dimension", action="enter", dimension=info["dimension"], pos=info["entry"], anchor=True)
        status = bridge.call("status")
    check_position(status, info)


def aim(camera):
    x, y, z = [a - b for a, b in zip(camera["target"], camera["eye"])]
    return {"yaw": math.degrees(math.atan2(-x, z)), "pitch": -math.degrees(math.atan2(y, math.hypot(x, z)))}


def position(bridge, info, camera):
    """Keep the lab origin fixed. Never change game mode for a camera."""
    player = bridge.call("observe", limit=1)["player"]
    require(not player["held"] and not player["passenger"], "Release held inputs and dismount before review")
    eye = vector(camera["eye"])
    rotation = aim(camera)
    fov = int(camera.get("fov", 70))
    if camera["mode"] == "first_person":
        feet = eye.copy()
        feet[1] -= player["eyeHeight"]
        bridge.call("teleport", pos=feet, anchor=False, **rotation)
        bridge.call("camera", mode="first", fov=fov, hud=False)
        status = bridge.call("status")
        require(math.dist(status["observerWorld"], feet) < 0.06, "Server did not accept player feet")
    else:
        if math.dist(player["worldPos"], eye) > 32:
            require(info["gameMode"] == "spectator", "A distant free camera requires an existing spectator")
            bridge.call("teleport", pos=eye, anchor=False, **rotation)
        bridge.call("camera", mode="free", worldPos=eye, **rotation, fov=fov, hud=False)
        status = bridge.call("status")
    check_position(status, info)


def confirm_frame(shot, camera, info, reference=None):
    mode = "first" if camera["mode"] == "first_person" else "free"
    target = aim(camera)
    require(
        shot["cameraMode"] == mode
        and shot["gameMode"] == info["gameMode"]
        and shot["observer"] == info["observer"]
        and shot["dimension"] == info["dimension"]
        and shot["context"]["session"] == info["session"],
        "Incorrect camera, player or session",
    )
    require(
        math.dist(shot["worldEye"], camera["eye"]) <= 0.05
        and abs((shot["yaw"] - target["yaw"] + 180) % 360 - 180) <= 0.5
        and abs(shot["pitch"] - target["pitch"]) <= 0.5
        and shot["fov"] == camera.get("fov", 70)
        and shot.get("worldFov") is not None
        and abs(shot["worldFov"] - shot["fov"]) <= 0.5,
        "Camera deviated by more than 0.05 blocks or 0.5 degrees, or FOV changed",
    )
    proof = shot["terrain"]["review"]
    require(proof["ready"] and 0 < proof["rebuiltFrame"] < shot["frame"], "Missing redraw evidence")
    if reference:
        require(abs(reference["worldFov"] - shot["worldFov"]) <= 0.1, "Unpaired world projections")
        for key in ("width", "height", "pose", "particles", "rain", "thunder", "dayTime", "gameMode", "fov"):
            require(reference[key] == shot[key], f"Unpaired frames: {key} changed")
        require(math.dist(reference["worldEye"], shot["worldEye"]) < 0.05, "Unpaired frame eyes")


def capture(bridge, info, camera, cells, root, relative, reference):
    position(bridge, info, camera)
    gate = {k: info[k] for k in ("session", "seed", "dimension")}
    gate["cells"] = cells
    shot = bridge.call(
        "photo",
        name="review_" + uuid.uuid4().hex,
        frames=5,
        timeoutFrames=480,
        observer=info["observer"],
        terrain={"review": gate, "stableFrames": 8, "minSections": 0},
    )
    confirm_frame(shot, camera, info, reference)
    source = Path(shot.pop("file")).resolve()
    require(
        source.parent == (bridge.io / "shots").resolve() and source.suffix == ".png", "Invalid frame path"
    )
    dest = root / relative
    dest.parent.mkdir(exist_ok=True, parents=True)
    shutil.copyfile(source, dest)
    shot["image"] = relative
    shot["sha256"] = hashlib.sha256(dest.read_bytes()).hexdigest()
    return shot


def recover(bridge, receipt):
    """Never reset an unrelated active job, even if the client timed out after begin."""
    bridge.call("freeze")
    active = bridge.call("layout", action="status")
    if active["state"] == "idle":
        return {"state": "idle"}
    require(identity(active) == identity(receipt), "Different layout active. Refusing to reset it.")
    result = bridge.reset_layout(active)
    require(result["state"] == "restored", result.get("error", "Layout recovery incomplete"))
    return result


def intact(root, report, key):
    """A verified entry is reusable only while its three original images are still present."""
    index = report["verified"].get(key)
    if not isinstance(index, int) or not 1 <= index <= len(report["attempts"]):
        return False
    frames = report["attempts"][index - 1]["images"][key]
    for phase in ("before", "after", "restored"):
        shot = frames[phase]
        path = (root / shot["image"]).resolve()
        if not path.is_relative_to(root) or not path.is_file():
            return False
        if hashlib.sha256(path.read_bytes()).hexdigest() != shot["sha256"]:
            return False
    return True


def execute(
    bridge, review, out, *, session, seed, entry=None, checks=(), watch=(), versions=None, resume=False
):
    """Confirmed session only. A fresh output directory forms a durable recovery journal."""
    with plan_source(review, checks, watch) as (plan, changes, cameras, folder):
        info = binding(bridge, plan, session, seed, versions or {}, None if entry is None else vector(entry))
        root = Path(out).resolve()
        journal = root / "results.json"
        if resume:
            report = read(journal)
            require(report.get("format") == "gamebridge.world-review/1", "Invalid recovery journal")
            require(report["binding"] == info, "Review inputs or session differ from the original attempt")
        else:
            root.mkdir(parents=True, exist_ok=False)
            report = {
                "format": "gamebridge.world-review/1",
                "binding": info,
                "attempts": [],
                "verified": {},
                "ok": False,
                "restored": False,
            }
            write(journal, report)
        if report.get("pending"):
            report["recovery"] = recover(bridge, report["pending"])
            report.pop("pending")
            write(journal, report)
        require(bridge.call("layout", action="status")["state"] == "idle", "Another layout is active")
        selected = [c for c in cameras if not intact(root, report, c["id"])]
        for camera in selected:
            report["verified"].pop(camera["id"], None)
        if selected:
            run_attempt(bridge, folder, changes, selected, root, report)
        return {
            "ok": report["ok"],
            "report": str(journal),
            "restored": report["restored"],
            "verified": list(report["verified"]),
            "error": report["attempts"][-1].get("error"),
            "pending": report.get("pending"),
        }


def run_attempt(bridge, folder, changes, cameras, root, report):
    info = report["binding"]
    attempt = {"images": {c["id"]: {} for c in cameras}, "reads": {}, "errors": []}
    report["attempts"].append(attempt)
    num = len(report["attempts"])
    report.update(ok=False, restored=False)
    journal = root / "results.json"
    kwargs = {k: info[k] for k in ("seed", "dimension")}
    before = [{"at": v["at"], "state": v["before"]} for v in changes]
    after = [{"at": v["at"], "state": v["after"]} for v in changes]

    def save():
        write(journal, report)

    def stage(receipt):
        report["pending"] = identity(receipt)
        save()

    def record(receipt):
        attempt["receipt"] = receipt
        save()

    def verify(phase, cells):
        check_position(bridge.call("status"), info)
        result = bridge.check_blocks(cells, **kwargs)
        attempt["reads"][phase] = result
        save()
        require(result["ok"], f"{phase}: {len(result['conflicts'])} block conflicts")
        return result["cells"]

    def pictures(phase, cells):
        for index, camera in enumerate(cameras):
            data = attempt["images"][camera["id"]]
            name = f"attempt-{num}/{index:03d}-{phase}.png"
            try:
                data[phase] = capture(bridge, info, camera, cells, root, name, data.get("before"))
            except ERRORS as exc:
                attempt["errors"].append(f"{camera['id']}/{phase}: {exc}")
            save()

    try:
        save()
        enter(bridge, info)
        position(bridge, info, cameras[0])
        rows = verify("before", before + info["watch"])
        watches = [{"at": v["at"], "state": v["state"]} for v in rows[len(before) :]]
        before += watches
        after += watches
        pictures("before", before)
        require(not attempt["errors"], "Baseline incomplete. No patch applied")
        check_position(bridge.call("status"), info)
        receipt = bridge.place_layout(
            folder,
            revision=info["layoutSha256"],
            policy="loaded",
            changes=changes,
            staged=stage,
            progress=record,
            **kwargs,
        )
        record(receipt)
        require(
            receipt["state"] == "complete" and receipt["written"] == len(changes),
            receipt.get("error", "Partial write"),
        )
        verify("after", after)
        pictures("after", after)
    except ERRORS as exc:
        attempt["errors"].append(str(exc))
    finally:
        if report.get("pending"):
            try:
                attempt["reset"] = recover(bridge, report["pending"])
                verify("restored", before)
                report.pop("pending")
                report["restored"] = True
                save()
                pictures("restored", before)
            except ERRORS as exc:
                attempt["errors"].append(f"restore: {exc}")
        else:
            attempt["noWrite"] = True
        if report["restored"] and attempt["reads"].get("after", {}).get("ok"):
            for key, images in attempt["images"].items():
                if all(k in images for k in ("before", "after", "restored")):
                    report["verified"][key] = num
        report["ok"] = all(key in report["verified"] for key in info["checks"]) and not attempt["errors"]
        if attempt["errors"]:
            attempt["error"] = attempt["errors"][0]
        save()


def command(argv, name, timeout, offline=False):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--check", action="append", default=[], dest="checks")
    parser.add_argument("--watch", action="append", nargs=3, type=int, default=[])
    if offline:
        args = parser.parse_args(argv)
        with plan_source(args.source, args.checks, args.watch) as (plan, *_):
            return {"ok": True, "gameVerified": False, **plan}
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--session", required=True)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--entry", type=float, nargs=3)
    parser.add_argument("--versions", type=Path)
    parser.add_argument("--resume", action="store_true")
    args = vars(parser.parse_args(argv))
    source = args.pop("source")
    if args["versions"]:
        args["versions"] = read(args["versions"])
        require(isinstance(args["versions"], dict), "Expected a mod ID to version mapping")
    return execute(Bridge(name, timeout), source, **args)
