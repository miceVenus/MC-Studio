"""Package a finished BattleStudio range run with independent 04 and 05 checks."""

import argparse
import json
import math
import shutil
from pathlib import Path

from blockstudio import check_arena_timing, compare_arena
from studio_common.project import staged_directory
from WorldStudio.arena_review import blocks, compare_rays, recorded

from .collect import PROBE, PROBE_SHA, ROOT, SCENES, check_fixture, digest, read, save
from .crosscheck import compare
from .evidence import decode, insertion, require, slot

SHOTS = {"T1": [96, 109], "T2": [], "T3": [], "T4": [], "T5-before": [96, 109], "T5-after": [96, 110]}


def cover_record(placement, identity, world, frames):
    samples = []
    for f in frames:
        r = dict(tick=f["skillTick"], gameTime=f["gameTime"], slot=slot(f["slotMask"]))
        beam = f["laser"]
        if beam:
            r.update(first=beam.get("block"), endpoint=beam["endpoint"], center_clear=beam["clear"])
        samples.append(r)
    return dict(
        format="blockstudio.arena-readback/1",
        source="server",
        instance=world,
        **identity,
        id=placement["cover"]["id"],
        revision=placement["cover"]["placedRevision"],
        variant="empty" if placement["case"] == "flat" else placement["case"],
        frames=samples,
    )


def snapshot(cover, placed, path, identity, f, mods):
    t = f["skillTick"]
    cells, missing, stamp, meta = recorded(path, placed)
    require(
        not missing
        and len(cells) == 10868
        and stamp["scope"] == "worldprobe"
        and stamp["instance"] == identity
        and stamp["gameTime"] == f["gameTime"]
        and stamp["skillTick"] == t
        and stamp["dayTime"] == 6000
        and stamp["weather"] == "clear"
        and read(path)["mods"] == mods,
        f"WorldProbe capture not bound at {path}",
    )
    # Keep the actual dynamic placement identity even after the slot changes.
    target = "wall" if placed["case"] == "dynamic" and t >= 85 else placed["case"]
    reference = read(cover / target / "placement.json")
    require(placed["rays"] == reference["rays"], "Cannot compare different world rays")
    predicted = read(cover / target / "report.json")["predicted"]
    issues = compare_rays(predicted, stamp["rays"])
    diff = [list(pos) for pos, state in blocks(reference).items() if cells.get(pos) != state]
    changed = [list(pos) for pos, state in blocks(placed).items() if cells.get(pos) != state]
    beam = stamp["rays"]["beam"]
    delta = math.dist(f["laser"]["endpoint"], beam["end"])
    ok = not diff and not issues and f["laser"]["block"] == beam["at"] and delta <= 1e-5
    return dict(
        skillTick=t,
        gameTime=f["gameTime"],
        path=f"{t}/readback/index.json",
        **meta,
        originalCase=placed["case"],
        compareWith=target,
        changedFromPlacement=changed,
        blockCount=len(cells),
        mismatches=diff,
        clipIssues=issues,
        beam=beam,
        endpointDelta=delta,
        passed=ok,
    )


def check_pose(scene, f, anchors, prediction):
    t = f["skillTick"]
    side = (
        scene == "T2"
        and t >= 14
        or scene.startswith("T5-")
        and 97 <= t < (108 if scene == "T5-before" else 110)
    )
    feet = anchors["sidestep" if side else "player"]
    eye = [feet[0], anchors["eye"][1], feet[2]]
    values = {
        "actor": math.dist(f["actorFeet"], anchors["boss"]),
        "yawDegrees": abs(f["yaw"]),
        "player": math.dist(f["feet"], feet),
        "eye": math.dist(f["eye"], eye),
    }
    r = f["laser"]
    if r:
        values.update(
            origin=math.dist(r["origin"], anchors["beamOrigin"]),
            aim=math.dist(r["aim"], anchors["aim"]),
            endpoint=math.dist(r["endpoint"], prediction["end"]),
            distance=abs(r["distance"] - prediction["distance"]),
        )
    return values


