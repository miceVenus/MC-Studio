"""Compare cast-local predictions to explicitly attributed observations.

An empty or synthetic capture cannot populate any measured damage field.
"""

from __future__ import annotations

import math
from collections import defaultdict
from copy import deepcopy

try:
    from studio_common import evidence
except ModuleNotFoundError as exc:
    if exc.name != "studio_common":
        raise
    from ._standalone import evidence

from . import damage
from .ballistics import RecipeError, fields, number, require, sub, vector
from .barrage_view import boundary, dot, visual_test


def index_capture(plan, doc):
    fields(doc, "/capture", "format skill revision instance synthetic frames", "trace pathBase")
    r = plan.recipe
    for k, value in (("format", "mcstudio.capture/1"), ("skill", r["skill"]), ("instance", r["instance"])):
        if doc[k] != value:
            raise RecipeError("/capture/" + k, doc[k], value, "cast_mismatch")
    require(type(doc["synthetic"]) is bool, "/capture/synthetic", doc["synthetic"], "boolean")
    require(isinstance(doc["frames"], list), "/capture/frames", None, "frame array")
    key = None
    records = {}
    seen = set()
    for i, frame in enumerate(doc["frames"]):
        where = f"/capture/frames/{i}"
        fields(frame, where, "observations", "tick gameTime view")
        require(("tick" in frame) != ("gameTime" in frame), where, None, "tick or gameTime")
        time = (
            frame.get("tick")
            if "tick" in frame
            else number(frame["gameTime"], where + "/gameTime", 0, 2**53 - 1, True)
            - r["instance"]["startGameTime"]
        )
        t = number(time, where, 0, 12000, True)
        require(t not in seen, where, t, "one frame per tick")
        seen.add(t)
        require(isinstance(frame["observations"], list), where + "/observations", None, "array")
        for obs in frame["observations"]:
            if not isinstance(obs, dict) or obs.get("kind") != "battle":
                continue
            case = obs.get("case")
            variant = obs.get("variant", "base")
            require(
                isinstance(case, str) and isinstance(variant, str) and (case, variant) in plan.runs,
                where,
                [case, variant],
                "known case and variant",
            )
            require(
                key in (None, (case, variant)) and t not in records,
                where,
                t,
                "one battle observation per tick, one trial per capture",
            )
            key = case, variant
            require(t < plan.runs[key][0]["ticks"], where, t, "tick inside case")
            if "visual" in obs and isinstance(obs["visual"], dict):
                # Some GameBridge takes keep the physical render-frame id on the pixel proof.
                sample = next(
                    (
                        row.get("data", {})
                        for row in frame["observations"]
                        if isinstance(row, dict)
                        and row.get("event") in ("vfx.visible", "vfx.rendered")
                        and row.get("data", {}).get("changedPixels", 0) > 0
                    ),
                    {},
                )
                if "bridgeFrame" in sample:
                    obs = dict(obs, visual={"frame": sample["bridgeFrame"], **obs["visual"]})
            records[t] = obs
    require(key is not None, "/capture/frames", None, "battle observations identifying one case")
    return key, records


def damage_index(rows):
    """Use the existing damage stage join. Reject ambiguous ids across traces."""
    result = defaultdict(list)
    by_seq = defaultdict(list)
    for row in rows:
        by_seq[row.get("seq")].append(row)
    for hit in damage.analyze(rows):
        if hit["attackId"] is None:
            continue
        first = by_seq[hit["seq"]]
        if len(first) != 1:
            continue
        time = first[0].get("gameTime")
        result[(hit["attackId"], hit["targetUUID"], hit["dimension"], time)].append(hit)
    return result


def event_ranges(issues):
    groups = defaultdict(list)
    for tick, kind in issues:
        groups[kind].append(tick)
    out = []
    for kind, values in groups.items():
        current = None
        for t in sorted(set(values)):
            if current is None or current["end"] != t:
                current = dict(source=kind, start=t, end=t + 1)
                out.append(current)
            else:
                current["end"] += 1
    return sorted(out, key=lambda x: x["start"])


def empty(status="unobserved"):
    return dict(
        status=status,
        actualDamageCount=None,
        actualDamage=None,
        healthChanges=None,
        firstVisible=None,
        firstDifference=None,
        firstWallTick=None,
        measuredAttempts=None,
        gaps=[dict(source=status)],
    )


