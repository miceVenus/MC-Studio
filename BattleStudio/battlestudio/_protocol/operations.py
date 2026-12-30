"""Shared contract for the CLI, Python API, MCP and BattleStudio's offline checks.

The server validates types, reach, registry lookups and bounds against the active world.
Reject missing and misspelled fields before a request reaches the simulation.
"""

from __future__ import annotations

import math
import re
import sys

FIELDS = {
    "help": ("", ""),
    "dimension": ("", "action dimension pos yaw pitch anchor"),
    "teleport": ("pos", "yaw pitch anchor"),
    "control": ("action", "mode type count hand enabled target"),
    "observe": ("", "action after event limit"),
    "input": ("action", "key ticks button pos worldPos yaw pitch target requireHit"),
    "stimulus": ("action", "type pos text count volume progress visible"),
    "status": ("", ""),
    "checkpoint": ("", ""),
    "probe": ("", "target"),
    "profile_frames": ("subjects pos look","variant warmupMs durationMs"),
    "freeze": ("", ""),
    "resume": ("", ""),
    "reset": ("", "style"),
    "save": ("", ""),
    "stop": ("", ""),
    "step": ("ticks", "until continuous inputs speed mode tps timeout background scope"),
    "speed": ("action", "jobId"),
    "time": ("value", ""),
    "weather": ("rain", "thunder"),
    "spawn": ("id type pos", "yaw pitch ai checkSpace"),
    "player": ("id pos", "yaw pitch"),
    "attach": ("id uuid", "transient"),
    "move": ("id pos", "yaw pitch"),
    "modify": ("id", "ai gravity invulnerable velocity attribute value hp equipment"),
    "hurt": ("id amount", "source"),
    "remove": ("id", ""),
    "inspect": ("", "id"),
    "entity": ("", "id uuid type tag name range persistent saved limit client"),
    "settings": ("", "particles hud autoJump"),
    "list": ("", "type range"),
    "block": ("pos", "type properties"),
    "camera": (
        "",
        "mode pos worldPos look yaw pitch fov frames follow offset boxes paths rays hud",
    ),
    "photo": ("name", "frames frame observer timeoutFrames sync waitFor terrain"),
    "trace": ("", "name every stop captureEvents captureLimit"),
    "take_probe": ("action cast", "id kind fixture last wallAt wall moves variant warning fire reset stop fade enabled range"),
    "prop_timeline": ("plugin action", "pos worldPos"),
    "events": ("", "after limit event"),
    "plugin": ("plugin action", "*"),
    "act": ("id action", ""),
    "region": ("name action", ""),
    "grid": ("action", ""),
    "layout": ("action", ""),
    "paste": ("template pos", "markers revision templateSha256 markersSha256"),
}

ACTIONS = {
    "use": ("", ""),
    "release": ("", ""),
    "aim": ("target", ""),
    "attack": ("target", ""),
    "dig": ("pos", ""),
    "supply": ("type", "count"),
    "interact": ("", "pos face target offhand"),
    "stand": ("", "ticks"),
    "move": ("delta", "ticks"),
    "fly": ("delta", "ticks"),
    "glide": ("delta", "ticks"),
    "circle": ("target", "ticks speed"),
    "melee": ("target", "ticks speed"),
    "ranged": ("target", "ticks speed distance"),
}
REGIONS = {
    "capture": ("from to", ""),
    "restore": ("", ""),
    "paste": ("pos", "size sha256 revision markerSha256 structureId"),
}
GRIDS = {
    "start": ("dimension x0 z0 size", "seed expectedSeed policy step noiseY batch"),
    "status": ("", "jobId"),
    "cancel": ("jobId", ""),
    "capture": ("dimension origin size", "seed expectedSeed"),
}
LAYOUT_KEY = "session instanceId layoutSha256 revision"
LAYOUTS = {
    "begin": (
        "instanceId layoutSha256 revision markerSha256 dimension",
        "origin policy seed changes session",
    ),
    "check": ("session dimension seed cells", ""),
    "status": ("", ""),
    "inspect": (LAYOUT_KEY + " pos", ""),
    "fixture": (LAYOUT_KEY + " id worldPos", "yaw type"),
    **{k: (LAYOUT_KEY, "batch") for k in ("next", "retry", "reset")},
}
STUDIO = {
    "cast": ("id target", "force clip"),
    "tune": ("id", "hit recovery cooldown damage radius"),
    "switch": ("id target clip", ""),
    "cancel": ("id", ""),
    "probe": ("id", "clip tick socket volume"),
    "play": ("id clip", ""),
    "manual": ("id enabled", ""),
    "target": ("id target", ""),
    "observe": ("id", ""),
    "boss": ("id", ""),
    "placement": ("pos type", ""),
}


