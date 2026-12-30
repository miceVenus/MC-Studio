"""Join a single cast to the observer's attacks and to actual client frame evidence."""

from __future__ import annotations

import math

from .take_plan import require, scenarios, timeline


def _window(rows, meta, tick, ray):
    """Accept the host's two synchronous IMC markers around hurt(), without a Java dependency."""
    if "attackId" in ray or "afterSeq" in ray:
        return ray
    edges = [
        r
        for r in rows
        if r["event"] in ("take.attempt.begin", "take.attempt.end")
        and r["tick"] == tick
        and r["data"].get("targetUuid") == meta["observer"]
    ]
    require(
        [r["event"] for r in edges] == ["take.attempt.begin", "take.attempt.end"],
        f"ray/{tick}/markers",
        len(edges),
        "one begin/end around hurt()",
        "unlinked_damage",
    )
    return {**ray, "afterSeq": edges[0]["seq"], "throughSeq": edges[1]["seq"]}


def attacks(rows, meta, rays):
    starts = [r for r in rows if r["event"] == "attack.begin" and r.get("uuid") == meta["observer"]]
    ends = [r for r in rows if r["event"] == "attack.end" and r.get("uuid") == meta["observer"]]
    linked = []
    used = set()
    for tick, ray in rays.items():
        if not ray["attempt"]:
            continue

        window = _window(rows, meta, tick, ray)

        def belongs(r, scope=window):
            if "attackId" in scope:
                return r["data"].get("attackId") == scope["attackId"]
            return scope.get("afterSeq", 0) < r["seq"] <= scope.get("throughSeq", 0)

        candidates = [
            r
            for r in starts
            if belongs(r) and r["tick"] == tick and r["data"].get("sourceUUID") == meta["actor"]
        ]
        require(
            len(candidates) == 1,
            f"ray/{tick}/attack",
            len(candidates),
            "exactly one matching attack.begin",
            "unlinked_damage",
        )
        start = candidates[0]
        a = start["data"]
        key = a["attackId"]
        finish = [
            r
            for r in ends
            if r["data"].get("attackId") == key and r["tick"] == tick and r["seq"] > start["seq"]
        ]
        require(
            len(finish) == 1
            and key not in used
            and (not window.get("throughSeq") or finish[0]["seq"] <= window["throughSeq"]),
            f"ray/{tick}/end",
            key,
            "one matching attack.end",
            "unlinked_damage",
        )
        used.add(key)
        end = finish[0]["data"]
        require(
            abs(a["hp"] - end["hp"] - end["netLost"]) < 0.0001
            and all(r.get("gameTime") == meta["startGameTime"] + tick for r in (start, finish[0])),
            f"attack/{key}",
            end["netLost"],
            "same-tick health delta",
            "clock_drift",
        )
        linked.append(
            dict(
                tick=tick,
                gameTime=start["gameTime"],
                attackId=key,
                source=a["kind"],
                sourceUUID=a["sourceUUID"],
                begin=start["seq"],
                end=finish[0]["seq"],
                hpBefore=a["hp"],
                hpAfter=end["hp"],
                netLost=end["netLost"],
                accepted=end["accepted"],
                amount=a["amount"],
                invulnerableTicks=a["invulnerableTicks"],
                blocking=a.get("blocking"),
                reason=None if end["netLost"] > 0 else ray.get("reason", "unknown"),
            )
        )
    other = [
        dict(
            tick=r["tick"],
            seq=r["seq"],
            source=r["data"].get("kind"),
            attackId=r["data"].get("attackId"),
            sourceUUID=r["data"].get("sourceUUID"),
        )
        for r in starts
        if r["data"].get("attackId") not in used
    ]
    return linked, other


