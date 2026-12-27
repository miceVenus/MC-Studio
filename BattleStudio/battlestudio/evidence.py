"""Correlate one server trace with client callbacks, observation logs and real frame captures."""

from __future__ import annotations

import math
from collections import Counter, defaultdict


def finite_position(p):
    return (
        isinstance(p, (tuple, list))
        and len(p) == 3
        and all(type(n) in (int, float) and math.isfinite(n) for n in p)
    )


def joined_key(row):
    return tuple(
        row.get(k)
        for k in ("session", "dimension", "entityUUID", "cast", "clip", "cueId")
    )


def actor_key(data):
    return data.get("entityUUID"), data.get("cast"), data.get("clip")


def choose_binding(bindings, entry):
    found = None
    for rule in bindings.get("bindings", []):
        if rule["clip"] == entry["clip"] and rule["cueId"] == entry["cueId"]:
            if rule.get("stage") == entry["stage"]:
                return rule
            if rule.get("stage") is None:
                found = rule
    return found


def draw_anchor(entry, draw, mode, entity):
    if mode == "snapshot":
        return entry["position"], entry.get("axes"), "server_snapshot"
    subject = draw.get("drawSubject", {})
    visual = subject.get("visual", {})
    if (
        not entity
        or not subject
        or subject.get("uuid") != entry["entityUUID"]
        or subject.get("bridgeFrame") != draw.get("bridgeFrame")
    ):
        return None, None, "missing_same_frame_pose"
    if visual.get("clip") != entry["clip"] or visual.get("pose", -1) < 0:
        # A packet can precede the first entity metadata update. Keep this distinct from a follow comparison.
        if entry["tick"] == 0:
            return entry["position"], entry.get("axes"), "initial_packet_before_pose"
        return None, None, "clip_not_rendered"
    if visual.get("frame") != visual.get("renderedFrame"):
        return None, None, "stale_pose"
    from entitystudio.geometry import sample

    clip = entry["clip"]
    length = entity["clips"][clip]["length"]
    # The rendered pose is already on the original animation clock. Do not retime it a second time.
    clock = {"hit": None, "length": length, "poseLength": length, "events": []}
    pose = sample(
        entity,
        clip,
        visual["pose"],
        origin=subject["feet"],
        yaw=visual["heading"],
        aim=visual["center"],
        volumes=False,
        _clock=clock,
    )
    anchor = pose["sockets"][entry["socket"]]
    return anchor["pos"], anchor["axes"], "same_frame_pose"


def delta_ms(event, origin):
    try:
        return round((int(event["clientNs"]) - int(origin)) / 1e6, 4)
    except (KeyError, TypeError, ValueError):
        return None


def server_pose(entry, data, entity, policies, issue):
    """Re-evaluate the authored clock at the captured yaw, feet and actual lock point."""
    if not entity:
        return
    if not (
        finite_position(data.get("feet"))
        and finite_position(data.get("aim"))
        and finite_position(entry["position"])
        and data.get("space") == "world"
        and isinstance(data.get("yaw"), (int, float))
    ):
        issue(
            entry,
            "server.transform",
            "feet, heading, aim and world socket",
            "missing fields",
            unverified=True,
        )
        return
    try:
        from entitystudio.geometry import sample

        pose = sample(
            entity,
            entry["clip"],
            entry["tick"],
            stage=entry["stage"],
            origin=data["feet"],
            yaw=data["yaw"],
            aim=data["aim"],
            volumes=False,
        )
        anchor = pose["sockets"][entry["socket"]]
    except (ImportError, ValueError, KeyError, TypeError, IndexError) as exc:
        issue(
            entry,
            "server.pose",
            "sampled socket for this stage",
            str(exc),
            unverified=True,
        )
        return
    distance = math.dist(anchor["pos"], entry["position"])
    result = {
        "poseTick": pose["poseTick"],
        "position": anchor["pos"],
        "distanceBlocks": distance,
        "yaw": data["yaw"],
        "feet": data["feet"],
        "aim": data["aim"],
    }
    entry["serverPose"] = result
    if (
        isinstance(entry["axes"], list)
        and len(entry["axes"]) == 3
        and all(map(finite_position, entry["axes"]))
    ):
        result["maxAxisDelta"] = max(
            math.dist(a, b) for a, b in zip(entry["axes"], anchor["axes"], strict=True)
        )
    else:
        issue(
            entry,
            "server.axes",
            "right/up/forward in world space",
            entry["axes"],
            unverified=True,
        )
    tol = policies["positionToleranceBlocks"]
    if tol is not None and distance > tol:
        issue(entry, "server.socket.world", anchor["pos"], entry["position"])


