"""Deterministic route budgets, before/after regression checks and portable evidence."""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from itertools import pairwise
from pathlib import Path

from .common import StudioError, integer, items, keys, load, mapping, number, require
from .markers import digest
from .navigation import Walker, anchor, rect, shortest, tile_rules
from .physics import Physics, entity

REQUEST = "blockstudio.routes/1"
REPORT = "blockstudio.route-report/1"
OPTIONS = "from engine movement entity tiles bounds limit snap reach approach policy"
FIELDS = "id title to " + OPTIONS
POLICY = "max_steps min_steps max_ratio max_increase max_growth_pct warn_ratio warn_extra"
DEFAULTS = {"warn_ratio": 2.0, "warn_extra": 16}


def guide_routes():
    return {
        "format": REQUEST,
        "report": REPORT,
        "options": OPTIONS.split(),
        "policy": POLICY.split(),
        "warnings": DEFAULTS,
        "movement": ["walk", "jump"],
        "engine": ["collision", "tiles"],
        "space": ["local", "world"],
        "units": "cardinal steps between foot cells; world coordinates in the report",
        "example": {
            "from": "@entry",
            "routes": [{"id": "access", "to": "@exit", "policy": {"max_steps": 50, "max_increase": 4}}],
        },
        "manual": "manual.level",
    }


def _policy(raw):
    keys(mapping(raw), POLICY)
    values = {**DEFAULTS, **raw}
    for k, v in values.items():
        if k in ("max_ratio", "max_growth_pct", "warn_ratio"):
            require(0 <= number(v), "Expected a nonnegative threshold", "route_policy", field=k)
        else:
            integer(v, 0, 10000000)
    require(
        values.get("min_steps", 0) <= values.get("max_steps", math.inf),
        "The step budget is inverted",
        "route_policy",
    )
    return values


def _gap(a, b):
    return abs(a[0] - b[0]) + abs(a[2] - b[2])


def _shortcut(path, minimum=16, radius=16):
    """Find a short XZ connection that skips a long section. This is a lead, not a build instruction."""
    buckets = defaultdict(list)
    best = None
    # Bound work on very long routes while retaining endpoints.
    stride = max(1, math.ceil(len(path) / 3000))
    for j in sorted({*range(0, len(path), stride), len(path) - 1}):
        q = path[j]
        a, b = q[0] // radius, q[2] // radius
        for x in (a - 1, a, a + 1):
            for z in (b - 1, b, b + 1):
                for i in buckets.get((x, z), ()):
                    p = path[i]
                    d = _gap(p, q)
                    dy = abs(q[1] - p[1])
                    if not 1 <= d <= radius or dy > min(4, d) or j - i - d < minimum:
                        continue
                    key = (j - i - d, -dy, -d, -i, -j)
                    if best is None or key > best[0]:
                        best = (
                            key,
                            {
                                "from": p,
                                "to": q,
                                "from_step": i,
                                "to_step": j,
                                "current_steps": j - i,
                                "horizontal": d,
                                "rise": q[1] - p[1],
                                "potential_saving": j - i - d,
                                "verified": False,
                            },
                        )
        buckets[a, b].append(j)
    return best[1] if best else None


def route_metrics(path):
    steps = len(path) - 1
    direct = _gap(path[0], path[-1])
    diffs = [q[1] - p[1] for p, q in pairwise(path)]
    directions = [(q[0] - p[0], q[2] - p[2]) for p, q in pairwise(path)]
    return {
        "steps": steps,
        "horizontal": direct,
        "extra": steps - direct,
        "elevation": path[-1][1] - path[0][1],
        "ratio": round(steps / direct, 6) if direct else None,
        "rise": sum(max(d, 0) for d in diffs),
        "drop": sum(max(-d, 0) for d in diffs),
        "turns": sum(a != b for a, b in pairwise(directions)),
        "min_y": min(p[1] for p in path),
        "max_y": max(p[1] for p in path),
        "length_3d": round(math.fsum(math.hypot(1, d) for d in diffs), 4),
    }


