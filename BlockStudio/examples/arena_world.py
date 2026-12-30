"""Recheck all four orientations of WorldStudio's offline arena_lab --cover reports."""

from __future__ import annotations

import argparse
import math
from pathlib import Path

from blockstudio import compare_arena, sample_arena
from blockstudio.common import dumps, load, require


def check(root):
    """Use only the supplied files. The dynamic placement is an initial snapshot."""
    rows = []
    for rotation in (0, 90, 180, 270):
        folder = root / str(rotation)
        cfg = load(folder / "cover.json")
        require(cfg["rotation"] == rotation, "Wrong source orientation", folder=str(folder))
        tick = cfg["wall_tick"]
        for case in ("flat", "wall", "slit", "dynamic"):
            site = folder / case
            variant = "empty" if case == "flat" else case
            prediction = sample_arena(cfg, variant, [tick - 1, tick], placement=site / "placement.json")
            result = compare_arena(site / "cover.json", site / "report.json")
            require(
                result["source"] == "vanilla-offline"
                and prediction["revision"] == result["revision"]
                and prediction["placement"]["placementRevision"] == result["placementRevision"]
                and result["variant"] == variant,
                "Wrong scene or evidence for this placement",
                site=str(site),
            )
            frames = prediction["frames"]
            beam = result["observed"]
            expected = "unverified" if variant == "dynamic" else "passed"
            ok = (
                result["initial_matches"] is True
                and result["outcome"] == expected
                and frames[0]["ray"] == result["expected"]
                and frames[1]["ray"]["wall_hit"] == (variant in ("dynamic", "wall"))
            )
            rows.append(
                {
                    "rotation": rotation,
                    "variant": variant,
                    "revision": result["revision"],
                    "report": f"{rotation}/{case}/report.json",
                    "initial_matches": result["initial_matches"],
                    "outcome": result["outcome"],
                    "first": beam.get("at") if beam else None,
                    "endpoint_error": math.dist(result["expected"]["endpoint"], beam["end"])
                    if beam and "end" in beam
                    else None,
                    "first_failure": result["first_failure"],
                    "as_expected": ok,
                }
            )
    return {
        "scope": "initial_geometry",
        "source": "vanilla-offline",
        "live_status": "not_tested",
        "count": len(rows),
        "max_error": max(
            (r["endpoint_error"] for r in rows if r["endpoint_error"] is not None), default=None
        ),
        "as_expected": all(r["as_expected"] for r in rows),
        "rows": rows,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("terrain", type=Path, help="WorldStudio arena_lab output directory")
    report = check(parser.parse_args().terrain)
    print(dumps(report))
    raise SystemExit(0 if report["as_expected"] else 2)