def process(root, dest, scene, env, reference=None):
    cover = root / "cover/0"
    variant = SCENES[scene]
    source = cover / variant
    placed = read(source / "placement.json")
    plan = read(source / "report.json")
    wall = read(cover / "wall/report.json")
    receipt = read(dest / "placement.json")
    restored = read(dest / "reset.json")
    arm = read(dest / "cast.json")
    require(
        receipt["state"] == "complete"
        and receipt["verified"] == receipt["placed"] == 12
        and receipt["revision"] == plan["layout"]["revision"] == restored["revision"]
        and receipt["instanceId"] == restored["instanceId"]
        and receipt["origin"] == placed["bounds"][:3]
        and receipt["policy"] == "loaded"
        and receipt["records"] == 10868
        and receipt["seed"] == "771"
        and receipt["dimension"] == arm["dimension"] == placed["dimension"]
        and receipt["session"] == restored["session"] == env["session"]
        and restored["state"] == "restored"
        and restored["restored"] == 12,
        f"{scene} layout receipts",
    )
    require(
        read(dest / "end.json") == dict(arm, samples=152) and not arm.get("error"), f"{scene} incomplete cast"
    )
    rows = [json.loads(line) for line in (dest / "events.jsonl").read_text("utf-8-sig").splitlines()]
    identity, frames, hits = decode(scene, arm, rows, env["session"])
    require(receipt["context"]["world"] == rows[0]["world"], "World changed")
    with (dest / "frames.jsonl").open("w", encoding="utf-8", newline="\n") as stream:
        for f in frames:
            print(json.dumps(f, separators=(",", ":"), allow_nan=False), file=stream)
    save(dest / "attacks.json", hits)
    rb = cover_record(placed, identity, rows[0]["world"], frames)
    save(dest / "arena-readback.json", rb)
    comparison = compare_arena(source / "cover.json", rb)
    save(dest / "arena-comparison.json", comparison)
    ticks = [84, 85, 86, 96] if scene == "T4" else [96]
    snapshots = [dest / str(t) / "readback/index.json" for t in ticks]
    checks = [
        snapshot(cover, placed, path, identity, frames[t], env["mods"])
        for t, path in zip(ticks, snapshots, strict=True)
    ]
    insert = None
    if scene == "T4":
        window = insertion(rows, frames)
        save(dest / "insert-window.json", window)
        timing = check_arena_timing(
            source / "cover.json", placement=source / "placement.json", snapshots=snapshots
        )
        save(dest / "timing.json", timing)
        insert = dict(
            confirmedByCast=comparison["confirmed_insert_tick"],
            confirmedByTiles=timing["confirmed_insert_tick"],
            gameTime=timing["confirmed_insert_game_time"],
            before=window[1]["laser"],
            after=window[2]["laser"],
            beforeSeq=window[1]["seq"],
            afterSeq=window[2]["seq"],
        )
        require(
            timing["passed"]
            and insert["confirmedByCast"] == insert["confirmedByTiles"] == 85
            and window[1]["slot"] == slot(0)
            and window[2]["slot"] == slot(4095)
            and window[0]["laser"] == window[1]["laser"]
            and window[2]["laser"] == window[3]["laser"] == window[4]["laser"],
            "T4 missing same-tick or adjacent evidence",
        )
    residuals = {}
    mismatch = []
    for f in frames:
        t = f["skillTick"]
        prediction = (wall if scene == "T4" and t >= 85 else plan)["predicted"]["beam"]
        errors = check_pose(scene, f, placed["anchors"], prediction)
        for k, v in errors.items():
            residuals[k] = max(residuals.get(k, 0), v)
        r = f["laser"]
        if max(errors.values()) > plan["tolerance"] or (
            r and (r["block"] != prediction["at"] or r["beforeAim"] != prediction["beforeAim"])
        ):
            mismatch.append(t)
    actual = [h["skillTick"] for h in hits]
    losses = [h["skillTick"] for h in hits if h["hpLost"] > 0]
    active = [f for f in frames if f["phase"] == "active"]
    ok = (
        not mismatch
        and comparison["passed"]
        and all(c["passed"] for c in checks)
        and actual == losses == SHOTS[scene]
        and frames[0]["hpBefore"] == 20
        and all(h["accepted"] and h["requested"] == h["hpLost"] == 2 for h in hits)
    )
    report = dict(
        scene=scene,
        instance=identity,
        targetUUID=arm["target"],
        traceId=rows[0]["traceId"],
        placementRevision=placed["revision"],
        anchorRevision=placed["anchorRevision"],
        layoutRevision=receipt["revision"],
        layoutInstance=receipt["instanceId"],
        layoutCase=variant,
        restored=True,
        samples=len(frames),
        serverRays=sum(f["laser"] is not None for f in frames),
        activeTicks=len(active),
        contacts=[f["skillTick"] for f in active if f["laser"]["contact"]],
        occluded=[f["skillTick"] for f in active if not f["laser"]["clear"]],
        attempts=actual,
        damageTicks=losses,
        hpLost=sum(h["hpLost"] for h in hits),
        hpStart=frames[0]["hpBefore"],
        hpEnd=frames[-1]["hpAfter"],
        atFire=frames[96]["laser"],
        maxAbsDelta=residuals,
        tolerance=plan["tolerance"],
        deviations=mismatch,
        observations=checks,
        insertion=insert,
        blockStudio=comparison["live_status"],
        passed=ok,
    )
    if reference and scene in ("T1", "T3", "T4"):
        verification = compare(reference / "cover" / variant, report, frames)
        report["gameBridgeControl"] = verification
        report["passed"] &= verification["passed"]
    save(dest / "evidence.json", report)
    return report