EXAMPLES = {
    "prop_timeline": {"plugin": "workshop", "action": "start", "pos": [0, 0, 0]},
    "weather": {"rain": False, "thunder": False},
    "block": {"pos": [0, 0, 0]},
    "photo": {"name": "arena", "frames": 1},
}
NOTES = {
    "prop_timeline": "Start with one block pos or absolute worldPos. Use read or stop for the last 64 events.",
    "weather": "Supply rain as a boolean, including when clearing the weather.",
    "block": "Read with pos only. Omit action. Supplying type writes a block.",
    "photo": "Read the PNG path from file. MCP lab_photo generates name automatically.",
}


def describe():
    def table(rows):
        return {
            k: {"required": req.split(), "optional": opt.split()}
            for k, (req, opt) in rows.items()
        }

    return {
        "protocol": 1,
        "units": {
            "time": "simulation ticks",
            "pos": "blocks relative to status.origin except travel",
            "world": "dimension.pos, teleport.pos, survey.pos and input.worldPos are absolute",
            "input": "at = server dispatch tick offset, hold.ticks = client ticks",
            "block": "integer [x,y,z] in [-22..22, -3..16, -22..22]",
        },
        "commands": table(FIELDS),
        "examples": EXAMPLES,
        "notes": NOTES,
        "speed": {
            "modes": ["normal", "rate", "sprint", "slow"],
            "scope": "server",
            "units": "speed is a multiple of 20 TPS or max, timeout is wall seconds",
            "actions": ["status", "cancel"],
            "conditions": sorted(STEP_FIELDS),
            "eventFilters": ["event", "type", "actor", "uuid", "dimension", "data"],
            "conditionPosition": "absolute block coordinates in the current dimension",
            "background": True,
            "clientSynchronized": False,
            "maxTicks": 2_400_000,
        },
        "act": table(ACTIONS),
        "region": table(REGIONS),
        "plugin.entitystudio": table(STUDIO),
        "grid": table(GRIDS),
        "layout": table(LAYOUTS),
    }


