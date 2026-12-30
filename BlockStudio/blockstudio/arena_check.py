"""Compare declared cover predictions with independently supplied world-space observations."""

from __future__ import annotations

import math
from pathlib import Path

from .arena import AIR, STONE, Arena
from .common import integer, items, keys, mapping, number, require
from .state import pos
from .web_io import check, context, read_doc

READBACK = "blockstudio.arena-readback/1"
SITE_REVIEW = "world-arena-review/1"


def required_ticks(arena, variant):
    cfg = arena.spec
    ticks = {0, cfg["lock_tick"], *cfg["ticks"], *cfg.get("ray_ticks", ())}
    if variant == "dynamic":
        for key in ("wall_tick", "remove_tick"):
            if key in cfg:
                ticks.update((cfg[key] - 1, cfg[key]))
    return sorted(ticks)


def _slot(row, positions):
    observed = {}
    for cell in items(row.get("slot", [])):
        keys(cell, "cell state", "cell state")
        p = pos(cell["cell"])
        require(
            p in positions and p not in observed,
            "Slot cell is outside the insert or repeated",
            "arena_cell",
            actual=list(p),
            tick=row["tick"],
        )
        require(isinstance(cell["state"], str), "Expected block state", "arena_cell", actual=cell["state"])
        observed[p] = cell["state"]
    return observed


def _site_review(a, report, tolerance):
    """Check the observed beam of a single placement. Never treat a snapshot as a timed cast."""
    file = "report.json"
    with context(file, hint="Pair the WorldStudio report with its placed cover.json."):
        variant = "empty" if report["case"] == "flat" else report["case"]
        base = a.state(variant, 0)
        check(file, "cover.base", base, report["cover"]["base"])
        check(
            file,
            "cover.revision",
            a.revision,
            report["cover"]["revision"],
            "Use cover.json from the same placement.",
            "arena_binding",
        )
        predicted = a.predictions[base]["ray"]
        target = predicted["first"]
        expected = target["cell"] if target else None
        stamp = report.get("observed")
        errors = []
        matches = None
        beam = None
        if stamp is not None:
            check(file, "observed.placementRevision", report["placementRevision"], stamp["placementRevision"])
            check(file, "observed.scope", report["scope"], stamp["scope"])
            beam = stamp.get("rays", {}).get("beam")
        if beam and beam["status"] in ("blocked", "clear") and "end" in beam:
            hit = list(pos(beam["at"])) if beam["status"] == "blocked" else None
            if hit != expected:
                errors.append(
                    {
                        "field": "first",
                        "expected": expected,
                        "actual": hit,
                        "node": target["node"] if target else None,
                    }
                )
            endpoint = [number(v) for v in items(beam["end"])]
            require(len(endpoint) == 3, "Expected a world endpoint")
            error = math.dist(predicted["endpoint"], endpoint)
            if error > tolerance:
                errors.append(
                    {
                        "field": "endpoint",
                        "expected": predicted["endpoint"],
                        "actual": endpoint,
                        "error": error,
                    }
                )
            matches = not errors
        if report["status"] == "failed":
            errors.append({"field": "site", "actual": report.get("firstFailure"), "expected": "pass"})
        initial_verified = matches is True and report["status"] == "pass"
        complete = initial_verified and variant != "dynamic"
        outcome = "failed" if errors else "passed" if complete else "unverified"
        return {
            "format": "blockstudio.arena-comparison/1",
            "scope": "initial_geometry",
            "source": report["scope"],
            "placementRevision": report["placementRevision"],
            "id": a.spec["id"],
            "revision": a.revision,
            "variant": variant,
            "outcome": outcome,
            "passed": outcome == "passed",
            "live_status": "not_tested",
            "confirmed_insert_tick": None,
            "requires_cast": variant == "dynamic",
            "initial_matches": matches,
            "initial_verified": initial_verified,
            "expected": predicted,
            "observed": beam,
            "issues": errors,
            "first_failure": errors[0] if errors else None,
        }


