"""Recheck the 05 arena recordings from the receipts, tiles, traces and frozen photos. No bridge calls."""

from __future__ import annotations

from .client import read
from .layout import identity
from .range_cast import confirm_initial, evaluate
from .range_review import PROBE, camera_spec, world_summary
from .take_frames import checked, local
from .take_plan import confirm_material_camera, digest, require
from .world_review import confirm_frame


def verify_restore(folder, scene, stamp, session):
    from WorldStudio.arena import blocks

    receipt, restored = (read(folder / name) for name in ("receipt.json", "restore.json"))
    before, after = (read(folder / name) for name in ("before.json", "after.json"))
    require(
        identity(receipt) == identity(restored) == read(folder / "identity.json")
        and receipt["session"] == session
        and receipt["state"] == "complete"
        and restored["state"] == "restored"
        and receipt["placed"] == restored["restored"] == stamp["chunks"]
        and receipt["policy"] == "loaded"
        and not receipt["translated"]
        and receipt["origin"] == scene["bounds"][:3]
        and receipt["dimension"] == scene["dimension"]
        and receipt["seed"] == scene["seed"]
        and receipt["layoutSha256"] == receipt["revision"] == stamp["layout"],
        "layout",
        receipt["instanceId"],
        "original complete and restored layout",
        "mixed_capture",
    )
    require(
        before["states"] == after["states"]
        and before["sha256"] == after["sha256"] == digest(before["states"])
        and len(before["states"]) == stamp["records"] == receipt["records"]
        and [tuple(p) for p, _ in before["states"]] == sorted(blocks(scene)),
        "restoration",
        after["sha256"],
        before["sha256"],
        "restore_mismatch",
    )
    return identity(receipt)


def verify_photos(folder, scene, env, world, recording=None):
    views = []
    instance = world["observed"].get("instance")
    if recording:
        for check in recording["checks"]:
            views.append(
                (f"tick-{check['tick']:03}", None, check["gameTime"], check["probe"]["rays"]["beam"])
            )
        require(recording["images"] == [v[0] for v in views], "photos", recording["images"], "required ticks")
    else:
        for cam in [*scene["cameras"], None]:
            views.append(
                (
                    cam["id"] if cam else "player",
                    cam,
                    world["observed"]["gameTime"],
                    world["observed"]["rays"]["beam"],
                )
            )
    ref = None
    for name, cam, clock, ray in views:
        photo = read(local(folder, name + ".json"))
        info = dict(
            session=env["session"],
            observer=env["observer"],
            dimension=scene["dimension"],
            gameMode="spectator" if cam else "survival",
        )
        confirm_frame(photo, camera_spec(scene, cam), info, ref)
        if cam and scene["case"] == "flat":
            confirm_material_camera(photo, cam["camera"])
        require(
            photo["instance"] == instance
            and photo["placementRevision"] == scene["revision"]
            and photo["image"] == "raw/" + name + ".png"
            and photo["overlay"] == "overlay/" + name + ".png"
            and photo["dayTime"] == scene["dayTime"]
            and not photo["rain"]
            and not photo["thunder"]
            and photo["context"]["gameTime"] == clock
            and photo["ray"] == ray
            and not photo["boxes"]
            and not photo["guides"]
            and photo["matrices"]
            and photo["terrain"]["stableFrames"] >= 6
            and (
                not recording
                or (
                    photo["context"]["traceId"] == recording["traceId"]
                    and photo["context"]["caseTick"] == clock - recording["startGameTime"]
                )
            ),
            name,
            photo["context"],
            "aligned frozen photo",
            "mixed_capture",
        )
        checked(folder, photo["image"], photo["sha256"])
        checked(folder, photo["overlay"], photo["overlaySha256"])
        if recording and ref is None:
            ref = photo
    return len(views)