def analyse(rows, log, resources, settings=None):
    settings = settings or {}
    head = rows[0] if rows else {}
    env = head.get("data", {})
    scope = {
        "session": head.get("session", env.get("session")),
        "traceId": head.get("traceId"),
        "dimension": head.get("dimension", env.get("dimension")),
        "world": head.get("world", env.get("level")),
    }
    policies = {
        "mode": settings.get("timing", "frozen"),
        "units": {
            "ticks": "simulation ticks",
            "position": "world blocks",
            "latency": "ms",
            "frame": "client render sequence",
        },
        "transport": "integrated",
        "clock": "server dispatch and client callback in the same JVM",
        "serverToleranceTicks": settings.get("serverToleranceTicks"),
        "positionToleranceBlocks": settings.get("positionToleranceBlocks"),
        "clientToleranceTicks": settings.get("clientToleranceTicks"),
        "sampling": "dispatch + first submission + framebuffer in RenderFrameEvent.Post",
    }
    observer = log.get("observer")
    entries = []
    faults = []
    missing = []
    casts = {}
    cancelled = {}
    damage = defaultdict(list)
    seen = set()
    client = defaultdict(list)
    frames = {}
    for capture in log.get("frames", []):
        frames[(capture["observer"], capture["bridgeFrame"])] = capture
    for e in log.get("events", []):
        if e.get("source", "combat") != "combat":
            continue
        if any(
            e.get(k, scope[k]) != scope[k]
            for k in ("session", "dimension", "traceId", "world")
        ):
            continue
        if e.get("event") != "vfx.sent" and e.get("observer") != observer:
            continue
        client[joined_key(e)].append(e)

    def issue(entry, field, expected, actual, *, unverified=False):
        dest = missing if unverified else faults
        dest.append(
            {
                "field": field,
                "expected": expected,
                "actual": actual,
                "caseTick": entry.get("caseTick"),
                "actor": entry.get("actor"),
                "entityUUID": entry.get("entityUUID"),
                "cast": entry.get("cast"),
                "clip": entry.get("clip"),
                "cueId": entry.get("cueId"),
                "screenshot": entry.get("screenshot"),
            }
        )

    for row in rows:
        data = row["data"]
        if any(row.get(k, scope[k]) != scope[k] for k in scope):
            issue(
                {"caseTick": row.get("tick")},
                "trace.scope",
                scope,
                {k: row.get(k) for k in scope},
            )
        if row["event"] == "damage":
            damage[(data.get("sourceUUID", data.get("source")), row["tick"])].append(
                {
                    "victim": row["actor"],
                    "uuid": row.get("uuid"),
                    "hpBefore": data.get("hpBefore"),
                    "hp": data.get("hp"),
                    "lost": data.get("lost"),
                    "seq": row["seq"],
                }
            )
        if row["event"] in (
            "skill.cancel",
            "animation.cancel",
            "skill.unload",
            "animation.unload",
        ):
            cancelled[actor_key(data)] = {
                "caseTick": row["tick"],
                "tick": data.get("frame"),
                "reason": data.get("reason"),
                "seq": row["seq"],
            }

    for row in rows:
        if row["event"] != "timeline":
            continue
        data = row["data"]
        cue = data["cue"]
        entry = {
            **scope,
            "actor": row["actor"],
            "entityUUID": data.get("entityUUID", row.get("uuid")),
            "entity": data.get("entity"),
            "revision": data.get("revision"),
            "cast": data["cast"],
            "clip": data["clip"],
            "stage": data.get("stage", 1),
            "cueId": cue["id"],
            "track": cue["track"],
            "signal": cue["action"],
            "caseTick": row["tick"],
            "gameTime": row["gameTime"],
            "tick": data["frame"],
            "sourceTick": cue["tick"],
            "socket": cue.get("socket", "$root"),
            "volume": cue.get("volume"),
            "position": data.get("position"),
            "axes": data.get("axes"),
            "seq": row["seq"],
            "dispatchNs": row.get("monotonicNs"),
            "space": data.get("space", "world"),
        }
        entries.append(entry)
        server_pose(
            entry, data, resources["entities"].get(entry["entity"]), policies, issue
        )
        cast = actor_key(entry)
        group = casts.setdefault(
            cast,
            {
                "entityUUID": entry["entityUUID"],
                "actor": entry["actor"],
                "cast": entry["cast"],
                "clip": entry["clip"],
                "stage": entry["stage"],
                "start": row["tick"] - data["frame"],
                "events": [],
                "interruption": cancelled.get(cast),
                "damage": [],
            },
        )
        group["events"].append(entry)
        if joined_key(entry) in seen:
            issue(entry, "server.cue.count", 1, "duplicate")
        seen.add(joined_key(entry))
        if entry["signal"] == "damage" and entry["track"] == "combat":
            entry["damage"] = damage.get(
                (entry["entityUUID"] or entry["actor"], row["tick"]), []
            )
            group["damage"].extend(entry["damage"])
        if cue["track"] != "fx":
            continue
        binding_set = resources["effects"].get(entry["entity"], {})
        binding = choose_binding(binding_set, entry)
        related = client[joined_key(entry)]
        receipt = correlate(
            entry,
            related,
            frames,
            binding,
            binding_set,
            resources,
            policies,
            observer,
            log,
            issue,
        )
        entry["client"] = receipt

    # A warning and damage can share a volume without having the same event ID.
    for group in casts.values():
        events = group["events"]
        initial = events[0]
        timeline = resources["timelines"].get(initial["entity"], {})
        plan = (
            timeline.get("stage2")
            if group["stage"] == 2
            else timeline.get("clips", {}).get(group["clip"])
        )
        group["counts"] = dict(Counter(e["track"] for e in events))
        group["cueOrder"] = [e["cueId"] for e in events]
        group["end"] = events[-1]["caseTick"]
        if not plan or plan.get("clip") != group["clip"]:
            issue(
                initial,
                "timeline",
                "same-revision clip and stage",
                "not available",
                unverified=True,
            )
            group.pop("events")
            continue
        expected = {e["id"]: e for e in plan["events"]}
        order = []
        for entry in events:
            defn = expected.get(entry["cueId"])
            if not defn:
                issue(entry, "cueId", "authored cue", entry["cueId"])
                continue
            order.append(list(expected).index(entry["cueId"]))
            if timeline["revision"] != entry["revision"]:
                issue(entry, "revision", timeline["revision"], entry["revision"])
            entry["expectedTick"] = defn["tick"]
            entry["tickDelta"] = entry["tick"] - defn["tick"]
            for field, actual, target in (
                ("stage", entry["stage"], group["stage"]),
                ("track", entry["track"], defn["track"]),
                ("action", entry["signal"], defn["action"]),
                ("socket", entry["socket"], defn.get("socket", "$root")),
                ("volume", entry["volume"], defn.get("volume")),
                (
                    "sourceTick",
                    entry["sourceTick"],
                    defn.get("sourceTick", defn["tick"]),
                ),
                ("caseTick", entry["caseTick"], group["start"] + entry["tick"]),
                (
                    "gameTime",
                    entry["gameTime"],
                    head.get("gameTime", 0) + entry["caseTick"],
                ),
            ):
                if actual != target:
                    issue(entry, "server." + field, target, actual)
            if (
                policies["serverToleranceTicks"] is not None
                and abs(entry["tickDelta"]) > policies["serverToleranceTicks"]
            ):
                issue(entry, "server.tick", defn["tick"], entry["tick"])
        if order != sorted(order):
            issue(initial, "server.order", list(expected), group["cueOrder"])
        if settings.get("fullCast"):
            wanted = [
                e["id"]
                for e in plan["events"]
                if not group["interruption"]
                or e["tick"] <= group["interruption"]["tick"]
            ]
            if wanted != group["cueOrder"]:
                first = next(
                    (
                        i
                        for i, (x, y) in enumerate(zip(wanted, group["cueOrder"]))
                        if x != y
                    ),
                    min(len(wanted), len(events)),
                )
                tick = (
                    expected[wanted[first]]["tick"]
                    if first < len(wanted)
                    else events[min(first, len(events) - 1)]["tick"]
                )
                issue(
                    {**initial, "caseTick": group["start"] + tick},
                    "server.sequence",
                    wanted,
                    group["cueOrder"],
                )
        if group["interruption"]:
            for entry in events:
                if entry["seq"] > group["interruption"]["seq"]:
                    issue(entry, "after_interrupt", "no cue", entry["cueId"])
        for entry in events:
            if entry["track"] != "fx":
                continue
            v = entry["client"]
            if (
                settings.get("requireStop")
                and v.get("created")
                and not v.get("stopped")
            ):
                issue(entry, "stop", "stopped", "still active or missing record")
            if (
                group["interruption"]
                and v.get("mode") == "follow"
                and v.get("created")
                and not v.get("stopped")
            ):
                issue(entry, "interrupted.follow", "stopped", "missing stop")
            if entry["socket"] == "$aim" or any(
                r.get("volume") for r in client[joined_key(entry)]
            ):
                warning = next(
                    (
                        e
                        for e in events
                        if e["track"] == "combat"
                        and e["signal"] == "warning"
                        and e["caseTick"] == entry["caseTick"]
                    ),
                    None,
                )
                if warning:
                    contact = next(
                        (
                            r["data"].get("contact")
                            for r in rows
                            if r["seq"] == warning["seq"]
                        ),
                        None,
                    )
                    if contact and contact["kind"] == "sweep" and warning["volume"]:
                        entry["volume"] = warning["volume"]
                        check_sweep(
                            entry, contact, client[joined_key(entry)], policies, issue
                        )
                        damage_sample = next(
                            (
                                item
                                for item in events
                                if item["signal"] == "damage"
                                and item["volume"] == warning["volume"]
                            ),
                            None,
                        )
                        if damage_sample:
                            actual = next(
                                (
                                    r["data"].get("contact")
                                    for r in rows
                                    if r["seq"] == damage_sample["seq"]
                                ),
                                None,
                            )
                            comparison = compare_sweep(contact, actual)
                            entry["prediction"] = comparison
                            tol = policies["positionToleranceBlocks"]
                            if not comparison or (
                                tol is not None
                                and max(
                                    comparison["maxDeltaBlocks"],
                                    comparison["radiusDeltaBlocks"],
                                )
                                > tol
                            ):
                                issue(
                                    damage_sample,
                                    "warning.prediction",
                                    {"points": len(contact["path"]), "tolerance": tol},
                                    comparison,
                                )
        group.pop("events")
    fx = [e for e in entries if e["track"] == "fx"]
    if settings.get("expectNoAttack"):
        if not log.get("installed"):
            issue(
                {},
                "noncombat.fx",
                "plugin to observe unrelated effects",
                "not_installed",
                unverified=True,
            )
        for row in (r for events in client.values() for r in events):
            if row.get("source") == "combat" and row.get("event") in (
                "vfx.sent",
                "vfx.created",
                "vfx.rendered",
            ):
                issue(row, "noncombat.fx", 0, row.get("event"))
    if settings.get("fullCast") and not casts:
        issue({}, "server.cast", "an observed cast", "missing")
    if settings.get("replay"):
        r = log.get("replay") or {}
        if r.get("state") != "sent":
            issue({}, "replay", "presentation replay", r.get("reason"), unverified=True)
        else:
            match = next(
                (e for e in fx if all(e.get(k) == v for k, v in r["request"].items())),
                None,
            )
            if not match:
                issue({}, "replay.cue", "existing presentation", r["request"])
            elif match["client"].get("duplicates") != 1:
                issue(match, "replay.duplicates", 1, match["client"].get("duplicates"))
    if (
        settings.get("requireStop")
        and log.get("installed")
        and log.get("end", {}).get("active") != 0
    ):
        issue(
            {},
            "active",
            "0",
            log.get("end", {}).get("active"),
            unverified=not log.get("end"),
        )
    if log.get("errors"):
        issue({}, "client.log", "complete", log["errors"], unverified=True)
    for key, related in client.items():
        if (
            key not in seen
            and key[-1] != "interrupt"
            and any(e.get("event") == "vfx.created" for e in related)
        ):
            issue(
                {"entityUUID": key[2], "cast": key[3], "clip": key[4], "cueId": key[5]},
                "unexpected_fx",
                "no unrelated effect",
                "created",
            )
    faults.sort(key=lambda d: d["caseTick"] if d.get("caseTick") is not None else 10**9)
    state = (
        "failed"
        if faults
        else "unverified"
        if missing
        else "observed"
        if fx or settings.get("expectNoAttack")
        else "not_applicable"
    )
    poses = [r["serverPose"] for r in entries if r.get("serverPose")]
    summary = {
        "state": state,
        "events": len(fx),
        "received": sum(bool(e["client"].get("received")) for e in fx),
        "serverPoses": len(poses),
        "maxServerPositionDeltaBlocks": max(
            (p["distanceBlocks"] for p in poses), default=None
        ),
        "maxServerAxisDelta": max(
            (p["maxAxisDelta"] for p in poses if "maxAxisDelta" in p), default=None
        ),
        "drawn": sum(bool(e["client"].get("rendered")) for e in fx),
        "screenshots": sum(bool(e.get("screenshot")) for e in fx),
        "stopped": sum(bool(e["client"].get("stopped")) for e in fx),
        "active": log.get("end", {}).get("active"),
        "replay": log.get("replay"),
        "firstDifference": faults[0] if faults else None,
        "missing": len(missing),
        "faults": len(faults),
        "manualReview": "unreviewed",
        "reason": missing[0]["actual"] if missing else None,
    }
    return {
        "scope": scope,
        "observer": observer,
        "policy": policies,
        "summary": summary,
        "casts": list(casts.values()),
        "entries": entries,
        "failures": faults,
        "unverified": missing,
    }


