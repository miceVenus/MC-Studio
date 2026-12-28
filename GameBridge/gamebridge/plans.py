"""Protocol 1 offline validation shared with BattleStudio. No client or game imports."""

from __future__ import annotations

import json
import math
import operator
import re
from pathlib import Path

from .operations import check_fields

OPS = {
    "eq": operator.eq,
    "ne": operator.ne,
    "gt": operator.gt,
    "lt": operator.lt,
    "ge": operator.ge,
    "le": operator.le,
    "contains": operator.contains,
}
READS = {
    "entity",
    "observe",
    "inspect",
    "status",
    "list",
    "control",
    "block",
    "settings",
}
DIRECT = {
    "spawn",
    "player",
    "act",
    "move",
    "modify",
    "block",
    "hurt",
    "remove",
    "attach",
    "plugin",
    "time",
    "weather",
    "camera",
    "settings",
    "stimulus",
    "step",
    "control",
    "input",
    "observe",
    "inspect",
    "status",
    "list",
    "entity",
}
SPECIAL = {
    "accelerate",
    "act_until",
    "dimension",
    "teleport",
    "equip",
    "interact",
    "attack",
    "wait",
    "until",
    "assert",
    "screenshot",
    "survey",
    "save",
    "reload",
    "arena",
    "bind",
    "mark",
    "parallel",
    "key",
    "aim",
    "jump",
    "release",
    "snapshot",
    "cursor",
    "events",
}
LABEL = re.compile(r"[a-zA-Z0-9_-]{1,48}")
ID = re.compile(r"[a-z0-9_.-]+:[a-z0-9_./-]+")


def need(test, message):
    if not test:
        raise ValueError(message)


def load_plan(path):
    return validate(load_document(path))


def load_document(path):
    import yaml

    class Loader(yaml.SafeLoader):
        def compose_node(self, parent, index):
            if self.check_event(yaml.AliasEvent):
                raise ValueError("YAML aliases are not supported")
            return super().compose_node(parent, index)

        def construct_mapping(self, node, deep=False):
            result = {}
            for key, value in node.value:
                k = self.construct_object(key, deep=deep)
                need(
                    isinstance(k, str) and k not in result,
                    f"Line {key.start_mark.line + 1}: duplicate or invalid key {k!r}",
                )
                result[k] = self.construct_object(value, deep=deep)
            return result

    # Treat on/off as names (not YAML 1.1 boolean values), e.g. hand: off.
    Loader.yaml_implicit_resolvers = {
        k: [entry for entry in v if not entry[0].endswith(":bool")]
        for k, v in Loader.yaml_implicit_resolvers.items()
    }
    Loader.add_implicit_resolver(
        "tag:yaml.org,2002:bool",
        re.compile(r"^(?:true|false)$", re.IGNORECASE),
        list("tTfF"),
    )
    raw = Path(path).read_bytes()
    need(len(raw) <= 1048576, "Plan exceeds 1 MiB")
    try:
        plan = yaml.load(raw.decode("utf-8-sig"), Loader=Loader)
    except (yaml.YAMLError, RecursionError) as exc:
        raise ValueError(f"Invalid experiment file {path}: {exc}") from exc
    return plan


def valid_pos(p):
    return (
        isinstance(p, list)
        and len(p) == 3
        and all(type(n) in (int, float) and -30000000 < n < 30000000 for n in p)
    )


def step_options(action, options):
    args = dict(options)
    if action == "accelerate" and not {"speed", "tps", "mode"} & args.keys():
        args["speed"] = "max"
    return args


