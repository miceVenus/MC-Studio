"""Agent entry points. Only run() obtains a live bridge. Other operations are offline."""

from __future__ import annotations

import argparse
import uuid
from pathlib import Path

from .client import Bridge, BridgeError, root
from .take_evidence import BAD_DATA, inspect_run, issue
from .take_pair import compare
from .take_plan import MODES, describe, require


def output():
    return root() / "out" / ("take-" + uuid.uuid4().hex)


def _brief(report, folder):
    result = {k: v for k, v in report.items() if k not in ("scenes", "environment")}
    result["output"] = str(folder)
    result["scenes"] = {}
    for name, row in report["scenes"].items():
        short = {
            k: row[k]
            for k in ("status", "requested", "frames", "hitTicks", "capture", "captureFile", "index")
            if k in row
        }
        short.update(
            missing=len(row.get("missing", [])),
            retries=len(row.get("retried", [])),
            errors=len(row["errors"]),
        )
        if "profile" in row:
            short.update(
                {k: row["profile"][k] for k in ("off", "on", "medianDeltaMs", "consistentDirection")}
            )
        result["scenes"][name] = short
    return result


def run(bridge, plan, *, mode, variant="A", out=None, arena=None):
    from .take_live import record

    folder = Path(out or output()).resolve()
    record(bridge, plan, folder, mode=mode, variant=variant, arena=arena)
    report, _ = inspect_run(folder, publish=True)
    return _brief(report, folder)


def replay(folder, *, scene=None, tick=None, expect=None):
    folder = Path(folder).resolve()
    report, tables = inspect_run(folder, expect=expect)
    result = _brief(report, folder)
    require(scene is not None or tick is None, "scene", scene, "required with tick")
    if scene is not None:
        require(scene in report["scenes"], "scene", scene, list(report["scenes"]))
        row = report["scenes"][scene]
        result["detail"] = {k: v for k, v in row.items() if k != "visibility"}
        if "visibility" in row:
            result["phases"] = row["visibility"]["phases"]
        if tick is not None:
            values = tables.get(scene, [])
            if not values and row["errors"]:
                return result
            require(
                type(tick) is int and 0 <= tick < len(values),
                "tick",
                tick,
                f"recorded tick in [0,{len(values)})",
            )
            result["frame"] = values[tick]
            result["trace"] = scene + "/trace.jsonl"
    return result


def dispatch(action, fields, client=None):
    try:
        if action == "check":
            if fields.get("arena"):
                from .take_arena import bind

                plan = bind(fields["plan"], fields["arena"])
                scene = plan["camera"]["arena"]["placement"]
                return dict(
                    describe(plan),
                    modes=("material",),
                    placementRevision=scene["revision"],
                    cameras=scene["cameras"],
                )
            return describe(fields["plan"])
        if action == "run":
            describe(fields["plan"])
            return run(client(), **fields)
        if action == "replay":
            return replay(**fields)
        if action == "pair":
            return compare(**fields)
        raise ValueError("Unknown take action")
    except (*BAD_DATA, BridgeError) as exc:
        return dict(ok=False, firstFailure=issue(exc, "take/" + action))


def command(words, name, timeout):
    p = argparse.ArgumentParser(prog="gamebridge take")
    sub = p.add_subparsers(dest="action", required=True)
    check = sub.add_parser("check")
    check.add_argument("plan", type=Path)
    check.add_argument("--arena", type=Path)
    live = sub.add_parser("run")
    live.add_argument("plan", type=Path)
    live.add_argument("--mode", required=True, choices=MODES)
    live.add_argument("--variant", default="A", choices=("A", "B"))
    live.add_argument("--out", type=Path)
    live.add_argument("--arena", type=Path, help="WorldStudio flat control folder for --mode material")
    view = sub.add_parser("replay")
    view.add_argument("folder", type=Path)
    view.add_argument("--expect")
    view.add_argument("--scene")
    view.add_argument("--tick", type=int)
    pair = sub.add_parser("pair")
    pair.add_argument("a", type=Path)
    pair.add_argument("b", type=Path)
    pair.add_argument("--out", type=Path, required=True)
    args = vars(p.parse_args(words))
    return dispatch(args.pop("action"), args, lambda: Bridge(name, timeout=timeout))