def compare_arena(source, readback, *, tolerance=0.0001):
    """Compare slot states, first cells and endpoints. Missing frames cannot confirm an insertion tick."""
    a = Arena(source)
    r = read_doc(readback) if isinstance(readback, (str, Path)) else mapping(readback)
    require(0 <= number(tolerance) <= 0.25, "Use 0 to 0.25 blocks of endpoint tolerance", "arena_tolerance")
    if r.get("format") == SITE_REVIEW:
        return _site_review(a, r, tolerance)
    return _compare_cast(a, r, tolerance)


def _compare_cast(a, r, tolerance, *, window=None, unloaded=None, require_server=False):
    """One set of evidence rules for a full cast or the insertion window."""
    file = "readback.json"
    with context(file, hint="Use blockstudio.arena-readback/1 with absolute world coordinates."):
        fields = "format source id revision dimension instance actor cast startGameTime variant frames"
        keys(r, fields, fields)
        for key, v in (
            ("format", READBACK),
            ("id", a.spec["id"]),
            ("revision", a.revision),
            ("dimension", a.spec["dimension"]),
        ):
            check(
                file,
                key,
                v,
                r[key],
                "Use the same normalized case, dimension, rotation and origin.",
                "arena_binding",
            )
        require(
            r["source"] in ("server", "synthetic"), "Declare server or synthetic evidence", "arena_source"
        )
        for key in ("instance", "actor", "cast"):
            require(
                isinstance(r[key], str) and 0 < len(r[key].strip()) <= 160,
                "Expected a stable identifier",
                at=key,
            )
        start = integer(r["startGameTime"], 0, 2**63 - 1)
        variant = r["variant"]
        a.state(variant, 0)
        if window is not None:
            check(file, "variant", "dynamic", variant, "Use a dynamic cast starting with an empty slot.")
        frames = {}
        require(len(items(r["frames"])) <= 36001, "Too many frames", "limit")
        for row in r["frames"]:
            keys(row, "tick gameTime slot first endpoint center_clear", "tick gameTime")
            t = integer(row["tick"], 0, 36000)
            require(t not in frames, "Duplicate cast tick", "arena_tick", tick=t)
            integer(row["gameTime"], 0, 2**63 - 1)
            frames[t] = row

    positions = {tuple(a.world(p)): p for p, _ in a.slot}
    required = required_ticks(a, variant) if window is None else window
    required_rays = a.spec.get("ray_ticks", [t for t in required if t >= a.spec["lock_tick"]])
    if window is not None:
        required_rays = window
    issues = []
    counts = {"failed": 0, "unverified": 0}
    first_failure = None
    states = {}
    measured = 0
    first_slot_hit = None
    observations = {}

    def issue(t, key, expected, actual, *, missing=False, **info):
        nonlocal first_failure
        kind = "unverified" if missing else "failed"
        counts[kind] += 1
        result = {"tick": t, "field": key, "status": kind, "expected": expected, "actual": actual, **info}
        if len(issues) < 32:
            issues.append(result)
        if not missing and first_failure is None:
            first_failure = result

    eligible = not require_server or r["source"] == "server"
    if not eligible:
        issue(None, "source", "server", r["source"], missing=True)
    for t in sorted(set(required) | frames.keys()):
        if t not in frames:
            issue(t, "frame", "recorded", None, missing=True)
            continue
        row = frames[t]
        if row["gameTime"] != start + t:
            issue(t, "gameTime", start + t, row["gameTime"])
            continue
        if unloaded and unloaded.get(t):
            issue(t, "chunks", "loaded", unloaded[t], missing=True)
        expected = a.frame(variant, t)
        scene = a.scenes[expected["structure"]]
        with context(
            file, f"frames[tick={t}]", "Check the frame's world cell coordinates and measured values."
        ):
            actual = _slot(row, positions)
            missing = positions.keys() - actual.keys()
            if missing:
                issue(t, "slot", len(positions), len(actual), missing=True, firstMissing=list(min(missing)))
            else:
                values = set(actual.values())
                states[t] = "wall" if values == {STONE} else "empty" if values == {AIR} else "other"
            if window is not None and t in window:
                observations[t] = {
                    "tick": t,
                    "gameTime": row["gameTime"],
                    "slot": states.get(t, "incomplete"),
                    "cells": len(actual),
                    "stone": sum(s == STONE for s in actual.values()),
                    **{k: row[k] for k in ("first", "endpoint") if k in row},
                }
            for p, state in sorted(actual.items()):
                cell = scene.grid[positions[p]]
                if str(cell.state) != state:
                    issue(t, "slot.state", str(cell.state), state, cell=list(p), node=cell.node)
            if not expected["locked"]:
                continue
            # Slot reads can outlive the attack. A missing ray outside the
            # requested window is allowed. Any supplied reading must still match.
            needs_ray = t in required_rays or (window is None and "ray_ticks" not in a.spec)
            ray = expected["ray"]
            first = ray["first"]
            target = first["cell"] if first else None
            if "first" not in row and needs_ray:
                issue(t, "first", target, None, missing=True)
            elif "first" in row:
                hit = list(pos(row["first"])) if row["first"] is not None else None
                if hit is not None and tuple(hit) in positions and first_slot_hit is None:
                    first_slot_hit = t
                if hit != target:
                    issue(t, "first", target, hit, node=first["node"] if first else None)
            if row.get("endpoint") is None and needs_ray:
                issue(t, "endpoint", ray["endpoint"], None, missing=True)
            elif row.get("endpoint") is not None:
                endpoint = [number(v) for v in items(row["endpoint"])]
                require(len(endpoint) == 3, "Endpoint must contain XYZ")
                error = math.dist(ray["endpoint"], endpoint)
                if error > tolerance:
                    issue(t, "endpoint", ray["endpoint"], endpoint, error=error)
                if "first" in row:
                    measured += 1
            if "center_clear" in row and row["center_clear"] is not expected["center_clear"]:
                issue(t, "center_clear", expected["center_clear"], row["center_clear"])

    first_wall = next((t for t, v in states.items() if v == "wall"), None)
    confirmed = (
        first_wall if eligible and first_wall is not None and states.get(first_wall - 1) == "empty" else None
    )
    outcome = "failed" if counts["failed"] else "unverified" if counts["unverified"] else "passed"
    return {
        "format": "blockstudio.arena-comparison/1",
        "scope": "cast" if window is None else "wall_timing",
        "revision": a.revision,
        "id": a.spec["id"],
        "binding": {k: r[k] for k in ("instance", "actor", "cast", "startGameTime", "dimension", "variant")},
        "source": r["source"],
        "outcome": outcome,
        "passed": outcome == "passed",
        "live_status": outcome if r["source"] == "server" else "not_tested",
        "required_ray_ticks": required_rays,
        "expected_insert_tick": a.spec["wall_tick"] if variant == "dynamic" else None,
        "first_observed_full_tick": first_wall,
        "confirmed_insert_tick": confirmed,
        "confirmed_insert_game_time": start + confirmed if confirmed is not None else None,
        "insert_delta_ticks": confirmed - a.spec["wall_tick"]
        if confirmed is not None and variant == "dynamic"
        else None,
        "first_observed_slot_hit_tick": first_slot_hit,
        **(
            {"window": [observations.get(t, {"tick": t, "slot": "unknown"}) for t in window]}
            if window is not None
            else {}
        ),
        "samples": len(frames),
        "ray_samples": measured,
        "required_ticks": required,
        "tolerance": tolerance,
        "issues": issues,
        "counts": counts,
        "first_failure": first_failure,
        "truncated": len(issues) < sum(counts.values()),
    }