def compare(trial, doc, rows=None, *, revision=None):
    plan = trial.plan
    key, records = index_capture(plan, doc)
    require(key == (trial.key, trial.variant), "/capture/frames", key, [trial.key, trial.variant])
    if evidence.status(doc, revision or trial.capture_revision) == "stale":
        return dict(
            empty("stale"),
            capturedRevision=doc["revision"],
            expectedRevision=revision or trial.capture_revision,
        )
    synthetic = doc["synthetic"]
    index = damage_index(rows or [])
    frames = trial.finish()
    e = trial.t
    v = trial.r["visual"]
    section = boundary(trial)
    target = None
    changes = []
    attempts = []
    contacts = []
    reasons = []
    differences = []
    missing = []
    visible = []
    samples = []
    movement = {}
    blocked = []
    consumed = set()
    visual_checks = []
    network = []

    def diff(t, src, a, b):
        differences.append(
            dict(
                tick=t,
                sceneTick=frames[t]["sceneTick"],
                gameTime=frames[t]["gameTime"],
                source=src,
                expected=a,
                observed=b,
            )
        )

    for t in range(len(frames)):
        f = frames[t]
        obs = records.get(t, {})
        where = f"/capture/tick/{t}"
        laser = f["laser"]
        visual = obs.get("visual")
        if "frameMs" in obs:
            samples.append(number(obs["frameMs"], where + "/frameMs", 0, 1e6))
        if "networkBytes" in obs:
            network.append(number(obs["networkBytes"], where + "/networkBytes", 0, 2**53 - 1, True))
        if "feet" in obs:
            feet = vector(obs["feet"], where + "/feet")
            movement[t] = feet
            if e["lock"] <= t < e["end"] and math.dist(feet, f["player"]["feet"]) > 0.1:
                diff(t, "player.feet", f["player"]["feet"], feet)
        elif e["lock"] <= t < e["end"]:
            missing.append((t, "player.feet"))
        if visual is not None:
            require(isinstance(visual, dict), where + "/visual", None, "object")
            for k in ("warning", "beam", "fade"):
                if type(visual.get(k)) is not bool:
                    missing.append((t, "visual." + k))
                elif visual[k] != f["visual"][k] and (laser["clear"] or visual[k]):
                    diff(t, "visual." + k, f["visual"][k], visual[k])
            if visual.get("warning") is True and t < e["fire"]:
                visible.append(t)
            if visual.get("warning") or visual.get("beam"):
                if "endpoint" not in visual:
                    missing.append((t, "visual.endpoint"))
                elif (
                    math.dist(vector(visual["endpoint"], where + "/visual/endpoint"), laser["endpoint"])
                    > v["tolerance"] + 1e-8
                ):
                    diff(t, "visual.endpoint", laser["endpoint"], visual["endpoint"])
                if all(k in visual for k in ("outer", "core", "decor")):
                    widths = {
                        k: number(visual[k], where + "/visual/" + k, 0, 1024)
                        for k in ("outer", "core", "decor")
                    }
                    require(
                        widths["core"] <= widths["outer"] <= widths["decor"],
                        where + "/visual",
                        widths,
                        "ordered widths",
                    )
                    check = visual_test(section["bounds"], dict(widths, tolerance=v["tolerance"]))
                    visual_checks.append(dict(tick=t, **widths, **check))
                    for issue in check.get("issues", []):
                        diff(t, "visual." + issue, section["bounds"], widths["outer"])
                else:
                    missing.append((t, "visual.widths"))
        elif e["focus"] <= t < e["fadeEnd"] and laser["clear"]:
            missing.append((t, "visual"))
        server = obs.get("laser")
        if server is None:
            if t >= e["lock"]:
                missing.append((t, "server"))
            continue
        require(isinstance(server, dict), where + "/laser", None, "object")
        if "targetUUID" in obs:
            name = obs["targetUUID"]
            require(
                isinstance(name, str) and name and target in (None, name),
                where + "/targetUUID",
                name,
                "same nonempty target",
            )
            target = name
        else:
            missing.append((t, "server.targetUUID"))
        if "eligible" in server and server["eligible"] is not laser["eligible"]:
            diff(t, "server.eligible", laser["eligible"], server["eligible"])
        for k in ("active", "contact", "attempt", "clear"):
            if type(server.get(k)) is not bool:
                missing.append((t, "server." + k))
            elif (k != "contact" or laser["active"]) and server[k] != laser[k]:
                diff(t, "server." + k, laser[k], server[k])
        if "block" not in server and t < e["fadeEnd"]:
            missing.append((t, "server.block"))
        elif "block" in server:
            block = server["block"]
            if block is not None:
                vector(block, where + "/laser/block")
                blocked.append(dict(tick=t, block=block, endpoint=server.get("endpoint")))
            expected = laser["firstBlock"]["block"] if laser["firstBlock"] else None
            if block != expected:
                diff(t, "world.block", expected, block)
        if "endpoint" not in server:
            if t < e["fadeEnd"]:
                missing.append((t, "server.endpoint"))
        elif math.dist(vector(server["endpoint"], where + "/laser/endpoint"), laser["endpoint"]) > 1e-4:
            diff(t, "server.endpoint", laser["endpoint"], server["endpoint"])
        if server.get("active") and server.get("contact"):
            contacts.append(t)
        if server.get("reason"):
            reasons.append(dict(tick=t, reason=server["reason"]))
        attempt = server.get("attempt") is True
        if attempt:
            attempts.append(t)
        if synthetic:
            continue
        if "hpLost" in server and server["hpLost"] is not None:
            number(server["hpLost"], where + "/laser/hpLost", 0, 1e15)
        if not attempt and not server.get("hpLost") and server.get("attackId") is None:
            continue
        attack = server.get("attackId")
        if attack is None or "targetUUID" not in obs:
            missing.append((t, "server.attribution"))
            continue
        require(
            type(attack) in (str, int) and attack not in consumed,
            where + "/laser/attackId",
            attack,
            "unique attackId",
        )
        consumed.add(attack)
        if rows is not None:
            links = index.get((attack, target, trial.r["instance"]["dimension"], f["gameTime"]), [])
            if len(links) != 1:
                missing.append((t, "damage.link"))
                continue
            hit = links[0]
        else:
            hit = server
        before, after, lost = (hit.get(k) for k in ("hpBefore", "hpAfter", "hpLost"))
        reason = server.get("reason")
        if (
            lost is None
            and hit.get("accepted") is False
            and reason
            and before is not None
            and before == after
        ):
            lost = 0
        if lost is None or before is None or after is None:
            missing.append((t, "damage.hp"))
            continue
        for x in (before, after, lost):
            number(x, where + "/laser/hp", 0, 1e15)
        if not lost and not reason:
            missing.append((t, "damage.reason"))
        if lost and (not laser["active"] or not attempt):
            diff(t, "damage.outside_attempt", 0, lost)
        changes.append(
            dict(
                tick=t,
                gameTime=f["gameTime"],
                attackId=attack,
                hpBefore=before,
                hpAfter=after,
                hpLost=lost,
                reason=reason,
                source=hit.get("source"),
                seq=hit.get("seq"),
                iframeTicks=hit.get("iframeTicks"),
                blocked=hit.get("blocked"),
            )
        )

    gaps = event_ranges(missing)
    damage_known = not synthetic and not any(g["source"].startswith(("server", "damage")) for g in gaps)
    valid = [x for x in changes if x["hpLost"] > 0]
    if damage_known:
        expected = trial.case.get("expectedDamageCount")
        if expected is not None and len(valid) != expected:
            candidates = [x["tick"] for x in changes if bool(x["hpLost"]) != bool(expected)]
            diff(min(candidates, default=e["end"]), "damage.count", expected, len(valid))
        if trial.case.get("requireFirstHit") and not any(e["fire"] <= x["tick"] < e["reset"] for x in valid):
            diff(e["fire"], "damage.first_window", "successful first hit", None)
    first = visible[0] if visible else None
    if first is not None and e["fire"] - first < v["minimumWarning"]:
        differences.append(
            dict(
                tick=first,
                source="visual.short_warning",
                expected=v["minimumWarning"],
                observed=e["fire"] - first,
            )
        )
    # A block change explains secondary differences in LOS and endpoint on that tick.
    differences.sort(key=lambda x: (x["tick"], x["source"] != "world.block"))
    status = "failed" if differences else "insufficient" if gaps else "synthetic" if synthetic else "passed"
    start = movement.get(e["lock"])
    end = movement.get(e["end"] - 1)
    final = dot(sub(end, section["reference"]), trial.normal) if end else None
    bounds = section["bounds"]
    return dict(
        status=status,
        synthetic=synthetic,
        firstVisible=first,
        firstVisibleFrame=records[first]["visual"].get("frame") if first is not None else None,
        visibleTicks=len(visible),
        firstWallTick=blocked[0]["tick"] if blocked else None,
        blocked=blocked,
        reasons=reasons,
        firstDifference=differences[0] if differences else None,
        differences=differences,
        gaps=gaps,
        observedContacts=len(contacts),
        observedAttemptTicks=attempts,
        visual=visual_checks,
        measuredAttempts=attempts if not synthetic else None,
        actualDamageCount=len(valid) if damage_known else None,
        actualDamage=sum(x["hpLost"] for x in valid) if damage_known else None,
        healthChanges=changes if not synthetic else None,
        displacement=math.dist(start, end) if start and end else None,
        finalClearance=max(bounds[0] - final, final - bounds[1]) if bounds and end else None,
        frameSamples=len(samples),
        meanFrameMs=sum(samples) / len(samples) if samples else None,
        networkSamples=len(network),
        networkBytes=sum(network) if network else None,
    )