def route_alerts(row, policy, change=None):
    """Separate the ability to reach a goal from budget checks and heuristic advice."""
    events = []

    def event(code, severity="error", **data):
        events.append({"code": code, "severity": severity, **data})

    if not row["reachable"]:
        event(row["reason"])
        return events
    n = row["steps"]
    for key, actual in (("max_steps", n), ("min_steps", n), ("max_ratio", row["ratio"])):
        if (
            key in policy
            and actual is not None
            and (actual < policy[key] if key == "min_steps" else actual > policy[key])
        ):
            event(key, actual=actual, threshold=policy[key])
    if (
        row["ratio"] is not None
        and row["ratio"] >= policy.get("warn_ratio", 2)
        and row["extra"] >= policy.get("warn_extra", 16)
        and row["extra"] > 0
    ):
        event("detour", "warning", ratio=row["ratio"], extra=row["extra"], elevation=row["elevation"])
    elif row["ratio"] is None and n and n >= policy.get("warn_extra", 16):
        event("vertical_detour", "warning", steps=n, elevation=row["elevation"])
    if change and change.get("state") == "inconclusive":
        event("inconclusive")
    if change and change.get("delta") is not None:
        delta = change["delta"]
        if delta > 0:
            event("longer", "warning", delta=delta)
        for key, val in (("max_increase", delta), ("max_growth_pct", change["percent"])):
            if key in policy and (val is not None and val > policy[key] or val is None and delta > 0):
                event(key, actual=val, threshold=policy[key])
    return events


def _common(old, new):
    prefix = 0
    while prefix < min(len(old), len(new)) and old[prefix] == new[prefix]:
        prefix += 1
    tail = 0
    while tail < min(len(old), len(new)) - prefix and old[-1 - tail] == new[-1 - tail]:
        tail += 1
    oldset = {tuple(v) for v in old}
    newset = {tuple(v) for v in new}
    return {
        "shared_steps_start": max(0, prefix - 1),
        "shared_steps_end": max(0, tail - 1),
        "diverge": old[prefix - 1] if prefix and old != new else None,
        "rejoin": old[-tail] if tail else None,
        "before_only": len(oldset - newset),
        "after_only": len(newset - oldset),
        "shared_cells": len(newset & oldset),
    }


def _first_break(walker, path):
    """Walk the saved path on the current revision to locate the earliest real obstruction."""
    prev = None
    for i, world in enumerate(path):
        p = walker.scene.local(world)
        if not walker.stands(p):
            return {"step": i, **walker.describe(p)}
        if prev is not None and p not in walker.neighbors(prev):
            high = p if p[1] >= prev[1] else prev
            at = (high[0], math.ceil(high[1]) - 1, high[2])
            c = walker.get(at)
            return {
                "reason": "transition",
                "step": i,
                "from": path[i - 1],
                "feet": world,
                "world": list(walker.scene.world(at)),
                "state": str(c.state) if c else None,
                "group": c.group if c else None,
                "node": c.node if c else None,
            }
        prev = p
    return None


def _compare(row, previous, walker):
    old, new = previous.get("path", []), row.get("path", [])
    moved = any(previous[k] != row[k] for k in ("start", "goal"))
    result = {
        "before_steps": previous.get("steps"),
        "after_steps": row.get("steps"),
        "anchors_moved": moved,
        "delta": None,
        "percent": None,
        "before_reason": previous.get("reason"),
        "before_path": old,
    }
    if old:
        result["first_break"] = _first_break(walker, old)
    if row.get("reason") == "budget" or previous.get("reason") == "budget":
        state = "inconclusive"
    elif old and new:
        n = len(old) - 1
        delta = len(new) - len(old)
        state = "longer" if delta > 0 else "shorter" if delta < 0 else "same" if old == new else "rerouted"
        result.update(_common(old, new), delta=delta, percent=round(delta * 100 / n, 2) if n else None)
    elif old:
        state = "lost"
    elif new:
        state = "restored"
    else:
        state = "unreachable"
    result["state"] = state
    return result


