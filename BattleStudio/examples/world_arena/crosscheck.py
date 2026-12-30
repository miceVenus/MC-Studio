"""Cross-check independent, stationary 06 casts without merging their clocks or attacks."""

import json
import math

from battlestudio.damage import analyze

from .collect import digest, read
from .evidence import require, slot


def compare(path, case, frames):
    control = read(path / "summary.json")
    who = read(path / "capture/readback/index.json")["arena"]["instance"]
    require(
        control["ok"]
        and control["restored"]
        and control["calibration"]
        and control["placement"] == case["placementRevision"]
        and who["cast"] != case["instance"]["cast"]
        and who["dimension"] == case["instance"]["dimension"]
        and all(who[k] == control[k] for k in ("actor", "cast", "startGameTime")),
        f"Unrelated GameBridge evidence at {path}",
    )
    trace = path / "trace.jsonl"
    rows = [json.loads(line) for line in trace.read_text("utf-8-sig").splitlines()]
    rays = [r for r in rows if r["event"] == "take.ray"]
    samples = [r for r in rows if r["event"] == "take.sample"]
    require(len(rays) == len(samples) == len(frames) == 152, "Incomplete GameBridge cast")
    hits = analyze(rows)
    target = samples[0]["data"]["observer"]
    trace_id = rays[0]["traceId"]
    mismatch = []
    health = []
    max_delta = 0
    for t, (ray, pose, frame) in enumerate(zip(rays, samples, frames, strict=True)):
        for r in (ray, pose):
            require(
                (
                    r["uuid"],
                    r["data"]["cast"],
                    r["data"]["skillTick"],
                    r["tick"],
                    r["gameTime"],
                    r["traceId"],
                    r["dimension"],
                )
                == (who["actor"], who["cast"], t, t, who["startGameTime"] + t, trace_id, who["dimension"]),
                "GameBridge cast boundary",
            )
        p = pose["data"]
        d = ray["data"]
        require(target == p["observer"] == d["targetUuid"], "GameBridge target changed")
        b = frame["laser"]
        # TakeProbe constructs its pose before calibration.tick, then logs it after the ray.
        same = (
            p["feet"] == frame["feet"]
            and p["subjectFeet"] == frame["actorFeet"]
            and p["hp"] == frame["hpBefore"]
        )
        same &= sorted(p["slot"], key=lambda x: x["cell"]) == sorted(
            slot(frame["slotMask"]), key=lambda x: x["cell"]
        )
        if b:
            delta = math.dist(d["endpoint"], b["endpoint"])
            max_delta = max(delta, max_delta)
            same &= delta <= case["tolerance"] and math.dist(d["origin"], b["origin"]) <= case["tolerance"]
            same &= all(d[k] == b[k] for k in ("block", "blocked", "contact", "clear", "eligible", "attempt"))
        if d["attempt"]:
            matches = [
                h
                for h in hits
                if h["tick"] == t
                and h["attackerUUID"] == who["actor"]
                and h["targetUUID"] == target
                and d["afterSeq"] < h["seq"] <= h["stages"][-1]["seq"] <= d["throughSeq"] < ray["seq"]
            ]
            require(
                len(matches) == 1
                and all(
                    row["traceId"] == trace_id and row["gameTime"] == ray["gameTime"]
                    for row in rows
                    if d["afterSeq"] < row["seq"] <= d["throughSeq"]
                ),
                "GameBridge damage chain",
            )
            h = matches[0]
            same &= (
                h["hpBefore"] == d["hpBefore"] == frame["hpBefore"]
                and h["hpAfter"] == d["hpAfter"] == frame["hpAfter"]
                and h["hpLost"] == frame["hpLost"]
            )
            health.append(
                dict(
                    skillTick=t,
                    gameTime=ray["gameTime"],
                    attackId=h["attackId"],
                    sampleSeq=pose["seq"],
                    sampleHP=p["hp"],
                    raySeq=ray["seq"],
                    hpBefore=d["hpBefore"],
                    hpAfter=d["hpAfter"],
                    hpLost=h["hpLost"],
                )
            )
        if not same:
            mismatch.append(t)
    return dict(
        instance=who,
        targetUUID=target,
        traceId=trace_id,
        traceSha256=digest(trace),
        matchedAgainst=case["instance"],
        startOfCommonRays=13,
        commonRays=139,
        maxEndpointDelta=max_delta,
        differentTicks=mismatch,
        sampleHealthPhase="beforeDamage",
        attacks=health,
        attackIds=[h["attackId"] for h in hits],
        damageTicks=[h["tick"] for h in hits if h["hpLost"] > 0],
        passed=not mismatch and [h["tick"] for h in hits] == case["attempts"],
    )