def package(root, raw, out, reference=None):
    from .report import publish

    env = read(raw / "environment.json")
    require(
        digest(root / "checksums.json") == env["checksums"]
        and env["mods"][PROBE] == PROBE_SHA
        and env["profile"] == "minimal"
        and env["settings"]["requested"]["preset"] == "benchmark",
        "Fixture or environment changed",
    )
    check_fixture(root)
    with staged_directory(out) as dest:
        shutil.copyfile(raw / "environment.json", dest / "environment.json")
        cases = []
        for scene in SCENES:
            folder = dest / scene
            folder.mkdir()
            for filename in ("cast.json", "end.json", "placement.json", "reset.json", "events.jsonl"):
                shutil.copyfile(raw / scene / filename, folder / filename)
            for t in [84, 85, 86, 96] if scene == "T4" else [96]:
                shutil.copytree(raw / scene / str(t) / "readback", folder / str(t) / "readback")
            cases.append(process(root, folder, scene, env, reference))
        require(
            len({c["instance"]["cast"] for c in cases}) == len(cases) == len({c["traceId"] for c in cases}),
            "Duplicated casts",
        )
        doc = dict(
            format="battlestudio.world-arena/1",
            scope="vanilla-server-calibration",
            hostVerified=False,
            clientVisuals=None,
            skill="lab:refraction",
            fixture="world-arena-05/cover/0",
            fixtureManifest=env["checksums"],
            patchSha256=digest(root / "block-assets/patches/insert.nbt"),
            driver="vanilla",
            emitter="minecraft:sheep",
            target="minecraft:player",
            damageSource="mob",
            amount=2,
            laserInflation=0.84,
            range=65,
            clock=dict(lock=13, focus=74, fire=96, reset=109, endExclusive=119, last=151),
            movement="controlled teleport",
            cases=cases,
            passed=all(c["passed"] for c in cases),
        )
        save(dest / "index.json", doc)
        publish(dest, doc)
        save(
            dest / "checksums.json",
            {p.relative_to(dest).as_posix(): digest(p) for p in sorted(dest.rglob("*")) if p.is_file()},
        )
    return doc


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("--fixture", type=Path, default=ROOT / "work/world-arena-05")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--reference", type=Path, help="Independent GameBridge 06 arena run")
    args = parser.parse_args()
    doc = package(args.fixture, args.run, args.out, args.reference)
    print([(c["scene"], c["attempts"], c["hpLost"], c["passed"]) for c in doc["cases"]])
    if not doc["passed"]:
        raise SystemExit("Calibration differs from baseline. See evidence.json in each case.")


if __name__ == "__main__":
    main()
