"""Offline exercise. All imitation observations are explicitly tagged synthetic."""

from __future__ import annotations

import argparse
import copy
import platform
from pathlib import Path

from blockstudio import __version__, compare_arena, export_arena, sample_arena
from blockstudio.common import dumps, load, require, save
from blockstudio.web_io import publish


def simulated(pack):
    """Use published expectations to exercise the file protocol. These are NOT measurements."""
    cfg = load(pack / "case.json")
    doc = load(pack / "expected.json")
    cells = load(pack / "cells.json")["cells"]
    start = 2000
    result = {
        "format": "blockstudio.arena-readback/1",
        "source": "synthetic",
        "id": cfg["id"],
        "revision": doc["revision"],
        "dimension": cfg["dimension"],
        "variant": "dynamic",
        "instance": "offline-a",
        "actor": "test-caster",
        "cast": "simulation-01",
        "startGameTime": start,
        "frames": [],
    }
    for expected in doc["frames"]["dynamic"]:
        tick = expected["tick"]
        row = {
            "tick": tick,
            "gameTime": start + tick,
            "slot": [
                {"cell": p["cell"], "state": p["states"][expected["structure"]]}
                for p in cells
                if p["node"].startswith("@cover_")
            ],
        }
        ray = expected["ray"]
        if ray and ("ray_ticks" not in cfg or tick in cfg["ray_ticks"]):
            row.update(
                first=ray["first"]["cell"] if ray["first"] else None,
                endpoint=ray["endpoint"],
                center_clear=expected["center_clear"],
            )
        result["frames"].append(row)
    return result


def exercise(source, output):
    with publish(output) as folder:
        pack = folder / "pack"
        report = export_arena(source, pack)
        cfg = load(pack / "case.json")
        require(report["passed"], "Fixture does not provide both blocking and passage")
        variants = {}
        for rotation in (0, 90, 180, 270):
            shifted = dict(cfg, rotation=rotation, origin=[-152, 80, -64])
            views = {k: sample_arena(shifted, k, [cfg["wall_tick"]]) for k in ("empty", "wall", "slit")}
            frames = {k: v["frames"][0] for k, v in views.items()}
            for key, data in frames.items():
                require(
                    data["ray"]["wall_hit"] == (key == "wall") and data["center_clear"] == (key != "wall"),
                    "Unexpected geometry after transform",
                    rotation=rotation,
                    variant=key,
                )
            variants[str(rotation)] = {"case": shifted, "anchors": views["wall"]["anchors"], "frames": frames}
        save(folder / "transforms.json", variants)
        t = cfg["wall_tick"]
        control = simulated(pack)
        early = copy.deepcopy(control)
        by_tick = {row["tick"]: row for row in early["frames"]}
        by_tick[t - 1].update(by_tick[t], tick=t - 1, gameTime=control["startGameTime"] + t - 1)
        missing = copy.deepcopy(control)
        missing["frames"] = [r for r in missing["frames"] if r["tick"] != t]
        cases = {}
        for name, data, expected in (
            ("control", control, "passed"),
            ("early", early, "failed"),
            ("missing", missing, "unverified"),
        ):
            path = save(folder / "synthetic" / (name + ".json"), data)
            check = compare_arena(cfg, path)
            save(folder / "synthetic" / (name + ".comparison.json"), check)
            require(check["outcome"] == expected, "Unexpected evidence result", sample=name)
            if name == "early":
                require(check["first_failure"]["tick"] == t - 1, "Wrong first failing tick")
            cases[name] = {"outcome": check["outcome"], "first_failure": check["first_failure"]}
        report.update(
            output="pack",
            transforms="transforms.json",
            observations=cases,
            engine=__version__,
            runtime=[platform.system(), platform.python_version()],
            evidence="offline",
        )
        save(folder / "report.json", report)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("-o", "--out", required=True, type=Path)
    parser.add_argument("--case", default=Path(__file__).with_name("refraction_arena.json"), type=Path)
    opts = parser.parse_args()
    print(dumps(exercise(opts.case, opts.out)))