def correlate(
    entry,
    related,
    frames,
    binding,
    binding_set,
    resources,
    policies,
    observer,
    log,
    issue,
):
    by = defaultdict(list)
    for row in related:
        by[row["event"].removeprefix("vfx.")].append(row)

    def first(name):
        return by[name][0] if by[name] else {}

    received = first("received")
    draw = first("rendered")
    sent = first("sent")
    stop = first("stopped")
    cull = first("culled")
    shot = frames.get((observer, draw.get("bridgeFrame"))) if draw else None
    if shot and not any(
        m.get("seq") == draw.get("seq")
        and m.get("instanceId") == draw.get("instanceId")
        and m.get("event") == "vfx.rendered"
        and all(
            m.get(k) == entry.get(k) for k in ("entityUUID", "cast", "clip", "cueId")
        )
        for m in shot.get("matches", [])
    ):
        shot = None
    if shot:
        entry["screenshot"] = shot["file"]
    result = {
        "observer": observer,
        "mode": (binding or {}).get("mode"),
        "sent": len(by["sent"]),
        "received": len(by["received"]),
        "created": len(by["created"]),
        "rendered": len(by["rendered"]),
        "stopped": len(by["stopped"]),
        "duplicates": len(by["duplicate"]),
        "effect": (draw or sent).get("effect"),
        "effectRevision": (draw or sent).get("revision"),
        "instanceId": (draw or sent).get("instanceId"),
        "stopReason": stop.get("reason"),
        "culled": cull.get("reason"),
        "renderFrame": draw.get("renderFrame"),
        "bridgeFrame": draw.get("bridgeFrame"),
        "submission": draw.get("position"),
        "camera": shot.get("camera") if shot else None,
        "phases": [
            {
                k: event[k]
                for k in (
                    "seq",
                    "event",
                    "reason",
                    "observedGameTime",
                    "renderFrame",
                    "bridgeFrame",
                    "active",
                    "vertices",
                )
                if k in event
            }
            for event in related
        ],
    }
    if not log.get("installed") and not related:
        issue(entry, "client", "client observations", "not_installed", unverified=True)
        result["state"] = "not_installed"
        return result
    absent = []
    for stage in ("sent", "received", "created", "rendered"):
        if not by[stage]:
            absent.append(stage)
        if stage != "received" and len(by[stage]) > 1:
            issue(entry, "client." + stage, 1, len(by[stage]))
    if not shot:
        absent.append("screenshot")
    result["state"] = "observed"
    if absent:
        reason = (
            "culled:" + str(cull.get("reason", "unknown"))
            if cull
            else "missing:" + ",".join(absent)
        )
        if log.get("errors") and any(
            e.get("reason") == "timeout" for e in log["errors"]
        ):
            reason = "timeout"
        issue(
            entry,
            "client",
            "dispatch, receive, create, draw and matching screenshot",
            reason,
            unverified=True,
        )
        result["state"] = reason
    if not binding:
        issue(
            entry,
            "binding",
            "matching declared binding",
            "missing binding",
            unverified=True,
        )
    if not observer:
        issue(entry, "observer", "known observation client", None, unverified=True)
    if not result["instanceId"] and related:
        issue(entry, "instanceId", "recorded playback instance", None, unverified=True)
    if draw and (draw.get("bridgeFrame") is None or draw.get("renderFrame") is None):
        issue(
            entry,
            "renderFrame",
            "recorded render and camera frames",
            "missing",
            unverified=True,
        )
    if by["duplicate"] and len(by["received"]) != len(by["duplicate"]) + 1:
        issue(
            entry,
            "client.received",
            "one reception plus each duplicate",
            len(by["received"]),
        )
    if len(by["received"]) > 1 and not by["duplicate"]:
        issue(entry, "client.received", 1, len(by["received"]))
    if len(by["stopped"]) > 1:
        issue(entry, "client.stopped", 1, len(by["stopped"]))
    if by["created"] and by["rendered"] and not by["received"]:
        issue(
            entry,
            "client.order",
            "receipt before create",
            "no receipt",
            unverified=True,
        )
    order = [
        first(phase).get("seq")
        for phase in ("sent", "received", "created", "rendered", "stopped")
        if first(phase)
    ]
    if all(isinstance(n, int) for n in order) and order != sorted(order):
        issue(
            entry, "client.order", "sent, received, created, rendered, stopped", order
        )
    for event in related:
        for field, want in (
            ("sourceTick", entry["sourceTick"]),
            ("tick", entry["tick"]),
            ("signal", entry["signal"]),
            ("entityRevision", entry["revision"]),
            ("revision", binding_set.get("revision")),
            ("socket", (binding or {}).get("socket")),
            ("effect", (binding or {}).get("effect")),
            ("gameTime", entry["gameTime"]),
        ):
            if want is not None and event.get(field) != want:
                issue(
                    entry,
                    "client." + field,
                    want,
                    event.get(field),
                    unverified=field not in event,
                )
                break
        if event.get("instanceId") != result["instanceId"]:
            issue(entry, "instanceId", result["instanceId"], event.get("instanceId"))
    for label, event in (("receive", received), ("draw", draw)):
        if not event:
            continue
        result[label + "DelayMs"] = delta_ms(event, entry.get("dispatchNs"))
        if "observedGameTime" in event:
            delay = event["observedGameTime"] - entry["gameTime"]
            result[label + "DelayTicks"] = delay
            expected = (binding or {}).get("offsetTicks", 0) if label == "draw" else 0
            tolerance = policies["clientToleranceTicks"]
            if tolerance is not None and abs(delay - expected) > tolerance:
                issue(entry, "client." + label + "DelayTicks", expected, delay)
    if draw and binding:
        if draw.get("space") != "world" or not finite_position(draw.get("position")):
            issue(entry, "position", "world blocks", draw.get("space"), unverified=True)
        else:
            target, axes, compare = draw_anchor(
                entry, draw, binding["mode"], resources["entities"].get(entry["entity"])
            )
            result["reference"] = compare
            result["expectedPosition"] = target
            visual = draw.get("drawSubject", {}).get("visual", {})
            result["poseTickAtDraw"] = visual.get("pose")
            result["castTickAtDraw"] = visual.get("frame")
            if finite_position(target):
                delta = math.dist(target, draw["position"])
                result["distanceBlocks"] = delta
                if (
                    axes
                    and isinstance(draw.get("axes"), list)
                    and len(draw["axes"]) == len(axes) == 3
                ):
                    result["maxAxisDelta"] = max(
                        math.dist(a, b) for a, b in zip(axes, draw["axes"], strict=True)
                    )
                tol = policies["positionToleranceBlocks"]
                if tol is not None and delta > tol:
                    issue(entry, "position.world", target, draw["position"])
            else:
                issue(entry, "position", "same-frame socket", compare, unverified=True)
    return result


