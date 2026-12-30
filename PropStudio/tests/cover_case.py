"""Offline handoff fixture. Timings are local projections, never evidence of a particular attack."""

import argparse
import math
import sys
from pathlib import Path

from propstudio import VERSION, Project
from propstudio.project import save_bytes
from propstudio.validation import dump, require

BLOCK = "brass_shutter"
RAY = [[8, 8, -8], [8, 8, 24]]


def sample(project, direction, start):
    probe = project.probe(BLOCK, direction=direction, ticks=list(range(11)), ray=RAY)
    frames = []
    events = [{**e, "skillTick": start + e["tick"]} for e in probe["predictedEvents"]]
    for f in probe["frames"]:
        hit, mesh = f["collisionRay"], f["modelRay"]
        tick = start + f["tick"]
        if frames and hit["hit"] != frames[-1]["blocked"]:
            events.append({"event": "predicted_ray_change", "skillTick": tick, "blocked": hit["hit"]})
        frames.append(
            {
                "skillTick": tick,
                "actionTick": f["tick"],
                "phase": f["phase"],
                "state": f["state"],
                "beacon": f["sockets"]["beacon"]["local"],
                "modelContact": mesh.get("point"),
                "collisionContact": hit.get("point"),
                "blocked": hit["hit"],
                "mismatch": f["blockingMismatch"],
                "contactGap": math.dist(mesh["point"], hit["point"]) if mesh["hit"] and hit["hit"] else None,
            }
        )
    return {
        "direction": direction,
        "sourceRevision": probe["revision"],
        "packRevision": probe["packRevision"],
        "events": sorted(events, key=lambda e: e["skillTick"]),
        "firstMismatch": next((f["skillTick"] for f in frames if f["mismatch"]), None),
        "frames": frames,
    }


def scenarios(project, fire):
    require(fire >= 11, "Choose fire >= 11 so the pre-fire motion fits")
    # The nominal shutter closes in ten ticks. Leave one entire tick before the shot.
    closed = sample(project, "close", fire - 11)
    opened = sample(project, "open", fire + 2)
    late = Project.from_dict(project.document, base=project.base)
    binding = late.document["blocks"][BLOCK]["components"]["motion"]["collision"]
    require(binding["open_from"] == 7, "Use the unmodified cover preset with open_from=7")
    binding["open_from"] -= 1
    fault = sample(late, "close", fire - 4)
    bad = [f["skillTick"] for f in fault["frames"] if f["mismatch"]]
    passed = (
        closed["firstMismatch"] is None
        and closed["frames"][-1]["blocked"]
        and opened["firstMismatch"] is None
        and not opened["frames"][-1]["blocked"]
        and bad == [fire]
        and not fault["frames"][4]["blocked"]
    )
    return {
        "ok": passed,
        "propstudio": VERSION,
        "evidence": "offline_prediction",
        "hostOcclusion": "not_measured",
        "actualDamage": "not_measured",
        "block": project.document["namespace"] + ":" + BLOCK,
        "socket": "beacon",
        "space": "local sixteenths after facing south",
        "ray": RAY,
        "sampling": "after timers, integer ticks",
        "damageWindowExclusiveEnd": [fire, fire + 23],
        "closeBeforeFire": closed,
        "openDuringBeam": opened,
        "negativeControl": {
            "field": "blocks.brass_shutter.components.motion.collision.open_from",
            "original": 7,
            "actual": 6,
            "expectedMismatch": [fire],
            "mismatches": bad,
            "case": fault,
        },
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source", type=Path)
    cli.add_argument("--fire", default=96, type=int)
    cli.add_argument("-o", "--output", type=Path)
    args = cli.parse_args()
    result = scenarios(Project.read(args.source), args.fire)
    if args.output:
        save_bytes(args.output, dump(result))
    else:
        sys.stdout.buffer.write(dump(result))
    sys.exit(0 if result["ok"] else 1)