def validate(plan):
    need(
        isinstance(plan, dict)
        and not set(plan)
        - {
            "dimension",
            "mode",
            "targets",
            "steps",
            "name",
            "hud",
            "format",
            "description",
            "seed",
            "audio",
            "particles",
        },
        "Invalid experiment fields",
    )
    need(
        plan.get("format", "gamebridge.experiment/1") == "gamebridge.experiment/1",
        "Unknown experiment format",
    )
    need(ID.fullmatch(str(plan.get("dimension"))), "Use a namespaced dimension ID")
    need(
        isinstance(plan.get("steps"), list) and 1 <= len(plan["steps"]) <= 4096,
        "Expected 1..4096 steps",
    )
    need(
        plan.get("mode", "survival")
        in ("survival", "creative", "adventure", "spectator"),
        "Invalid player mode",
    )
    need(plan.get("audio", "muted") in ("muted", "virtual"), "Invalid audio")
    need(
        isinstance(plan.get("targets", {}), dict),
        "targets must map an alias to a selector",
    )
    for name, selector in plan.get("targets", {}).items():
        need(
            isinstance(name, str) and LABEL.fullmatch(name) and name != "observer",
            f"Invalid alias {name}",
        )
        need(isinstance(selector, (dict, str)), f"Invalid selector {name}")
        if isinstance(selector, dict):
            check_fields("entity", selector)
        else:
            need(ID.fullmatch(selector), f"Invalid entity type for {name}")
    need(type(plan.get("hud", True)) is bool, "hud must be true or false")
    need(
        plan.get("particles", "all") in ("all", "decreased", "minimal"),
        "Invalid particle setting",
    )
    if "seed" in plan:
        need(
            type(plan["seed"]) is int and -(1 << 63) <= plan["seed"] < 1 << 63,
            "Invalid world seed",
        )
    used = set()
    for i, step in enumerate(plan["steps"]):
        prefix = f"steps[{i}]"
        need(
            isinstance(step, dict) and len(step) == 1, f"{prefix} needs a single action"
        )
        k, v = next(iter(step.items()))
        need(k in DIRECT | SPECIAL, f"{prefix}: unknown action {k}")
        if k in ("step", "accelerate"):
            need(isinstance(v, dict), f"{prefix}.{k} needs an object")
            need(not v.get("background"), f"{prefix} needs a synchronous step")
            check_fields("step", step_options(k, v))
        elif k in DIRECT:
            need(isinstance(v, dict), f"{prefix}.{k} needs an object")
            check_fields(k, v)
        if k == "act_until":
            check_action(v)
        if k == "equip":
            item = v if isinstance(v, dict) else {"type": v}
            need(
                isinstance(item.get("type"), str)
                and ID.fullmatch(item["type"])
                and set(item) <= {"type", "hand", "count"}
                and item.get("hand", "main") in ("main", "off")
                and type(item.get("count", 1)) is int
                and 0 <= item.get("count", 1) <= 99,
                prefix + " invalid equipment",
            )
        if k in {"interact", "attack", "aim"}:
            args = v if isinstance(v, dict) else {"target": v}
            need(
                "action" not in args
                and "button" not in args
                and ("target" not in args or isinstance(args["target"], str)),
                prefix + " invalid input target",
            )
            check_fields("input", {"action": "aim" if k == "aim" else "click", **args})
        if k == "key":
            need(isinstance(v, (str, dict)), prefix + " invalid key")
            check_fields(
                "input", v if isinstance(v, dict) else {"action": "press", "key": v}
            )
        if k == "release":
            need(isinstance(v, str) and v, prefix + " invalid key")
        if k == "jump":
            need(
                v is True or type(v) is int and 1 <= v <= 1200,
                prefix + " invalid jump duration",
            )
        if k in {"save", "reload", "snapshot"}:
            need(v is True, prefix + " requires true")
        if k == "events":
            need(
                isinstance(v, dict)
                and set(v) <= {"event", "actor", "since", "where", "limit"}
                and isinstance(v.get("where", {}), dict)
                and type(v.get("limit", 16)) is int
                and 1 <= v.get("limit", 16) <= 512,
                prefix + " invalid event query",
            )
        if k in {"bind", "mark", "cursor"}:
            need(
                isinstance(v, str) and LABEL.fullmatch(v), prefix + " expected a label"
            )
        if k == "arena":
            need(v in ("flat", "reef"), prefix + " use flat or reef")
        if k in {"teleport", "dimension"}:
            need(
                isinstance(v, (str, dict) if k == "dimension" else (list, dict)),
                prefix + " invalid destination",
            )
            if isinstance(v, dict):
                need("action" not in v, prefix + " unexpected destination action")
                check_fields(k, v)
            if k == "dimension":
                need(
                    ID.fullmatch(str(v if isinstance(v, str) else v.get("dimension"))),
                    prefix + " invalid dimension",
                )
            if k == "teleport" or isinstance(v, dict) and "pos" in v:
                need(
                    valid_pos(v.get("pos") if isinstance(v, dict) else v),
                    prefix + " invalid world coordinates",
                )
        if k == "assert":
            need(isinstance(v, dict) and v, prefix + " empty assertion")
        if k == "wait":
            need(
                type(v) is int and 1 <= v <= 36000, prefix + " wait must be in 1..36000"
            )
        if k == "until":
            need(
                isinstance(v, dict)
                and "field" in v
                and set(v)
                <= {"field", "op", "args", "value", "timeout", "interval", "compare"},
                f"{prefix} invalid wait query",
            )
            validate_wait(
                v.get("op", "observe"),
                v.get("args", {}),
                v.get("compare", "eq"),
                v.get("timeout", 200),
                v.get("interval", 1),
            )
            check_fields(v.get("op", "observe"), v.get("args", {}))
        if k == "parallel":
            need(
                isinstance(v, list) and v and all(isinstance(a, dict) for a in v),
                prefix + " expected actor inputs",
            )
            for a in v:
                check_fields("act", a)
        if k == "survey":
            need(
                isinstance(v, list) and 0 < len(v) <= 256,
                prefix + " expected 1..256 views",
            )
            for view in v:
                need(
                    isinstance(view, dict)
                    and valid_pos(view.get("pos"))
                    and set(view)
                    <= {
                        "pos",
                        "name",
                        "yaw",
                        "pitch",
                        "fov",
                        "frames",
                        "wait",
                        "hud",
                        "terrain",
                    },
                    prefix + " invalid view",
                )
                terrain = view.get("terrain", {})
                need(
                    isinstance(terrain, dict)
                    and set(terrain) <= {"radius", "minSections", "stableFrames"},
                    prefix + " invalid terrain requirements",
                )
                for attr, lo, hi in (
                    ("radius", 0, 4),
                    ("minSections", 0, 4096),
                    ("stableFrames", 1, 120),
                ):
                    need(
                        type(terrain.get(attr, lo)) is int
                        and lo <= terrain.get(attr, lo) <= hi,
                        prefix + " invalid " + attr,
                    )
        if k in {"survey", "screenshot"}:
            for n in [v] if k == "screenshot" else [item.get("name") for item in v]:
                need(
                    isinstance(n, str)
                    and LABEL.fullmatch(n)
                    and n.casefold() not in used,
                    f"{prefix} invalid or duplicate image {n}",
                )
                used.add(n.casefold())
    json.dumps(plan, allow_nan=False)
    return plan