def visibility(rows, meta, rays, clock, errors, samples, fov, *, yaw=180, pitch=0):
    from .take_evidence import stats

    images = {r["data"]["bridgeFrame"]: r["data"] for r in rows if r["event"] == "client.frame"}
    received = {}
    proof = {}
    for r in rows:
        if r["event"] not in ("vfx.received", "vfx.rendered", "vfx.visible"):
            continue
        d = r["data"]
        t = d.get("skillTick")
        require(
            d.get("cast") == meta["cast"]
            and d.get("entityUUID") == meta["actor"]
            and d.get("observer") == meta["observer"]
            and d.get("clientDimension") == meta["dimension"]
            and d.get("traceId") == meta["traceId"],
            f"trace/{r['seq']}",
            d.get("cast"),
            meta["cast"],
            "mixed_cast",
        )
        require(
            t in rays and d.get("phase") == rays[t]["phase"],
            f"trace/{r['seq']}",
            t,
            "matching ray and phase",
            "clock_drift",
        )
        item = dict(
            tick=t, arrivalTick=r["tick"], seq=r["seq"], bridgeFrame=d["bridgeFrame"], clientNs=d["clientNs"]
        )
        if r["event"] == "vfx.received":
            received.setdefault(t, item)
            continue
        if d.get("proof") not in ("rgb_delta", "host_pixels") or type(d.get("changedPixels")) is not int:
            continue
        im = images.get(d["bridgeFrame"])
        require(
            im
            and im.get("observer") == meta["observer"]
            and im.get("file") in meta["trace"]["shots"]
            and any(
                m.get("skillTick") == t
                and m.get("entityUUID") == meta["actor"]
                and m.get("cast") == meta["cast"]
                and m.get("event") == r["event"]
                for m in im["matches"]
            ),
            f"trace/{r['seq']}/bridgeFrame",
            d["bridgeFrame"],
            "linked client.frame PNG",
            "missing_layer",
        )
        require(
            t in received
            and int(item["clientNs"]) >= int(received[t]["clientNs"])
            and 0 <= d["changedPixels"] <= im["width"] * im["height"],
            f"trace/{r['seq']}",
            t,
            "receive before pixel observation",
            "missing_receipt",
        )
        camera = im["camera"]
        require(
            camera.get("space") == "world"
            and math.dist(camera["position"], samples[t]["eye"]) < 0.06
            and abs((camera["yaw"] - yaw + 180) % 360 - 180) < 0.01
            and abs(camera["pitch"] - pitch) < 0.01
            and camera["fov"] == fov,
            f"vfx/{t}/camera",
            camera,
            samples[t]["eye"],
            "camera_drift",
        )
        if d.get("endpoint") is not None:
            require(
                math.dist(d["endpoint"], rays[t]["endpoint"]) < 0.01,
                f"vfx/{t}/endpoint",
                d["endpoint"],
                rays[t]["endpoint"],
                "endpoint_mismatch",
            )
        item.update(
            changedPixels=d["changedPixels"],
            proof=d["proof"],
            file="shots/" + im["file"],
            probeMs=d.get("probeMs"),
            endpoint=d.get("endpoint"),
            captureMs=im.get("captureMs"),
        )
        for key in ("outer", "core", "decor"):
            if key in d:
                item[key] = d[key]
        if t not in proof or (not proof[t]["changedPixels"] and item["changedPixels"]):
            proof[t] = item
    phases = {}
    for phase, lo, hi in (
        ("warning", clock["warning"], clock["fire"]),
        ("active", clock["fire"], clock["stop"]),
        ("fade", clock["stop"], clock["fade"]),
    ):
        if lo >= hi:
            continue
        first = next((proof[t] for t in range(lo, hi) if t in proof and proof[t]["changedPixels"] > 0), None)
        gaps = [t for t in range(lo, hi) if t not in proof]
        hidden = all(rays[t]["blocked"] for t in range(lo, hi))
        exact = not gaps or (first is not None and gaps[0] > first["tick"])
        phases[phase] = dict(
            serverTrigger=lo,
            clientReceive=received.get(lo),
            firstVisible=first if exact else None,
            firstObserved=first,
            missingPixelTicks=gaps,
            occluded=bool(hidden and not first and not gaps),
        )
        if lo not in received or not exact or (not first and not hidden):
            errors.append(
                dict(
                    code="missing_layer",
                    tick=lo,
                    phase=phase,
                    hint="Supply client receipt, pixel evidence and matching auto frame.",
                )
            )
    return dict(
        phases=phases,
        frames=list(proof.values()),
        probeCost=stats([d["probeMs"] for d in proof.values() if d["probeMs"] is not None]),
        captureCost=stats([d["captureMs"] for d in proof.values() if d["captureMs"] is not None]),
    )


