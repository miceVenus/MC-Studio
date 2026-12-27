"""Deterministic authored ticks, cue order and binding checks. No executable expressions."""

from __future__ import annotations

import math
from copy import deepcopy

from .schema import keys, number, require, valid_name, vec

COMBAT = ("start", "lock", "warning", "damage", "knockback", "end")
LANES = ("combat", "fx", "sound", "marker")
SHAPES = {
    "box": {"size"},
    "sphere": {"radius"},
    "capsule": {"radius", "length"},
    "ray": {"length"},
    "sweep": {"radius", "history", "samples"},
    "cylinder": {"radius", "height"},
    "sector": {"radius", "height", "angle"},
}
ROOT = "$root"
AIM = "$aim"


def legacy(data):
    a = data["attack"]
    ticks = [0, 0, 0, a["hit"], a["hit"], data["clips"][a["clip"]]["length"]]
    return [
        {"tick": t, "track": "combat", "action": op, "id": op}
        for t, op in zip(ticks, COMBAT, strict=True)
    ]


def normalized(data):
    """Supply the original one-hit behavior for legacy sources without explicit lanes."""
    lanes = deepcopy(data.get("timelines", {}))
    lanes.setdefault(data["attack"]["clip"], legacy(data))
    return lanes


def impact_tick(events):
    return next(
        (
            event["tick"]
            for event in events
            if event["track"] == "combat" and event["action"] == "damage"
        ),
        None,
    )


def sample_tick(t, old_hit, old_end, hit, end):
    """Map a tick from a stretched cast back to the original pose curve."""
    return (
        t * old_hit / hit
        if t <= hit
        else old_hit + (t - hit) * (old_end - old_hit) / (end - hit)
    )


def event_tick(t, old_hit, old_end, hit, end):
    """Forward mapping, positive half-ties round up on Python, Java and JS."""
    return math.floor(sample_tick(t, hit, end, old_hit, old_end) + 0.5)


def warp_bindings(data, clip, old_hit, old_end, hit, end):
    def adjust(t):
        return event_tick(t, old_hit, old_end, hit, end)

    for event in data.get("timelines", {}).get(clip, []):
        event["tick"] = adjust(event["tick"])
    for v in data.get("volumes", {}).values():
        if v.get("clip") == clip:
            for key in ("start", "end"):
                if key in v:
                    v[key] = adjust(v[key])