def _rule_set(spec):
    spec = mapping(spec)
    keys(spec, "format space routes " + OPTIONS, "routes")
    require(spec.get("format", REQUEST) == REQUEST, "Expected " + REQUEST, "version")
    require(spec.get("space", "local") in ("local", "world"), "Unknown route coordinate space", "coordinate")
    tests = items(spec["routes"])
    require(1 <= len(tests) <= 256, "Supply 1 to 256 routes per suite", "route_count")
    seen = set()
    for index, raw in enumerate(tests):
        try:
            keys(mapping(raw), FIELDS, "id to")
            uid = raw["id"]
            require(
                isinstance(uid, str) and 1 <= len(uid) <= 128 and uid.strip() and uid not in seen,
                "Use a unique, stable route ID",
                "route_id",
                id=uid,
            )
            seen.add(uid)
            cfg = {**spec, **raw}
            require("from" in cfg, "Missing route start", "missing_field")
            title = cfg.get("title", uid)
            require(isinstance(title, str) and 1 <= len(title) <= 200, "Invalid route title", "route_id")
            body = entity({**mapping(spec.get("entity", {})), **mapping(raw.get("entity", {}))})
            policy = _policy({**mapping(spec.get("policy", {})), **mapping(raw.get("policy", {}))})
            opts = {
                "engine": cfg.get("engine", "collision"),
                "movement": cfg.get("movement", "walk"),
                "body": body,
                "tiles": tile_rules(cfg.get("tiles", {})),
            }
            params = {
                "limit": integer(cfg.get("limit", 100000), 1, 1000000),
                "reach": integer(cfg.get("reach", 0), 0, 16),
                "approach": cfg.get("approach", "shortest"),
                "snap": number(cfg.get("snap", 0.001)),
            }
            yield index, uid, title, cfg, opts, params, policy
        except StudioError as exc:
            exc.at = exc.at or f"routes[{index}]"
            raise


def _baseline(report):
    if isinstance(report, (str, Path)):
        p = Path(report)
        report = load(p / "routes.json" if p.is_dir() else p)
    mapping(report)
    require(report.get("format") == REPORT, "Expected a BlockStudio route report", "version")
    data = {k: v for k, v in report.items() if k not in ("revision", "files")}
    require(
        report.get("revision") == digest(data), "Saved route report was edited or truncated", "route_baseline"
    )
    return report


