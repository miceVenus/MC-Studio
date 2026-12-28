"""Offline playtest consistency checks, regression comparisons and local evidence."""

from __future__ import annotations

import math
from pathlib import Path

from .common import dumps, integer, require, save
from .journey_bridge import _point, _read
from .markers import digest
from .playtest_rules import PURE, RUN, Judge, route, rules


def read_run(receipt):
    if isinstance(receipt, (str, Path)) and Path(receipt).is_dir():
        receipt = Path(receipt) / "run.json"
    r = _read(receipt, RUN)
    require(
        r["executed"] is True and r["outcome"] in ("passed", "failed", "unverified"), "Invalid run", "receipt"
    )
    require(
        r["passed"] is (r["outcome"] == "passed") and bool(r["failure"]) != r["passed"],
        "Result contradicts failure evidence",
        "receipt",
    )
    require(
        r["outcome"] == "failed" or (r["reached"] and bool(r["unverified"]) != r["passed"]),
        "Arrival or telemetry contradicts the verdict",
        "receipt",
    )
    return r


def compatible(before, after):
    for key in ("route", "endpoints", "policy"):
        require(before[key] == after[key], f"Different playtest {key}", "baseline", field=key)
    for section, key in (("source", "id"), ("binding", "dimension")):
        require(before[section][key] == after[section][key], f"Different {key}", "baseline", field=key)


def regression(old, new, max_extra_ticks):
    delta = {}
    for key in sorted(set(old["metrics"]) | set(new["metrics"])):
        a, b = old["metrics"].get(key), new["metrics"].get(key)
        delta[key] = round(b - a, 5) if all(type(x) in (int, float) for x in (a, b)) else None
    reasons = []
    if old["passed"] and not new["passed"]:
        reasons.append("lost_acceptance")
    if old["reached"] and not new["reached"]:
        reasons.append("lost_arrival")
    if max_extra_ticks is not None:
        integer(max_extra_ticks, 0)
        if old["reached"] and new["reached"] and delta["ticks"] > max_extra_ticks:
            reasons.append("slower")
    for key in ("jumps", "wall_hits", "head_hits"):
        if delta[key] is not None and delta[key] > 0 and old["reached"] and new["reached"]:
            reasons.append("more_" + key)
    return delta, reasons


def compare_playtests(before, after, *, max_extra_ticks=None):
    """Compare two versions under the same route identity, endpoints, dimension and rules."""
    old, new = read_run(before), read_run(after)
    compatible(old, new)
    delta, reasons = regression(old, new, max_extra_ticks)

    def describe(r):
        issue = r["failure"] or {}
        return {
            "outcome": r["outcome"],
            "revision": r["source"]["revision"],
            "run": r["revision"],
            "failure": issue.get("code"),
            "at": issue.get("world"),
            "metrics": r["metrics"],
        }

    return {
        "format": "blockstudio.playtest-diff/1",
        "id": new["policy"]["id"],
        "same_map": old["source"]["revision"] == new["source"]["revision"],
        "before": describe(old),
        "after": describe(new),
        "delta": delta,
        "regressed": bool(reasons),
        "reasons": reasons,
    }


def _inputs(r):
    inputs = r["inputs"]
    cfg = r["policy"]
    held = set()
    previous = jumps = aims = 0
    for op in inputs:
        previous = integer(op["tick"], previous)
        action = op["action"]
        require(action in ("aim", "press", "release", "clear"), "Unexpected control", "receipt")
        if not op.get("sent"):
            require(not r["passed"], "Unacknowledged control", "receipt")
            continue
        if action == "clear":
            held.clear()
        elif action == "aim":
            aims += 1
        else:
            key = op["key"]
            if cfg["mode"] in PURE:
                require(key == "forward", "Injected key during pure walking", "receipt")
            if action == "press":
                held.add(key)
                jumps += key == "jump"
            else:
                held.discard(key)
    if r["reached"]:
        require(jumps == r["metrics"]["jump_inputs"], "Jump input count mismatch", "receipt")
    if r["outcome"] != "failed":
        require(
            inputs and inputs[-1]["action"] == "clear" and not held and not r["cleanup"],
            "Inputs not cleared",
            "receipt",
        )
        if cfg["mode"] == "forward_only":
            require(
                aims == 1 and [s["action"] for s in inputs] == ["aim", "press", "clear"],
                "Expected one heading and continuous forward only",
                "receipt",
            )