def verify_window(folder, site, recording):
    from blockstudio import check_arena_timing

    bindings = [folder / "ticks" / str(t) / "binding.json" for t in (84, 85, 86)]
    instance = {k: recording[k] for k in ("actor", "cast", "dimension", "startGameTime")}
    for t, file in enumerate(bindings, 84):
        link = read(file)
        require(
            link["layout"] == recording["layout"]
            and link["instance"] == instance
            and link["sample"] == next(c for c in recording["checks"] if c["tick"] == t)
            and link["comparison"] == ("dynamic" if t == 84 else "wall"),
            "binding",
            t,
            "same cast, layout and frozen check",
            "mixed_capture",
        )
    # Reconstruct the slot from the hashed WorldProbe tiles, independently of take.sample.
    window = check_arena_timing(
        site / "cover.json", placement=site / "placement.json", snapshots=bindings, require_server=True
    )
    require(
        window["live_status"] == "passed"
        and window["confirmed_insert_tick"] == 85
        and window["confirmed_insert_game_time"] == recording["startGameTime"] + 85,
        "wall_timing",
        window["first_failure"],
        "empty, wall, wall",
        "probe_mismatch",
    )
    return window


def verify(pack, root, plan):
    from blockstudio import compare_arena
    from WorldStudio.arena_review import review

    report = read(root / "report.json")
    env = read(root / "environment.json")
    require(
        report["ok"]
        and report["live"]
        and not report.get("cleanupErrors")
        and report["session"] == env["session"]
        and report["checksums"] == plan["checksums"]
        and report["mods"][PROBE] == plan["probe"]
        and len(report["mods"]) == 2,
        "report",
        report.get("firstFailure"),
        "completed recording from this handoff",
        "mixed_capture",
    )
    results = {}
    for key, stamp in plan["cases"].items():
        group, case = key.split("/")
        site = pack / group / "0" / case
        scene = read(site / "placement.json")
        flat = read(site.parent / "flat/placement.json")
        folder = local(root, key)
        summary = report["results"][key]
        layout = verify_restore(folder, scene, stamp, env["session"])
        files = dict(readback=folder / "capture/readback/index.json")
        if case != "flat":
            files["baseline"] = root / group / "flat/capture/readback/index.json"
        world, _, mismatches = review(scene, flat, files)
        require(
            report["cases"][key] == stamp
            and summary == read(folder / "summary.json")
            and summary["ok"]
            and summary["restored"]
            and summary["instanceId"] == layout["instanceId"]
            and not mismatches
            and world["status"] == "pass"
            and world["serverClipVerified"]
            and summary["geometry"] == world_summary(world),
            key,
            world.get("firstFailure"),
            "matching placement, rollback and WorldProbe tiles",
        )
        recording = None
        item = dict(restored=stamp["records"], first=world["observed"]["rays"]["beam"].get("at"))
        if group == "cover":
            recording = read(folder / "record.json")
            confirm_initial(scene, compare_arena(scene["cover"]["placedCase"], world))
            require(
                recording["layout"] == layout
                and recording["observer"] == env["observer"]
                and recording["session"] == env["session"]
                and recording["placementRevision"] == scene["revision"]
                and world["observed"]["instance"]
                == {k: recording[k] for k in ("cast", "actor", "startGameTime", "dimension")}
                and world["observed"]["skillTick"] == 0,
                key,
                recording["cast"],
                "bound initial snapshot",
                "mixed_cast",
            )
            cast = evaluate(scene, recording, folder, verify=True)
            require(all(v == summary[k] for k, v in cast.items()), key, None, "original cast summary")
            item.update(samples=cast["samples"], hitTicks=cast["hitTicks"], proofFrames=cast["proofFrames"])
            if case == "dynamic":
                window = verify_window(folder, site, recording)
                item.update(
                    confirmedInsertTick=window["confirmed_insert_tick"],
                    gameTime=window["confirmed_insert_game_time"],
                )
        item.update(photos=verify_photos(folder, scene, env, world, recording))
        results[key] = item
    return dict(ok=True, live=False, session=env["session"], verified=results)