def validate_bindings(data, bones):
    filename = "entities/" + data["id"].split(":")[-1] + ".json"

    def reference(value, choices, field, kind):
        if not isinstance(value, str) or value not in choices:
            raise ValueError(
                f"{filename} {field}: Unknown {kind} {value!r}. "
                f"Expected a declared {kind}. Restore {value!r} or update the reference."
            )

    sockets = data.get("sockets", {})
    require(isinstance(sockets, dict), "sockets must be a dictionary")
    for name, s in sockets.items():
        valid_name(name, "socket")
        keys(s, "bone offset rotate", f"socket {name}")
        reference(s["bone"], bones, f"sockets.{name}.bone", "bone")
        vec(s["offset"], name + ".offset")
        vec(s["rotate"], name + ".rotate")
    volumes = data.get("volumes", {})
    require(isinstance(volumes, dict), "volumes must be a dictionary")
    clips = data["clips"]
    available = {ROOT, AIM, *sockets}
    for name, v in volumes.items():
        valid_name(name, "volume")
        require(
            isinstance(v, dict) and v.get("kind") in SHAPES, f"Unknown shape on {name}"
        )
        required = {"kind", "role", "socket"} | SHAPES[v["kind"]]
        optional = {"clip", "start", "end", "useAttackRadius"}
        require(
            required <= v.keys() <= required | optional,
            f"Invalid fields on volume {name}. Expected {sorted(required)}",
        )
        require(
            v["role"] in ("attack", "hurt", "weak", "projectile", "guide"),
            "Unknown role " + name,
        )
        reference(v["socket"], available, f"volumes.{name}.socket", "socket")
        if "size" in v:
            vec(v["size"], name + ".size")
            require(all(x > 0 for x in v["size"]), "Size must be positive")
        for field in ("radius", "length", "height"):
            if field in v:
                number(v[field], 0.01, 512, name + "." + field)
        if "history" in v:
            number(v["history"], 1, 80, name + ".history", integer=True)
            number(v["samples"], 1, 16, name + ".samples", integer=True)
        if "angle" in v:
            number(v["angle"], 0.1, 360, name + ".angle")
        if "useAttackRadius" in v:
            require(
                "radius" in v and type(v["useAttackRadius"]) is bool,
                "useAttackRadius requires a radius",
            )
        if v.keys() & {"clip", "start", "end"}:
            require(
                v.get("clip") in clips,
                "A timed volume requires a known clip on " + name,
            )
            length = clips[v["clip"]]["length"]
            number(v.get("start", 0), 0, length, name + ".start", integer=True)
            number(
                v.get("end", length),
                v.get("start", 0),
                length,
                name + ".end",
                integer=True,
            )
    require(isinstance(data.get("timelines", {}), dict), "timelines must be an object")
    for clip, events in normalized(data).items():
        require(clip in clips, "Unknown timeline " + clip)
        require(
            isinstance(events, list) and len(events) <= 4096,
            "Invalid event list on " + clip,
        )
        end = clips[clip]["length"]
        combat = []
        names = set()
        previous = 0
        for index, item in enumerate(events):
            required = {"id", "track", "action", "tick"}
            optional = {"socket", "volume", "payload"}
            require(
                isinstance(item, dict)
                and required <= item.keys() <= required | optional,
                "Bad event properties on " + clip,
            )
            name = item["id"]
            valid_name(name, "event")
            field = f"timelines.{clip}[{index}]"
            require(
                name not in names,
                f"{filename} {field}.id: Duplicate event {name}. Give each cue a unique ID in {clip}.",
            )
            names.add(name)
            number(item["tick"], previous, end, "tick on " + name, integer=True)
            previous = item["tick"]
            track = item["track"]
            require(track in LANES, "Unknown timeline track on " + name)
            valid_name(item["action"], "event action", r"[a-z0-9_][a-z0-9_.:/-]{0,119}")
            require(
                isinstance(item.get("payload", {}), dict),
                "Event payload must be an object",
            )
            if "socket" in item:
                reference(item["socket"], available, field + ".socket", "socket")
            if "volume" in item:
                reference(item["volume"], volumes, field + ".volume", "volume")
                vol = volumes.get(item["volume"])
                require(
                    vol.get("clip", clip) == clip,
                    f"{filename} {field}.volume expects {clip}, got {vol.get('clip')}. Use a volume from this clip.",
                )
                if track == "combat" and item["action"] == "damage":
                    require(vol["role"] == "attack", "Damage requires an attack volume")
                    require(
                        vol.get("start", 0) <= item["tick"] <= vol.get("end", end),
                        "Damage outside active window",
                    )
            if track == "combat":
                require(item["action"] in COMBAT, "Unknown combat event on " + name)
                combat.append(item)
        if combat or clip == data["attack"]["clip"]:
            require(
                tuple(e["action"] for e in combat) == COMBAT,
                f"{clip} requires exactly one ordered start, lock, warning, damage, knockback, end",
            )
            require(
                not clips[clip]["loop"]
                and combat[0]["tick"] == 0
                and combat[-1]["tick"] == end,
                "Combat timeline must span the entire non-looping clip",
            )
            hit = impact_tick(events)
            require(
                0 < hit < end and combat[2]["tick"] < hit,
                "Warning must precede the hit",
            )
            if clip == data["attack"]["clip"]:
                require(
                    hit == data["attack"]["hit"],
                    "Timeline damage tick must equal attack.hit",
                )
    return True


def schedule(data, clip, *, stage=1, hit=None, duration=None):
    require(clip in data["clips"], "Unknown clip " + clip)
    events = normalized(data).get(clip, [])
    length = data["clips"][clip]["length"]
    contact = impact_tick(events)
    require(stage in (1, 2), "Stage must be 1 or 2")
    if stage == 2:
        require(
            data.get("boss") and clip == data["attack"]["clip"],
            "No second stage for this clip",
        )
        stage_data = data["boss"]["rage"]
        if hit is None:
            hit = stage_data["hit"]
        if duration is None:
            duration = hit + stage_data["recovery"]
    if hit is not None or duration is not None:
        require(contact is not None, "Only combat clips can be retimed")
        hit = contact if hit is None else hit
        duration = length if duration is None else duration
        number(hit, 1, 1200, "hit", integer=True)
        number(duration, hit + 1, 2400, "duration", integer=True)
        for event in events:
            event["sourceTick"] = event["tick"]
            event["tick"] = event_tick(
                event["sourceTick"], contact, length, hit, duration
            )
    return {
        "clip": clip,
        "stage": stage,
        "length": duration if duration is not None else length,
        "hit": hit if hit is not None else contact,
        "poseLength": length,
        "poseHit": contact,
        "events": events,
    }