def analyze(p, meta, rows, samples, errors):
    clock = timeline(p)
    scene = meta["scene"]
    config = scenarios(p)[scene]
    vanilla = p["driver"] == "vanilla"
    rays = {}
    moves = []
    wall = None
    failures = []

    def check(ok, t, code, actual, expected):
        if not ok:
            failures.append(
                dict(
                    code=code,
                    tick=t,
                    actual=actual,
                    expected=expected,
                    hint="Inspect the raw trace and player image for this tick.",
                )
            )

    for row in rows:
        d = row["data"]
        if row["event"] == "take.ray":
            t = d["skillTick"]
            expected = (
                "off"
                if t < clock["warning"]
                else "warning"
                if t < clock["fire"]
                else "active"
                if t < clock["stop"]
                else "fade"
                if t < clock["fade"]
                else "off"
            )
            require(
                0 <= t < len(samples)
                and t not in rays
                and d["targetUuid"] == meta["observer"]
                and d.get("phase") == expected,
                f"ray/{t}",
                d.get("phase"),
                expected,
                "ray_mismatch",
            )
            require(
                all(type(d.get(k)) is bool for k in ("blocked", "attempt", "contact", "eligible"))
                and all(
                    len(d[k]) == 3 and all(math.isfinite(x) for x in d[k]) for k in ("origin", "endpoint")
                )
                and (not d["blocked"] or len(d["block"]) == 3),
                f"ray/{t}",
                None,
                "geometry, block, contact, eligibility and attempt",
                "incomplete_ray",
            )
            if d["attempt"]:
                check(
                    d["eligible"] and d["contact"] and expected == "active",
                    t,
                    "unexpected_attempt",
                    d,
                    "eligible active contact",
                )
            rays[t] = d
        elif row["event"] == "take.move":
            t = d["skillTick"]
            moves.append(dict(tick=t, seq=row["seq"], requested=d["requestedFeet"], feet=samples[t]["feet"]))
        elif row["event"] == "take.wall":
            require(wall is None, "wall", d["skillTick"], "single placement")
            wall = dict(d, seq=row["seq"], effectiveGameTime=row["gameTime"])
    missing = next((i for i in range(len(samples)) if i not in rays), None)
    require(
        missing is None,
        "ray",
        missing,
        "one take.ray per skill tick, including off",
        "missing_host_probe",
        "Emit take.ray on the server for every skill tick, with the subject as emitter.",
    )
    require(
        [m["tick"] for m in moves] == [m["at"] for m in config.get("moves", [])],
        "moves",
        moves,
        config.get("moves", []),
        "missing_move",
    )
    pos = [*meta["subjectFeet"]]
    pos[2] += p["combat"]["distance"]
    planned = {
        m["at"]: [x + y for x, y in zip(meta["subjectFeet"], m["pos"], strict=True)]
        for m in config.get("moves", [])
    }
    for t, s in enumerate(samples):
        require(
            not s["invulnerable"]
            and s["hp"] > 0
            and all(
                k in s for k in ("invulnerableTicks", "effects", "armor", "blocking", "absorption", "box")
            ),
            f"target/{t}",
            s.get("hp"),
            "live damageable target with combat state",
            "invalid_target",
        )
        pos = planned.get(t, pos)
        if vanilla or t in planned or scene in ("T1", "T2"):
            check(math.dist(pos, s["feet"]) < 0.03, t, "position_drift", s["feet"], pos)
    block = next(
        (dict(tick=t, block=d["block"], endpoint=d["endpoint"]) for t, d in rays.items() if d["blocked"]),
        None,
    )
    if "wallAt" in config:
        at = config["wallAt"]
        coords = [
            [math.floor(x) + y for x, y in zip(meta["subjectFeet"], v, strict=True)] for v in config["wall"]
        ]
        require(
            wall
            and wall["block"] == "minecraft:stone"
            and sorted(wall["worldCells"]) == sorted(coords)
            and wall["skillTick"] == at
            and wall["readGameTime"] == meta["startGameTime"] + max(0, at - 1)
            and all(s.get("wallConfirmed") for s in samples[at:]),
            "wall",
            wall,
            "12 confirmed stone cells at requested tick",
            "unconfirmed_wall",
        )
        check(
            block
            and block["block"] in coords
            and all(rays[t]["blocked"] for t in range(max(at, clock["warning"]), clock["stop"])),
            at,
            "wall_bypass",
            block,
            coords,
        )
    linked, other = attacks(rows, meta, rays)
    hits = [a["tick"] for a in linked if a["netLost"] > 0]
    attempts = [a["tick"] for a in linked]
    fire, reset = clock["fire"], clock["reset"]
    if scene in ("T1", "T5-before", "T5-after"):
        target = [fire, reset + int(scene == "T5-after")]
        difference = sorted(set(attempts) ^ set(target))
        check(attempts == target, difference[0] if difference else fire, "wrong_window", attempts, target)
        if vanilla or scene == "T1":
            difference = sorted(set(hits) ^ set(target))
            check(hits == target, difference[0] if difference else fire, "wrong_damage", hits, target)
    elif scene in ("T2", "T3", "T4"):
        check(not attempts, attempts[0] if attempts else fire, "unexpected_hit", attempts, [])
    visual = visibility(rows, meta, rays, clock, errors, samples, p["camera"]["fov"])
    if wall:
        after = [f for f in visual["frames"] if f["tick"] >= wall["skillTick"]]
        wall["visibleTicksAfterPlacement"] = [f["tick"] for f in after if f["changedPixels"] > 0]
        wall["firstZeroPixelTick"] = next((f["tick"] for f in after if not f["changedPixels"]), None)
        wall["client"] = next(
            (f for f in after if f["endpoint"] is not None),
            None,
        )
        if not wall["client"]:
            errors.append(
                dict(
                    code="missing_endpoint", tick=wall["skillTick"], hint="Report the rendered beam endpoint."
                )
            )
    firstContact = next((t for t, d in rays.items() if d["phase"] == "active" and d["contact"]), None)
    info = dict(
        wall=wall,
        firstBlocked=block,
        firstContact=firstContact,
        moves=moves,
        attempts=linked,
        hitTicks=hits,
        otherAttacks=other,
        visibility=visual,
        target=samples[0],
        finalHP=samples[-1]["hp"],
    )
    if vanilla:
        box = samples[fire]["box"]
        axis = rays[fire]["origin"][0]
        info["lateralClearanceAtFire"] = max(box[0] - axis, axis - box[3]) - 0.84
    if failures:
        info["status"] = "failed"
        errors.extend(sorted(failures, key=lambda e: e["tick"]))
    return info


