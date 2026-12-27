"""Shared contract for the CLI, Python API, MCP and BattleStudio's offline checks.

The server validates types, reach, registry lookups and bounds against the active world.
Reject missing and misspelled fields before a request reaches the simulation.
"""

from __future__ import annotations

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
    "step": ("ticks", "until continuous inputs"),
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
    "settings": ("", "particles hud"),
    "list": ("", "type range"),
    "block": ("pos", "type properties"),
    "camera": (
        "",
        "mode pos look yaw pitch fov frames follow offset boxes paths rays hud",
    ),
    "photo": ("name", "frames frame observer timeoutFrames sync waitFor terrain"),
    "trace": ("", "name every stop captureEvents captureLimit"),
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
        "origin policy seed",
    ),
    "status": ("", ""),
    "inspect": (LAYOUT_KEY + " pos", ""),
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
    if missing := must - args.keys():
        raise ValueError(f"{op} missing {sorted(missing)}")
    if "*" not in allowed and (extra := args.keys() - allowed):
        raise ValueError(f"{op} unknown arguments {sorted(extra)}")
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
    if op == "camera":
        if "offset" in args and "follow" not in args:
            raise ValueError("offset requires follow")
        if args.get("mode", "free") != "free" and set(args) & {
            "pos",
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
    if op == "step" and "until" in args:
        names = args["until"]
        if (
            not isinstance(names, list)
            or not names
            or not all(isinstance(x, str) and x for x in names)
        ):
            raise ValueError("until needs a non-empty list of event names")
