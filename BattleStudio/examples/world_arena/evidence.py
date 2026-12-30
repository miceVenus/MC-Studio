"""Join the 03 calibration trace by cast, sequence, actors and damage stages."""

import math
from collections import defaultdict

from battlestudio.damage import analyze


def require(ok, what):
    if not ok:
        raise ValueError(what)


def slot(mask):
    require(type(mask) is int and 0 <= mask <= 4095, "Invalid wall mask")
    return [
        {
            "cell": [127 + i % 3, 80 + i // 3, -150],
            "state": "minecraft:stone" if mask & (1 << i) else "minecraft:air",
        }
        for i in range(12)
    ]


def decode(scene, arm, rows, session):
    """Return unrounded world-space readings. Never fill a gap with planned coordinates."""
    identity = {k: arm[k] for k in ("actor", "cast", "dimension", "startGameTime")}
    require(rows and arm["actor"] != arm["target"], "Missing trace or target")
    trace = rows[0]["traceId"]
    head = rows[0]["data"]
    require(
        rows[0]["event"] == "begin"
        and head["profile"] == "minimal"
        and head["preset"] == "benchmark"
        and head["seed"] == 771
        and head["minecraft"] == "1.21.1"
        and head["loader"] == "21.1.268"
        and head["frozen"]
        and head["dayTime"] == 6000
        and head["weather"] == "clear",
        "Unexpected test environment",
    )
    groups = defaultdict(list)
    previous = 0
    for seq, r in enumerate(rows, 1):
        require(
            r["session"] == session
            and r["traceId"] == trace
            and r["seq"] == seq
            and r["dimension"] == arm["dimension"]
            and r["world"] == head["level"],
            f"{scene} trace boundary #{seq}",
        )
        d = r["data"]
        t = r["tick"]
        require(previous <= t <= 151 and r["gameTime"] == arm["startGameTime"] + t, f"{scene} clock #{seq}")
        previous = t
        if r["event"].startswith("battlerange."):
            require(
                r["uuid"] == arm["actor"]
                and d["cast"] == arm["cast"]
                and d["targetUuid"] == arm["target"]
                and (d["event"], d["scene"], d["skillTick"]) == (r["event"], scene, t),
                f"{scene} cast #{seq}",
            )
            groups[d["event"]].append(r)
    samples = groups["battlerange.sample"]
    require([r["tick"] for r in samples] == list(range(152)), f"{scene} missing or duplicated sample")
    attempts = [r["tick"] for r in samples if r["data"]["attempt"]]
    begin = groups["battlerange.attempt"]
    end = groups["battlerange.outcome"]
    hits = analyze(rows)
    for stream in [begin, end, hits]:
        require([r["tick"] for r in stream] == attempts, f"{scene} incomplete or unrelated attack chain")
    by_tick = {}
    for first, last, h in zip(begin, end, hits, strict=True):
        t = h["tick"]
        d = samples[t]["data"]
        lo, hi = first["seq"], last["seq"]
        stages = h["stages"]
        require(
            h["attackId"] is not None
            and h["attackerUUID"] == arm["actor"]
            and h["targetUUID"] == arm["target"]
            and h["source"] == "mob"
            and h["dimension"] == arm["dimension"]
            and [s["event"] for s in stages]
            == ["attack.begin", "incoming", "damage.pre", "damage.pre_final", "damage", "attack.end"]
            and lo < stages[0]["seq"] <= stages[-1]["seq"] < hi < samples[t]["seq"]
            and all(rows[s["seq"] - 1]["tick"] == t for s in stages),
            f"{scene} damage attribution at {t}",
        )
        require(
            first["data"]["hp"] == d["hpBefore"] == h["hpBefore"]
            and last["data"]["hp"] == d["hpAfter"] == h["hpAfter"]
            and last["data"]["accepted"] == d["accepted"] == h["accepted"]
            and h["netLost"] == h["hpLost"] == d["hpBefore"] - d["hpAfter"],
            f"{scene} damage disagreement at {t}",
        )
        h.update(
            skillTick=t,
            gameTime=first["gameTime"],
            cast=arm["cast"],
            traceId=trace,
            attemptSeq=lo,
            outcomeSeq=hi,
            requested=first["data"]["amount"],
        )
        by_tick[t] = h
    frames = []
    consumed = False
    for t, r in enumerate(samples):
        d = r["data"]
        require(d["dayTime"] == 6000 and not (d["rain"] or d["thunder"]), f"{scene} environment at {t}")
        require(
            (not frames or d["hpBefore"] == frames[-1]["hpAfter"])
            and (d["attempt"] or d["hpBefore"] == d["hpAfter"]),
            f"{scene} unrelated health change at {t}",
        )
        ray = d.get("ray")
        active = d["phase"] == "active"
        require(
            (ray is not None) == (t >= 13) and active == (96 <= t < 119), f"{scene} unexpected phase at {t}"
        )
        if t == 109:
            consumed = False
        eligible = d["eligible"]
        attempt = d["attempt"]
        require(
            eligible == (active and not consumed)
            and attempt == (eligible and ray["contact"] and ray["clear"]),
            f"{scene} inconsistent gate at {t}",
        )
        consumed |= attempt
        reason = (
            "inactive"
            if not active
            else "occluded"
            if not ray["clear"]
            else "miss"
            if not ray["contact"]
            else "already_attempted"
            if not eligible
            else "attempt"
        )
        hit = by_tick.get(t)
        laser = None
        if ray:
            require(
                math.isclose(math.dist(ray["origin"], ray["endpoint"]), ray["distance"], abs_tol=1e-7)
                and ray["beforeAim"]
                == (ray["blocked"] and ray["distance"] < math.dist(ray["origin"], ray["aim"])),
                f"{scene} inconsistent clip at {t}",
            )
            laser = dict(
                ray,
                active=active,
                eligible=eligible,
                attempt=attempt,
                reason=reason,
                window=(1 if t < 109 else 2) if active else None,
            )
        frames.append(
            dict(
                scene=scene,
                cast=arm["cast"],
                actor=arm["actor"],
                targetUUID=arm["target"],
                dimension=arm["dimension"],
                traceId=trace,
                seq=r["seq"],
                sceneTick=t,
                skillTick=t,
                gameTime=r["gameTime"],
                phase=d["phase"],
                actorFeet=d["actorFeet"],
                yaw=d["yaw"],
                feet=d["feet"],
                eye=d["eye"],
                box=d["box"],
                slotMask=d["slots"],
                laser=laser,
                attackId=hit["attackId"] if hit else None,
                accepted=d.get("accepted"),
                hpBefore=d["hpBefore"],
                hpAfter=d["hpAfter"],
                hpLost=d["hpBefore"] - d["hpAfter"],
                iframeTicks=d["invulnerableTicks"],
            )
        )
    return identity, frames, hits


def insertion(rows, frames):
    """Order two rays within the insertion tick, separate from the end-of-tick sample."""
    pre = "battlerange.before_insert"
    post = "battlerange.after_insert"
    pair = [r for r in rows if r["event"] in (pre, post)]
    require(
        [(r["tick"], r["event"]) for r in pair] == [(85, pre), (85, post)]
        and frames[84]["seq"] < pair[0]["seq"] < pair[1]["seq"] < frames[85]["seq"] < frames[86]["seq"],
        "Insertion order unclear",
    )
    window = []
    for r in rows:
        if 84 <= r["tick"] <= 86 and r["event"] in (pre, post, "battlerange.sample"):
            d = r["data"]
            window.append(
                dict(
                    skillTick=r["tick"],
                    gameTime=r["gameTime"],
                    seq=r["seq"],
                    stage=r["event"],
                    cast=d["cast"],
                    slot=slot(d["slots"]),
                    laser=d["ray"],
                )
            )
    return window