def battle_observations(entries, result, scene):
    """Populate shared battle observations only from measured fields on the same cast."""
    if scene.startswith("side-"):
        return
    case, _, variant = scene.partition("-")
    hits = {h["tick"]: h for h in result["attempts"]}
    pixels = {v["tick"]: v for v in result["visibility"]["frames"]}
    for entry in entries:
        t = entry["tick"]
        items = entry["observations"]
        sample = next(o["data"] for o in items if o["event"] == "take.sample")
        ray = next(o["data"] for o in items if o["event"] == "take.ray")
        laser = dict(
            active=ray["phase"] == "active",
            contact=ray["contact"],
            eligible=ray["eligible"],
            attempt=ray["attempt"],
            block=ray.get("block"),
            endpoint=ray["endpoint"],
        )
        if "clear" in ray:
            laser["clear"] = ray["clear"]
        elif sample["fixture"]:
            laser["clear"] = not ray["blocked"]
        if "reason" in ray:
            laser["reason"] = ray["reason"]
        if hit := hits.get(t):
            laser.update(
                attackId=hit["attackId"],
                hpBefore=hit["hpBefore"],
                hpAfter=hit["hpAfter"],
                hpLost=hit["netLost"],
                accepted=hit["accepted"],
                source=hit["source"],
                iframeTicks=hit["invulnerableTicks"],
                seq=hit["begin"],
            )
        observation = dict(
            kind="battle",
            case=case,
            variant=variant or "base",
            targetUUID=sample["observer"],
            feet=sample["feet"],
            laser=laser,
        )
        if proof := pixels.get(t):
            phase = ray["phase"] if proof["changedPixels"] else None
            view = dict(warning=phase == "warning", beam=phase == "active", fade=phase == "fade")
            view.update(
                {k: proof[k] for k in ("endpoint", "outer", "core", "decor") if proof.get(k) is not None}
            )
            observation["visual"] = view
        items.append(observation)