def check_fields(op, args):
    if op not in FIELDS:
        raise ValueError("Unknown operation " + str(op))
    required, optional = FIELDS[op]
    must = set(required.split())
    allowed = set(optional.split()) | must
    family = None
    if op == "act":
        family = ACTIONS
    if op == "region":
        family = REGIONS
    if op == "grid":
        family = GRIDS
    if op == "layout":
        family = LAYOUTS
    if op == "plugin" and args.get("plugin") == "entitystudio":
        family = STUDIO
        allowed.discard("*")
    if family is not None:
        sub = args.get("action")
        if sub not in family:
            raise ValueError(f"Unknown {op} action {sub!r}")
        more, options = family[sub]
        must.update(more.split())
        allowed.update(must)
        allowed.update(options.split())
    missing = must - args.keys()
    extra = args.keys() - allowed if "*" not in allowed else set()
    if missing or extra:
        details = []
        if missing:
            details.append(f"missing {sorted(missing)}")
        if extra:
            details.append(f"unknown arguments {sorted(extra)}")
        details.append("allowed " + str(sorted(allowed)))
        if op in EXAMPLES:
            import json

            details.extend((NOTES[op].rstrip("."), "Example " + json.dumps(EXAMPLES[op])))
        raise ValueError(op + " " + ". ".join(details))
    if (
        op == "act"
        and args["action"] == "interact"
        and (
            ("pos" in args) == ("target" in args)
            or ("pos" in args and "offhand" in args)
            or ("face" in args and "target" in args)
        )
    ):
        raise ValueError(
            "interact expects a block pos (face) or entity target (offhand)"
        )
    if op == "take_probe":
        action = args["action"]
        if action not in ("arm", "status", "toggle", "stop"):
            raise ValueError("take_probe expects arm, status, toggle or stop")
        if not isinstance(args["cast"], str) or not re.fullmatch("[a-zA-Z0-9_][a-zA-Z0-9_-]{0,47}", args["cast"]):
            raise ValueError("Expected a short cast id")
        if action == "arm":
            if not args.get("id") or args.get("kind") not in ("combat", "material", "performance"):
                raise ValueError("take_probe arm needs id and kind")
            if type(args.get("fixture", False)) is not bool:
                raise ValueError("fixture must be boolean")
        elif action == "toggle":
            if args.keys() != {"action", "cast", "enabled"} or type(args["enabled"]) is not bool:
                raise ValueError("toggle needs only a cast and enabled boolean")
        elif len(args) != 2:
            raise ValueError("take_probe status and stop need only a cast")
    if op == "prop_timeline":
        action = args["action"]
        if action not in ("start", "read", "stop"):
            raise ValueError("Use start, read or stop")
        coords = args.keys() & {"pos", "worldPos"}
        if len(coords) != int(action == "start"):
            raise ValueError("Only start takes exactly one of pos or worldPos")
        if coords:
            key = coords.pop()
            pos = args[key]
            limit = 22 if key == "pos" else 30_000_000
            if not isinstance(pos, list) or len(pos) != 3 or not all(type(n) is int and abs(n) <= limit for n in pos):
                raise ValueError("Expected three integer block coordinates within range")
            if key == "pos" and not -3 <= pos[1] <= 16:
                raise ValueError("Use arena y within -3..16 or absolute worldPos")
        if not isinstance(args["plugin"], str) or not re.fullmatch("[a-z][a-z0-9_]{1,63}", args["plugin"]):
            raise ValueError("Use the namespace of the instrumented mod")
    if op == "modify" and (len(args) < 2 or ("attribute" in args) != ("value" in args)):
        raise ValueError("modify needs a change. Use attribute and value together")
    if op in ("dimension", "teleport"):
        if (
            op == "dimension"
            and args.get("action", "list") == "enter"
            and not args.get("dimension")
        ):
            raise ValueError("dimension enter needs a dimension")
        if "pos" in args and (
            not isinstance(args["pos"], list) or len(args["pos"]) != 3
        ):
            raise ValueError("Expected world position [x, y, z]")
    if op == "input":
        if args["action"] not in (
            "aim",
            "press",
            "release",
            "hold",
            "clear",
            "click",
            "keys",
            "crosshair",
        ):
            raise ValueError("Unknown input action")
        if "ticks" in args and (
            type(args["ticks"]) is not int or not 1 <= args["ticks"] <= 1200
        ):
            raise ValueError("Input ticks must be an integer in [1,1200]")
        if len(set(args) & {"pos", "worldPos", "target"}) > 1:
            raise ValueError("Choose one target")
        if args["action"] in {"press", "release", "hold"} and not args.get("key"):
            raise ValueError("Missing key")
        if args["action"] == "hold" and "ticks" not in args:
            raise ValueError("Specify hold ticks")
        if "ticks" in args and args["action"] not in {"click", "hold"}:
            raise ValueError("Use hold for timed input")
    if op == "trace":
        if args.get("stop") is True:
            if len(args) > 1:
                raise ValueError("trace stop takes no other fields")
        elif "name" not in args:
            raise ValueError("A trace needs a new name")
    if op == "settings" and "autoJump" in args and type(args["autoJump"]) is not bool:
        raise ValueError("autoJump must be a boolean")
    if op == "camera":
        if "worldPos" in args and set(args) & {"pos", "look", "follow"}:
            raise ValueError("Use worldPos with yaw and pitch only")
        if "offset" in args and "follow" not in args:
            raise ValueError("offset requires follow")
        if args.get("mode", "free") != "free" and set(args) & {
            "pos",
            "worldPos",
            "offset",
            "look",
            "yaw",
            "pitch",
        }:
            raise ValueError("Use free camera for manual positions")
    if op == "block" and "properties" in args and "type" not in args:
        raise ValueError("properties require type")
    if (
        op == "step"
        and "continuous" in args
        and not isinstance(args["continuous"], bool)
    ):
        raise ValueError("continuous must be boolean")
    if op == "step":
        check_step(args)
    if op == "step" and "inputs" in args:
        if not args.get("continuous"):
            raise ValueError("Scheduled inputs require continuous=true")
        if not isinstance(args["inputs"], list) or not all(
            isinstance(item, dict) for item in args["inputs"]
        ):
            raise ValueError("Expected a list of scheduled inputs")
        offsets = set()
        for item in args["inputs"]:
            tick = item.get("at")
            if (
                type(tick) is not int
                or tick in offsets
                or not 0 <= tick < args["ticks"]
            ):
                raise ValueError("Invalid or duplicate input offset")
            offsets.add(tick)
            check_fields("input", {k: v for k, v in item.items() if k != "at"})
    if op == "speed":
        if args["action"] not in ("status", "cancel"):
            raise ValueError("Expected speed status or cancel")
        if "jobId" in args and not (
            isinstance(args["jobId"], str) and re.fullmatch("[0-9a-f]{32}", args["jobId"])
        ):
            raise ValueError("Invalid step job ID")


NUMERIC_FIELDS = {"tick", "gameTime", "dayTime", "elapsedTicks", "health", "healthRatio", "entityCount"}
STEP_FIELDS = NUMERIC_FIELDS | {"block", "weather", "alive"}
SPEED_FIELDS = {"speed", "mode", "tps", "timeout"}


def _number(value):
    return (type(value) is float and math.isfinite(value)) or (
        type(value) is int and abs(value) <= sys.float_info.max
    )