def compare_sweep(contact, actual):
    if not actual:
        return None
    path = actual.get("path")
    radius = actual.get("radius")
    if (
        not isinstance(path, list)
        or not path
        or len(path) != len(contact["path"])
        or not all(map(finite_position, path))
        or type(radius) not in (int, float)
        or not math.isfinite(radius)
    ):
        return None
    error = max(math.dist(a, b) for a, b in zip(path, contact["path"], strict=True))
    return {
        "points": len(path),
        "maxDeltaBlocks": error,
        "radius": radius,
        "radiusDeltaBlocks": abs(radius - contact["radius"]),
    }


def check_sweep(entry, contact, related, policies, issue):
    draw = next((r for r in related if r["event"] == "vfx.rendered"), None)
    if not draw:
        return
    comparison = compare_sweep(contact, draw)
    if not comparison or draw.get("volume") != entry["volume"]:
        issue(
            entry,
            "warning.sweep",
            {
                "volume": entry["volume"],
                "points": len(contact["path"]),
                "radius": contact["radius"],
            },
            {
                "volume": draw.get("volume"),
                "points": len(draw["path"])
                if isinstance(draw.get("path"), list)
                else None,
                "radius": draw.get("radius"),
            },
        )
        return
    entry["client"]["sweep"] = comparison
    error = max(comparison["maxDeltaBlocks"], comparison["radiusDeltaBlocks"])
    tol = policies["positionToleranceBlocks"]
    if tol is not None and error > tol:
        issue(entry, "warning.sweep error", tol, error)