def _run(scene, spec, blocked, previous=None):
    world = spec.get("space", "local") == "world"
    barriers = tuple(rect(scene, r, world) for r in items(blocked))
    require(len(barriers) <= 128, "At most 128 temporary closures per run", "limit")
    source = {
        "id": scene.id,
        "revision": scene.project_revision,
        "size": list(scene.size),
        "origin": list(scene.origin),
        "blocked": [[*scene.world(a), *scene.world(b)] for a, b in barriers],
    }
    if previous is not None:
        require(
            previous["source"]["id"] == scene.id,
            "Baseline belongs to a different map",
            "route_baseline",
            expected=scene.id,
            actual=previous["source"]["id"],
        )
    old = {r["id"]: r for r in previous["routes"]} if previous else {}
    rows = []
    physics = None
    walkers = {}
    trees = {}
    for i, uid, title, cfg, opts, params, policy in _rule_set(spec):
        try:
            start, a = anchor(scene, cfg["from"], world)
            goal, b = anchor(scene, cfg["to"], world)
            area = rect(scene, cfg["bounds"], world) if "bounds" in cfg else None
            key = digest([opts, area])
            if key not in walkers:
                if opts["engine"] == "collision" and physics is None:
                    physics = Physics(scene, movement_only=True)
                if len(walkers) >= 8:
                    walkers.clear()
                    trees.clear()
                walkers[key] = Walker(scene, **opts, area=area, blocked=barriers, physics=physics)
            walker = walkers[key]
            binding = {
                "from": a or list(cfg["from"]),
                "to": b or list(cfg["to"]),
                "space": cfg.get("space", "local"),
                "bounds": cfg.get("bounds"),
                **opts,
                **{k: v for k, v in params.items() if k != "limit"},
            }
            row = {
                "id": uid,
                "title": title,
                "binding": binding,
                "policy": policy,
                "start": list(scene.world(start)),
                "goal": list(scene.world(goal)),
            }
            if previous:
                require(uid in old, "Route absent from baseline", "route_baseline", route=uid)
                require(
                    digest(old[uid]["binding"]) == digest(binding),
                    "Route endpoints, corridor or movement rules differ from the saved run",
                    "route_baseline",
                    route=uid,
                    hint="Use the original UID and movement profile, or save a new baseline.",
                )
            if len(trees) > 8:
                trees.clear()
            row.update(shortest(walker, start, goal, trees=trees, **params))
            if row["reachable"]:
                row.update(route_metrics(row["path"]))
            if previous:
                row["change"] = _compare(row, old[uid], walker)
            alerts = row["alerts"] = route_alerts(row, policy, row.get("change"))
            if any(t["code"] == "detour" for t in alerts):
                lead = _shortcut(row["path"])
                if lead:
                    row["shortcut"] = lead
            row["passed"] = not any(t["severity"] == "error" for t in alerts)
            rows.append(row)
        except StudioError as exc:
            exc.at = exc.at or f"routes[{i}]"
            exc.details.setdefault("route", uid)
            raise
    result = {
        "format": REPORT,
        "source": source,
        "space": "world",
        "units": "cardinal_steps",
        "routes": rows,
        "passed": all(r["passed"] for r in rows),
        "count": len(rows),
        "pending_comparisons": [
            r["id"]
            for r in rows
            if previous is None and ("max_increase" in r["policy"] or "max_growth_pct" in r["policy"])
        ],
        "failures": sum(not r["passed"] for r in rows),
        "warnings": sum(a["severity"] == "warning" for r in rows for a in r["alerts"]),
        "approximate_collisions": sorted(physics.approximate) if physics else [],
    }
    if previous:
        result.update(
            baseline={"source": previous["source"], "revision": previous["revision"]},
            changes=dict(sorted(Counter(r["change"]["state"] for r in rows).items())),
            omitted=sorted(set(old) - {r["id"] for r in rows}),
        )
    result["revision"] = digest(result)
    return result


def audit_routes(scene, spec, *, baseline=None, before=None, closed=(), before_closed=None, output=None):
    """Test a compiled scene, packed fixed map or layered level. Closures apply to feet only, never write blocks."""
    require(
        baseline is None or (before is None and before_closed is None),
        "Select a saved baseline or a before map, not both",
        "route_baseline",
    )
    previous = None
    if baseline is not None:
        previous = _baseline(baseline)
    elif before is not None or before_closed is not None:
        previous = _run(before if before is not None else scene, spec, before_closed or ())
    result = _run(scene, spec, closed, previous)
    if output:
        from .route_view import publish_routes

        result["files"] = publish_routes(scene, result, output, previous)
    return result


def route_summary(report, *, limit=12, offset=0, full=False):
    """Omit paths unless explicitly requested. The saved JSON always contains the complete paths."""
    limit = integer(limit, 1, 256)
    offset = integer(offset, 0)
    result = {k: v for k, v in report.items() if k not in ("routes", "approximate_collisions")}
    result["approximate_count"] = len(report["approximate_collisions"])
    result["approximate_collisions"] = report["approximate_collisions"][:limit]
    result["routes"] = []
    result["offset"] = offset
    result["more"] = offset + limit < report["count"]
    for row in report["routes"][offset : offset + limit]:
        if full:
            result["routes"].append(row)
        else:
            brief = {k: v for k, v in row.items() if k not in ("path", "binding", "policy", "change")}
            brief.update({k: row["binding"][k] for k in ("engine", "movement")})
            if "change" in row:
                brief["change"] = {k: v for k, v in row["change"].items() if k != "before_path"}
            result["routes"].append(brief)
    return result