def _target(row):
    if isinstance(row, str):
        row = {"event": row}
    if not isinstance(row, dict):
        raise ValueError("Expected an event name or step condition")
    for key in ("type", "dimension"):
        if key in row and not re.fullmatch("[a-z0-9_.-]+:[a-z0-9_./-]+", str(row[key])):
            raise ValueError("Expected a namespaced " + key)
    if "actor" in row and not (
        isinstance(row["actor"], str) and re.fullmatch("[a-zA-Z0-9_][a-zA-Z0-9_-]{0,47}", row["actor"])
    ):
        raise ValueError("Invalid actor name")
    if "uuid" in row and not re.fullmatch("[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", str(row["uuid"])):
        raise ValueError("Expected a lowercase entity UUID")
    if "event" in row:
        if (
            not isinstance(row["event"], str)
            or not re.fullmatch("[A-Za-z0-9_.-]{1,80}", row["event"])
            or set(row) - {"event", "actor", "type", "dimension", "uuid", "data"}
            or not isinstance(row.get("data", {}), dict)
        ):
            raise ValueError("Invalid step event filter")
        return
    field = row.get("field")
    value = row.get("value")
    if not isinstance(field, str) or field not in STEP_FIELDS:
        raise ValueError("Unknown step condition field")
    allowed = {"field", "value", "compare", "dimension"}
    compares = {"eq", "ne"}
    if field in NUMERIC_FIELDS:
        compares.update(("ge", "le", "gt", "lt"))
        if not _number(value):
            raise ValueError("Expected a finite numeric condition")
    if field in ("health", "healthRatio", "alive"):
        allowed.update(("actor", "uuid"))
        if ("actor" in row) == ("uuid" in row) or (field == "alive" and type(value) is not bool):
            raise ValueError("Choose one actor or UUID and a compatible value")
    if field == "weather" and value not in ("rain", "thunder", "clear"):
        raise ValueError("Expected rain, thunder or clear")
    if field == "entityCount":
        allowed.add("type")
        if "type" not in row:
            raise ValueError("entityCount requires a type")
    if field == "block":
        allowed.add("pos")
        p = row.get("pos")
        if not (
            isinstance(p, list)
            and len(p) == 3
            and all(type(n) is int and abs(n) <= 30_000_000 for n in p)
            and isinstance(value, str)
            and value
        ):
            raise ValueError("Expected integer world pos and block state value")
    compare = row.get("compare", "eq")
    if set(row) - allowed or not isinstance(compare, str) or compare not in compares:
        raise ValueError("Invalid step condition arguments or comparison")


def check_step(args):
    managed = bool(SPEED_FIELDS & args.keys() or args.get("background"))
    limit = 2_400_000 if managed else 36_000
    if type(args["ticks"]) is not int or not 1 <= args["ticks"] <= limit:
        raise ValueError(f"step ticks must be in 1..{limit}")
    if type(args.get("background", False)) is not bool or args.get("scope", "server") != "server":
        raise ValueError("Expected a boolean background and scope=server")
    if managed and (args.get("continuous") or "inputs" in args):
        raise ValueError("Time control is server-only. Use ordinary continuous steps for client input")
    if "timeout" in args and not (_number(args["timeout"]) and 0.001 <= args["timeout"] <= 10_000_000):
        raise ValueError("Expected a wall timeout in seconds from 0.001 to 10000000")
    if "speed" in args and ("mode" in args or "tps" in args):
        raise ValueError("Choose speed or mode/tps")
    speed = args.get("speed", args.get("mode", "rate" if "tps" in args else "normal"))
    if "speed" in args and _number(speed):
        if not 0.05 <= speed <= 500:
            raise ValueError("speed must be 0.05..500 times normal")
    elif speed in ("rate", "slow"):
        rate = args.get("tps", 5 if speed == "slow" else None)
        if not _number(rate) or not 1 <= rate <= 10_000 or (speed == "slow" and rate >= 20):
            raise ValueError("Expected 1..10000 TPS, below 20 for slow")
    elif speed not in ("normal", "sprint", "max") or "tps" in args:
        raise ValueError("Expected speed=max, a multiplier, or mode=normal, rate, slow or sprint")
    if "until" in args:
        raw = args["until"]
        rows = raw if isinstance(raw, list) else [raw]
        if not 1 <= len(rows) <= 64:
            raise ValueError("Expected 1..64 step conditions")
        for row in rows:
            _target(row)


def step_timeout(args):
    """Keep the transport alive through the server deadline and cleanup."""
    if "timeout" in args:
        return args["timeout"] + 10
    speed = args.get("speed")
    tps = 20 * speed if _number(speed) else args.get("tps", 5 if args.get("mode", speed) == "slow" else 20)
    return max(30, 5 + args["ticks"] * 2.2 / min(20, tps)) + 10
