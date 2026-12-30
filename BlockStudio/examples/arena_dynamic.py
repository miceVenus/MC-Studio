"""Rehearse the WorldStudio 05 handoff without a server. All cast times here are simulated."""

from __future__ import annotations

import argparse
import copy
import shutil
from pathlib import Path

from blockstudio import (
    Arena,
    assemble,
    check_arena_timing,
    compare_arena,
    compile_scene,
    import_template,
    verify_arena,
)
from blockstudio.common import dumps, load, require, save
from blockstudio.markers import digest
from blockstudio.state import add
from blockstudio.web_io import publish, sha256


def layout(folder):
    compiled = assemble(folder / "layout")
    return {add(compiled.source["origin"], p): str(c.state) for p, c in compiled.grid.items()}


def patch(path, origin):
    result = compile_scene(import_template(path.read_bytes(), "test:patch"))
    return {add(origin, p): str(c.state) for p, c in result.grid.items()}


def check(folder, out, cache=None, jdk=None):
    from WorldStudio.arena import blocks
    from WorldStudio.arena_lab import fixture, materialize, oracle

    require(bool(cache) == bool(jdk), "Pass both --cache and --jdk, or omit both.")
    assets = folder / "block-assets"
    field = folder / "cover/0/dynamic"
    placed = field / "cover.json"
    arena = Arena(placed)
    scene = load(field / "placement.json")
    plan = load(assets / "dynamic.json")
    checked = verify_arena(assets)
    require(
        checked["passed"] and checked["revision"] == arena.revision, "Check the translated cover revision."
    )
    checksums = load(folder / "checksums.json")
    paths = [placed, field / "placement.json", assets / "arena.json", assets / "dynamic.json"]
    for p in paths:
        require(sha256(p) == checksums[p.relative_to(folder).as_posix()], "Handoff file changed", file=p.name)

    op = plan["operations"][0]
    at = op["tick"]
    ticks = [at - 1, at, at + 1]
    insert = patch(assets / op["patch"], op["origin"])
    clear = patch(assets / "patches/clear.nbt", op["origin"])
    slot = [tuple(arena.world(p)) for p, _ in arena.slot]
    require(set(slot) == insert.keys() == clear.keys(), "Patch covers unexpected cells")
    initial = layout(field)
    after = initial | insert
    require(
        initial == blocks(scene) and all(initial[p] == "minecraft:air" for p in slot),
        "Initial layout mismatch",
    )
    require(after == layout(field.parent / "wall"), "Inserted layout differs from the full wall")
    require(after | clear == initial, "Clearing the wall did not restore the initial layout")

    def volume(states):
        data = {
            "bounds": scene["bounds"],
            "rays": scene["rays"],
            "fills": [{"box": list(p) * 2, "state": state} for p, state in sorted(states.items())],
        }
        return {**data, "revision": digest(data)}

    volumes = [volume(initial), volume(after)]
    answers = oracle(volumes, cache, jdk) if cache else [None, None]
    who = {
        "actor": "test-actor",
        "cast": "simulated-T4",
        "dimension": scene["dimension"],
        "startGameTime": 1000,
    }
    snapshots = []
    observed = {}
    for t in ticks:
        i = int(t >= at)
        states = after if i else initial
        if answers[i] is not None:
            decoded = materialize(volumes[i], answers[i])
            require(decoded == states, "Native block readback mismatch", tick=t)
            states = decoded
        index = fixture(out / f"t{t}", scene, states, answer=answers[i])
        doc = load(index)
        stamp = doc["arena"]
        stamp.update(instance=who, skillTick=t, gameTime=who["startGameTime"] + t)
        for tile in doc["tiles"]:
            tile["gameTime"] = stamp["gameTime"]
        save(index, doc)
        snapshots.append(index)
        beam = stamp["rays"]["beam"]
        require(beam["status"] in ("clear", "blocked"), "Unknown probe result")
        observed[i] = {
            "slot": [{"cell": list(p), "state": states[p]} for p in slot],
            "first": beam.get("at"),
            "endpoint": beam["end"],
        }

    for name in ("case.json", "dynamic.json", "geometry.json", "patches/insert.nbt", "patches/clear.nbt"):
        (out / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(assets / name, out / name)
    shutil.copyfile(field / "placement.json", out / "placement.json")
    timing = check_arena_timing(placed, placement=field / "placement.json", snapshots=snapshots)
    save(out / "timing.json", timing)
    require(timing["passed"] and timing["confirmed_insert_tick"] == at, "Frozen snapshot regression failed")

    def simulate(when):
        frames = []
        for t in plan["required_ticks"]:
            sample = copy.deepcopy(observed[int(t >= when)])
            if t not in arena.spec["ray_ticks"]:
                sample.pop("first")
                sample.pop("endpoint")
            frames.append({"tick": t, "gameTime": who["startGameTime"] + t, **sample})
        return {
            "format": "blockstudio.arena-readback/1",
            "source": "synthetic",
            "variant": "dynamic",
            "id": arena.spec["id"],
            "revision": arena.revision,
            "instance": "worldstudio-05-offline",
            **who,
            "frames": frames,
        }

    good = simulate(at)
    full = compare_arena(placed, good)
    require(full["passed"], "Full cast regression failed")
    save(out / "full.json", full)
    missing = simulate(at)
    missing["frames"] = [row for row in missing["frames"] if row["tick"] != at]
    samples = {}
    for name, data, expected, confirmed in (
        ("control", good, "passed", at),
        ("late", simulate(at + 1), "failed", at + 1),
        ("missing", missing, "unverified", None),
    ):
        path = save(out / "synthetic" / f"{name}.json", data)
        result = check_arena_timing(placed, path)
        require(
            result["outcome"] == expected and result["confirmed_insert_tick"] == confirmed,
            "Unexpected timing verdict",
            sample=name,
        )
        samples[name] = {k: result[k] for k in ("outcome", "confirmed_insert_tick", "first_failure")}

    report = {
        "format": "blockstudio.arena-rehearsal/1",
        "live_status": "not_tested",
        "geometry": timing["snapshot_scope"],
        "clock": "synthetic",
        "case_revision": arena.revision,
        "placement_revision": scene["revision"],
        "slot": arena.anchors["slot"],
        "insert_sha256": sha256(out / "patches/insert.nbt"),
        "clear_sha256": sha256(out / "patches/clear.nbt"),
        "layout_cells": len(initial),
        "changed_cells": len(insert),
        "restored": True,
        "full_samples": full["samples"],
        "rays": full["ray_samples"],
        "window": timing["window"],
        "controls": samples,
    }
    save(out / "report.json", report)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, help="Extracted WorldStudio 05 handoff")
    parser.add_argument("--cache", type=Path)
    parser.add_argument("--jdk", type=Path)
    parser.add_argument("-o", "--output", required=True, type=Path)
    args = parser.parse_args()
    with publish(args.output) as root:
        result = check(args.folder, root, args.cache, args.jdk)
    print(dumps(result))