def synthetic_capture(trial):
    """Coverage fixture, deliberately has no real damage or hp fields."""
    frames = []
    for f in trial.finish():
        if f["tick"] < trial.t["lock"]:
            continue
        laser = f["laser"]
        v = f["visual"]
        obs = dict(
            kind="battle",
            case=trial.key,
            variant=trial.variant,
            targetUUID="synthetic",
            feet=list(f["player"]["feet"]),
            laser=dict(
                active=laser["active"],
                eligible=laser["eligible"],
                attempt=laser["attempt"],
                contact=laser["contact"],
                clear=laser["clear"],
                block=laser["firstBlock"]["block"] if laser["firstBlock"] else None,
                endpoint=list(laser["endpoint"]),
            ),
            visual=dict(
                warning=v["warning"],
                beam=v["beam"],
                fade=v["fade"],
                outer=v["outer"],
                core=v["core"],
                decor=v["decor"],
                endpoint=list(laser["endpoint"]),
            ),
        )
        frames.append(dict(tick=f["tick"], observations=[obs]))
    return dict(
        format="mcstudio.capture/1",
        skill=trial.r["skill"],
        revision=trial.capture_revision,
        instance=trial.r["instance"],
        synthetic=True,
        frames=frames,
    )


def counterexamples(plan):
    t1 = plan.trial("T1")
    t4 = plan.trial("T4")
    baseline = synthetic_capture(t1)
    late = deepcopy(baseline)
    early = synthetic_capture(t4)
    gap = deepcopy(baseline)
    focus, fire = t1.t["focus"], t1.t["fire"]
    require(
        t4.geometry and t4.geometry[0]["start"] > t4.t["lock"] and fire - focus >= 2,
        "/counterexamples",
        None,
        "T4 wall after lock and at least two warning ticks",
    )
    wall = t4.geometry[0]["start"]

    def at(doc, t):
        return next(f for f in doc["frames"] if f["tick"] == t)["observations"][0]

    for t in range(focus, focus + 2):
        at(late, t)["visual"]["warning"] = False
    at(early, wall - 1)["laser"] = deepcopy(at(early, wall)["laser"])
    for t in range(fire, fire + 3):
        del at(gap, t)["laser"]
    results = {}
    for key, tr, doc, status, tick, source in (
        ("baseline", t1, baseline, "synthetic", None, None),
        ("warning_late", t1, late, "failed", focus, "visual.warning"),
        ("wall_early", t4, early, "failed", wall - 1, "world.block"),
        ("server_missing", t1, gap, "insufficient", None, None),
    ):
        evidence = compare(tr, doc)
        diff = evidence["firstDifference"] or {}
        ok = (
            evidence["status"] == status
            and diff.get("tick") == tick
            and diff.get("source") == source
            and evidence["actualDamageCount"] is None
        )
        results[key] = dict(
            ok=ok,
            status=evidence["status"],
            firstDifference=evidence["firstDifference"],
            gaps=evidence["gaps"],
            actualDamageCount=evidence["actualDamageCount"],
        )
    return results