def field(data, path):
    for key in path.split(".") if isinstance(path, str) else path:
        if isinstance(data, list):
            data = data[int(key)]
        else:
            data = data[key]
    return data


def validate_wait(op, args, compare, timeout, interval):
    need(isinstance(args, dict), "Expected query parameters")
    need(op in READS and compare in OPS, "Use a read-only query and valid comparison")
    if op in ("control", "observe", "block", "settings"):
        need(
            (op == "control" and args == {"action": "state"})
            or (
                op == "observe"
                and args.get("action", "snapshot") in ("snapshot", "events")
            )
            or (op == "block" and "type" not in args)
            or (op == "settings" and not args),
            "Wait query would change state",
        )
    need(
        type(timeout) is type(interval) is int
        and 0 <= timeout <= 36000
        and 1 <= interval <= 36000,
        "Invalid interval or timeout",
    )


def check_action(spec):
    need(
        isinstance(spec, dict)
        and "until" in spec
        and set(spec)
        <= {
            "keys",
            "attackEvery",
            "target",
            "aim",
            "until",
            "ticks",
            "interval",
            "stable",
            "seconds",
            "stuck",
            "yaw",
            "pitch",
        },
        "act_until requires until and optional keys, target, aim, yaw, pitch, ticks, interval, stable, seconds or stuck",
    )
    keys = spec.get("keys", [])
    need(
        isinstance(keys, list)
        and len(keys) <= 12
        and all(isinstance(k, str) and k for k in keys)
        and len(set(keys)) == len(keys),
        "Expected distinct client keys",
    )
    for key, limit in (
        ("ticks", 36000),
        ("attackEvery", 1200),
        ("stable", 36000),
        ("interval", 40),
        ("stuck", 36000),
        ("seconds", 7200),
    ):
        n = spec.get(key, 1)
        need(type(n) is int and 0 < n <= limit, f"Invalid {key}")
    if "attackEvery" in spec:
        need(
            "attack" in keys or "key.attack" in keys,
            "attackEvery requires the attack key",
        )
    for key, limit in (("yaw", 360), ("pitch", 90)):
        n = spec.get(key, 0)
        need(type(n) in (int, float) and -limit <= n <= limit, f"Invalid {key}")
    if "target" in spec:
        need(
            isinstance(spec["target"], str) and LABEL.fullmatch(spec["target"]),
            "Expected attached target name",
        )
    need(
        type(spec.get("aim", False)) is bool
        and (
            not spec.get("aim")
            or "target" in spec
            and "yaw" not in spec
            and "pitch" not in spec
        ),
        "aim requires target without fixed yaw or pitch",
    )

    def check(c, depth):
        need(depth < 10 and isinstance(c, dict) and c, "Expected a nonempty condition")
        for k, v in c.items():
            if k in ("all", "any"):
                need(
                    isinstance(v, list) and 0 < len(v) <= 32, "Expected condition list"
                )
                for child in v:
                    check(child, depth + 1)
            elif k == "not":
                check(v, depth + 1)
            elif k == "region":
                need(
                    isinstance(v, list)
                    and len(v) == 2
                    and all(valid_pos(p) for p in v)
                    and all(a <= b for a, b in zip(*v)),
                    "Expected [minXYZ,maxXYZ] in world space",
                )
            elif k in ("dimension", "vehicle"):
                need(isinstance(v, str) and ID.fullmatch(v), "Expected namespaced ID")
            elif k in ("y_lte", "y_gte"):
                need(
                    type(v) in (int, float) and math.isfinite(v),
                    "Expected finite height",
                )
            elif k in ("grounded", "mounted", "ready", "target_dead"):
                need(
                    type(v) is bool and (k != "target_dead" or "target" in spec),
                    "Expected boolean and a target for target_dead",
                )
            else:
                raise ValueError(f"Unknown condition {k}")

    check(spec["until"], 0)