def check_playtest(plan, receipt, *, scene=None):
    """Replay acceptance from recorded samples. A consistent failed run remains a failure."""
    r = read_run(receipt)
    plan, targets = route(plan, r["offset"])
    require(
        plan["revision"] == r["plan"]
        and plan["source"] == r["source"]
        and plan["id"] == r["route"]
        and r["endpoints"] == [plan["nodes"][i]["feet"] for i in (0, -1)],
        "Wrong plan",
        "revision",
    )
    require(plan["dimension"] in (None, r["binding"]["dimension"]), "Wrong dimension", "dimension")
    cfg = rules(r["policy"])
    judge = Judge(cfg, targets, r["offset"], r["binding"]["observer"])
    sight = None
    if scene is not None:
        from .playtest_bridge import Sight

        require(
            scene.project_revision == plan["source"]["revision"] and scene.id == r["source"]["id"],
            "Scene differs from plan",
            "revision",
        )
        if cfg["landmarks"]:
            sight = Sight(scene, plan, cfg)
    _inputs(r)
    failure = None
    last = None
    for row in r["trace"]:
        require(
            not judge.reached and failure is None and row["index"] == judge.index,
            "Unexpected checkpoint order",
            "receipt",
        )
        _point(row["feet"])
        _point(row["server_feet"])
        if last is None:
            require(row["tick"] == 0, "Missing start", "receipt")
        else:
            dt = row["tick"] - last["tick"]
            ds = row["server_tick"] - last["server_tick"]
            require(
                dt > 0 and (dt == ds if cfg["clock"] == "realtime" else dt <= cfg["interval"] and ds >= 0),
                "Invalid sample order",
                "receipt",
            )
        if sight:
            require(
                digest(sight.observe(row, r["offset"])) == digest(row["sight"]),
                "Sight evidence changed",
                "receipt",
            )
        failure = judge.sample(row)
        last = row
    if failure:
        require(
            r["failure"] and all(r["failure"].get(k) == v for k, v in failure.items()),
            "Failure does not match trace",
            "receipt",
        )
    if issue := r["failure"]:
        world = [a - b for a, b in zip(_point(issue["feet"]), r["offset"])]
        require(
            issue["index"] == judge.index
            and issue["target"] == targets[judge.index]
            and issue["world"] == world,
            "Failure position does not match route",
            "receipt",
        )
        if failure or r["outcome"] == "unverified":
            require(
                last and issue["feet"] == last["feet"] and issue["tick"] == last["tick"],
                "Failure position differs from last sample",
                "receipt",
            )
        if r["outcome"] == "unverified":
            require(issue["code"] == "missing_telemetry", "Expected missing telemetry", "receipt")
    if r["outcome"] != "failed":
        require(
            judge.reached and r["outcome"] == judge.outcome(failure),
            "Incomplete or unverified arrival",
            "receipt",
        )
    require(
        judge.reached == r["reached"]
        and judge.metrics == r["metrics"]
        and sorted(judge.missing) == r["unverified"]
        and digest(judge.visibility) == digest(r["landmarks"]),
        "Telemetry does not match result",
        "receipt",
    )
    return {
        "consistent": True,
        "outcome": r["outcome"],
        "regression": r.get("regression"),
        "passed": r["passed"],
        "reached": r["reached"],
        "samples": len(r["trace"]),
        "metrics": r["metrics"],
        "plan": r["plan"],
        "unverified": r["unverified"],
        "sight_recomputed": sight is not None,
        "failure": r["failure"],
    }


def _overlay(stage, scene, run, paths):
    from .preview import html
    from .wayfinding import _viewport

    focus = paths["walked"][-1] if paths["walked"] else paths["planned"][0]
    path = [p for track in paths.values() for p in track]
    bounds = list(zip(*path))
    lo = [max(0, math.floor(min(v)) - o - 6) for v, o in zip(bounds, scene.origin)]
    hi = [min(n - 1, math.ceil(max(v)) - o + 6) for v, o, n in zip(bounds, scene.origin, scene.size)]
    if math.prod(b - a + 1 for a, b in zip(lo, hi)) > 300000:
        center = scene.local(tuple(math.floor(v) for v in focus))
        lo = [max(0, min(n - 1, x) - 30) for x, n in zip(center, scene.size)]
        hi = [min(n - 1, max(0, x) + 30) for x, n in zip(center, scene.size)]
    crop = _viewport(scene, lo, hi)

    trace = {key: [crop.local(v) for v in rows] for key, rows in paths.items()}
    trace["failed"] = not run["passed"]
    save(stage / "preview.html", html(crop, trace=trace))


def _track(receipt, actor=False):
    return [
        [x - o for x, o in zip(entity["feet"], receipt["offset"])]
        for row in receipt["trace"]
        if (entity := row.get("actor") if actor else row)
    ]


def write_review(stage, run, plan, scene, baseline, max_extra_ticks=None):
    save(stage / "run.json", run)
    save(stage / "plan.json", plan)
    if run["failure"]:
        start = run["history_from_tick"]
        history = {key: [s for s in run[key] if s["tick"] >= start] for key in ("trace", "inputs")}
        save(
            stage / "failure.json",
            {
                **run["failure"],
                "from_tick": start,
                "simulation_rate": run["simulation_rate"],
                "history": history,
                "recent_inputs": [
                    s for s in run["inputs"] if s.get("elapsed_ms", 0) >= run.get("history_from_ms", 0)
                ],
                "unverified": run["unverified"],
            },
        )
    diff = None
    if baseline:
        diff = compare_playtests(baseline, run, max_extra_ticks=max_extra_ticks)
        save(stage / "comparison.json", diff)
    paths = {
        "planned": [row["feet"] for row in plan["nodes"]],
        "walked": _track(run),
        "previous": _track(baseline) if baseline else [],
        "actor": _track(run, actor=True),
    }
    # Preserve the receipt, screenshot and action log even if optional views fail to render.
    warnings = {}
    if scene is not None:
        try:
            _overlay(stage, scene, run, paths)
        except Exception as exc:
            warnings["preview.html"] = str(exc)
    info = {key: run[key] for key in ("outcome", "metrics", "landmarks", "policy", "failure", "unverified")}
    info.update(
        **paths,
        ticks=[r["tick"] for r in run["trace"]],
        keys=[r["held"] for r in run["trace"]],
        baseline=diff,
        preview=(stage / "preview.html").is_file(),
    )
    try:
        text = (Path(__file__).parent / "view" / "playtest.html").read_text("utf8")
        save(stage / "index.html", text.replace("@@RUN@@", dumps(info).replace("<", "\\u003c")))
    except Exception as exc:
        warnings["index.html"] = str(exc)
    if warnings:
        save(stage / "review-errors.json", warnings)
