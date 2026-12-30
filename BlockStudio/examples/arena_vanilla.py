"""Optional offline integration check. Use local vanilla 1.21.1 classes via WorldStudio's Java probe."""

from __future__ import annotations

import argparse
import math
from pathlib import Path

from blockstudio import compile_scene, import_template, verify_arena
from blockstudio.common import dumps, load, require, save
from blockstudio.markers import digest
from blockstudio.state import add
from blockstudio.web_io import publish


def fills(path, origin):
    """Only the delivered NBT defines the volume written to the in-memory block getter."""
    raw = compile_scene(import_template(path.read_bytes(), "test:arena"))
    return [{"box": list(add(p, origin)) * 2, "state": str(cell.state)} for p, cell in raw.grid.items()]


def check(pack, output, cache, jdk):
    from WorldStudio.arena_lab import materialize, oracle

    manifest = verify_arena(pack)
    geometry = load(pack / "geometry.json")
    a = geometry["anchors"]
    start = a["axis"]["origin"]
    delta = [x - y for x, y in zip(a["axis"]["aim"], start)]
    end = [x + v * a["axis"]["range"] / math.hypot(*delta) for x, v in zip(start, delta)]
    rays = {
        "ray": {"start": start, "end": end},
        "center_sight": {"start": start, "end": a["player"]["center"]},
    }
    origin = geometry["origin"]
    bounds = origin + [lo + n - 1 for lo, n in zip(origin, geometry["size"])]
    expect = load(pack / "expected.json")["static"]
    slot = geometry["slot"]
    cells = load(pack / "cells.json")["cells"]
    designs = {k: fills(pack / "structures" / k / "structure.nbt", origin) for k in expect}
    plan = load(pack / "dynamic.json")
    insert = plan["operations"][0]
    designs["insert"] = designs[plan["base"]] + fills(pack / insert["patch"], insert["origin"])
    designs["reset"] = designs["insert"] + fills(
        pack / "patches/clear.nbt", geometry["rollback"]["reset_origin"]
    )
    plans = []
    for design in designs.values():
        data = {"bounds": bounds, "rays": rays, "fills": [{"box": bounds, "state": "minecraft:air"}, *design]}
        plans.append({**data, "revision": digest(data)})

    rows = {}
    for key, scene, answer in zip(designs, plans, oracle(plans, cache, jdk), strict=True):
        base = {"insert": "wall", "reset": "empty"}.get(key, key)
        observed = materialize(scene, answer)
        differences = [c["cell"] for c in cells if observed[tuple(c["cell"])] != c["states"][base]]
        frame = {
            "expected": base,
            "revision": answer["revision"],
            "wrong_cells": differences,
            "slot": [{"cell": c["cell"], "state": observed[tuple(c["cell"])]} for c in slot],
            "rays": answer["rays"],
            "passed": not differences,
        }
        for k, actual in frame["rays"].items():
            target = expect[base][k]
            first = target["first"]
            actual["error"] = math.dist(actual["end"], target["endpoint"])
            frame["passed"] &= (
                actual["status"] == ("blocked" if first else "clear")
                and actual.get("at") == (first["cell"] if first else None)
                and actual["error"] < 0.0001
            )
        rows[key] = frame

    report = {
        "format": "blockstudio.arena-vanilla/1",
        "scope": "vanilla-offline",
        "minecraft": "1.21.1",
        "revision": manifest["revision"],
        "live_status": "not_tested",
        "states": rows,
        "passed": all(row["passed"] for row in rows.values()),
    }
    with publish(output) as folder:
        save(folder / "report.json", report)
        save(folder / "volumes.json", plans)
    require(report["passed"], "Vanilla collision or state mismatch. Inspect report.json.")
    return {
        "passed": True,
        "scope": report["scope"],
        "states": list(rows),
        "report": str(output / "report.json"),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pack", type=Path)
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--jdk", type=Path, required=True)
    parser.add_argument("-o", "--output", type=Path, required=True)
    print(dumps(check(**vars(parser.parse_args()))))
