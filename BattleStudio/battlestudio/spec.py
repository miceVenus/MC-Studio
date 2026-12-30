"""Strict, data-only regression suites. Assertions cannot execute Python or shell code."""

from __future__ import annotations

import json
import math
import re
from pathlib import Path

OPS = {
    "input",
    "control",
    "observe",
    "settings",
    "entity",
    "stimulus",
    "player",
    "act",
    "spawn",
    "move",
    "modify",
    "hurt",
    "remove",
    "attach",
    "block",
    "time",
    "weather",
    "region",
    "plugin",
    "status",
    "list",
    "inspect",
    "camera",
    "check",
    "paste",
    "step",
    "save",
}
COMPARISONS = {"eq", "ge", "gt", "le", "lt", "near", "contains"}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def label(name):
    require(
        isinstance(name, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,47}", name),
        "Bad label " + str(name),
    )
    return name


def integer(n, low, high):
    require(
        type(n) is int and low <= n <= high,
        f"Expected integer in [{low}, {high}], got {n!r}",
    )


def unique(pairs):
    data = {}
    for key, value in pairs:
        require(key not in data, "Duplicate key " + key)
        data[key] = value
    return data


def load(path):
    return json.loads(Path(path).read_bytes(), object_pairs_hook=unique)


def local(base, name):
    path = (base / name).resolve()
    require(
        path.is_relative_to(base.resolve()) and path.is_file(),
        "Missing or non-local fixture " + name,
    )
    return path


SETUP_HINT = (
    'Use suite "fixtures": {"arena": []} and case "setup": ["arena"]. '
    "Each case resets automatically. Omit reset."
)


def validate_step(step, root, ticks=None):
    require(isinstance(step, dict), "Expected step object")
    op = step.get("op")
    require(op != "reset", SETUP_HINT)
    require(op in OPS, "Unsupported operation " + str(op))
    if ticks is not None:
        integer(step.get("at"), 0, ticks)
        require(op != "step", "Timeline already controls stepping")
    else:
        require("at" not in step, "Setup steps have no tick")
    if "as" in step:
        label(step["as"])
    if op == "paste":
        local(root, step["template"])
        if "markers" in step:
            local(root, step["markers"])
    if op == "region":
        require(step.get("action") in ("capture", "restore"), "Use paste for templates")
    if op == "step":
        integer(step["ticks"], 1, 36000)
    if op == "check":
        validate_check(step["expect"])
    else:
        from ._protocol.operations import check_fields

        check_fields(op, {k: v for k, v in step.items() if k not in ("op", "as", "at")})


def validate_check(check):
    require(isinstance(check, dict), "Invalid check")
    if "event" in check:
        fields = {
            "event",
            "actor",
            "at",
            "where",
            "count",
            "minimum",
            "maximum",
            "note",
        }
        require(
            isinstance(check["event"], str) and isinstance(check.get("where", {}), dict),
            "Bad event check",
        )
        for key in ("count", "minimum", "maximum", "at"):
            if key in check:
                integer(check[key], 0, 1_000_000)
        require(
            "count" not in check or not ({"minimum", "maximum"} & check.keys()),
            "Ambiguous event count",
        )
    elif "sync" in check:
        fields = {"sync", "ticks", "note"}
        require(
            isinstance(check.get("ticks"), list) and check["ticks"],
            "Sync needs at least one frame",
        )
        for t in check["ticks"]:
            integer(t, 0, 36000)
    else:
        fields = {"path", "note"} | COMPARISONS
        require(
            isinstance(check.get("path"), str) and len(check.keys() & COMPARISONS) == 1,
            "Expected a path and one comparison",
        )
        if "near" in check:
            target, tolerance = check["near"]
            require(
                math.isfinite(target) and math.isfinite(tolerance) and tolerance >= 0,
                "Invalid near comparison",
            )
    require(not (check.keys() - fields), "Unknown check keys " + str(check.keys() - fields))


def expand(path):
    path = Path(path).resolve()
    suite = load(path)
    require(isinstance(suite, dict), "Expected a JSON suite object")
    if "barrage" in suite:
        from .barrage import Plan

        return Plan(suite).suite
    fields = {"format", "id", "title", "fixtures", "cases", "camera"}
    if unknown := set(suite) - fields:
        raise ValueError(f"Unknown suite fields {sorted(unknown)}. {SETUP_HINT}")
    require({"format", "id", "cases"} <= suite.keys(), "Expected suite format, id and cases")
    require(suite["format"] == "battlestudio/1", "Expected battlestudio/1")
    label(suite["id"])
    require(isinstance(suite["cases"], list) and suite["cases"], "Empty suite")
    fixtures = suite.get("fixtures", {})
    require(isinstance(fixtures, dict), SETUP_HINT)
    for key, items in fixtures.items():
        require(isinstance(items, list), SETUP_HINT)
        label(key)
        for step in items:
            validate_step(step, path.parent)
    seen = set()
    for case in suite["cases"]:
        require(
            isinstance(case, dict) and {"id", "title", "ticks"} <= case.keys(),
            "Expected case id, title and ticks",
        )
        ident = label(case["id"])
        require(ident not in seen, "Duplicate case " + ident)
        seen.add(ident)
        allowed = {
            "id",
            "title",
            "style",
            "setup",
            "ticks",
            "timeline",
            "frames",
            "camera",
            "expect",
            "every",
            "capture",
            "presentation",
        }
        if unknown := set(case) - allowed:
            raise ValueError(f"Unknown case fields in {ident} {sorted(unknown)}. {SETUP_HINT}")
        require(isinstance(case.get("setup", []), list), SETUP_HINT)
        integer(case["ticks"], 0, 36000)
        integer(case.get("every", 1), 0, 200)
        require(isinstance(case["title"], str) and case["title"], "Missing case title")
        setup = []
        for step in case.get("setup", []):
            if isinstance(step, str):
                require(step in fixtures, "Unknown fixture " + step)
                setup.extend(fixtures[step])
            else:
                validate_step(step, path.parent)
                setup.append(step)
        case["setup"] = setup
        aliases = set()
        for action in case.get("timeline", []):
            validate_step(action, path.parent, case["ticks"])
        for action in setup + case.get("timeline", []):
            if "as" in action:
                name = action["as"]
                require(name not in aliases, "Repeated result name " + name)
                aliases.add(name)
        frames = case.get("frames", [])
        for t in frames:
            integer(t, 0, case["ticks"])
        cap = case.get("capture", {})
        validate_presentation(case.get("presentation", {}), case["ticks"])
        if case.get("presentation", {}).get("timing") == "network":
            require(
                case["ticks"] > 0 and all(s["at"] == 0 for s in case.get("timeline", [])),
                "Continuous observation requires a positive duration and all inputs at tick 0",
            )
            require(
                not cap and not case["presentation"].get("replay") and set(frames) <= {case["ticks"]},
                "Use first-submission capture and a final frame in continuous mode. Intermediate capture would pause the server.",
            )
        require(
            isinstance(cap, dict) and set(cap) <= {"interval", "events", "views", "limit"},
            "Invalid capture settings",
        )
        if "interval" in cap:
            integer(cap["interval"], 1, 36000)
        if "limit" in cap:
            integer(cap["limit"], 1, 600)
        require(
            isinstance(cap.get("events", []), list)
            and all(isinstance(e, str) and e for e in cap.get("events", [])),
            "Expected event names",
        )
        if "views" in cap:
            require(
                case.get("camera", suite.get("camera")),
                "Multi-view capture needs a default camera",
            )
            for name, view in cap["views"].items():
                label(name)
                require(
                    len(name) <= 18 and isinstance(view, dict),
                    "Expected short named cameras",
                )
        require(
            isinstance(case.get("expect"), list) and case["expect"],
            "Case needs explicit assertions in expect: " + ident,
        )
        for check in case["expect"]:
            validate_check(check)
            if "sync" in check:
                require(set(check["ticks"]) <= set(frames), "Missing sync capture tick")
    return suite


def validate_presentation(doc, ticks):
    require(
        isinstance(doc, dict)
        and set(doc)
        <= {
            "plugin",
            "timing",
            "positionToleranceBlocks",
            "serverToleranceTicks",
            "clientToleranceTicks",
            "captureLimit",
            "fullCast",
            "requireStop",
            "replay",
            "expectNoAttack",
        },
        "Unknown presentation fields",
    )
    if "plugin" in doc:
        label(doc["plugin"])
    require(
        doc.get("timing", "frozen") in ("frozen", "network"),
        "Unknown observation timing",
    )
    for key in ("fullCast", "requireStop", "expectNoAttack"):
        require(key not in doc or type(doc[key]) is bool, key + " must be boolean")
    for key in (
        "serverToleranceTicks",
        "clientToleranceTicks",
        "positionToleranceBlocks",
    ):
        if key in doc:
            require(
                type(doc[key]) in (int, float) and math.isfinite(doc[key]) and doc[key] >= 0,
                "Bad " + key,
            )
    if "captureLimit" in doc:
        integer(doc["captureLimit"], 1, 180)
    if "replay" in doc:
        r = doc["replay"]
        require(
            isinstance(r, dict) and set(r) == {"at", "actor", "cast", "clip", "cueId"},
            "Presentation replay requires at, actor, cast, clip, cueId",
        )
        integer(r["at"], 0, ticks)
        integer(r["cast"], 1, 2147483647)
        for key in ("actor", "clip", "cueId"):
            label(r[key])


def field(obj, path):
    for k in path.split("."):
        obj = obj[int(k)] if isinstance(obj, list) else obj[k]
    return obj


def resolve(value, context):
    if isinstance(value, str) and value.startswith("$"):
        return field(context, value[1:])
    if isinstance(value, dict):
        if set(value) == {"$point", "offset"}:
            base = resolve(value["$point"], context)
            off = value["offset"]
            require(
                isinstance(base, list)
                and len(base) == 3
                and isinstance(off, list)
                and len(off) == 3
                and all(type(n) in (int, float) and math.isfinite(n) for n in [*base, *off]),
                "Expected three axes for point and offset",
            )
            return [x + y for x, y in zip(base, off, strict=True)]
        return {k: resolve(v, context) for k, v in value.items()}
    if isinstance(value, list):
        return [resolve(v, context) for v in value]
    return value


def compare(actual, op, expected):
    if op == "eq":
        if isinstance(expected, bool) != isinstance(actual, bool):
            return False
        return actual == expected
    if op == "near":
        return math.isclose(actual, expected[0], abs_tol=expected[1], rel_tol=0)
    if op == "contains":
        return expected in actual
    if op == "ge":
        return actual >= expected
    if op == "le":
        return actual <= expected
    if op == "gt":
        return actual > expected
    if op == "lt":
        return actual < expected
    raise ValueError("Invalid comparison")


def sync(actor, ticks, ctx):
    """Compare two independently read states. Missing frames never count as a match."""
    observations = []
    for t in ticks:
        shot = ctx["frames"][str(t)]
        server = shot["server"][actor]["state"]
        client = shot["client"]["entities"][actor]["visual"]
        require(server["frame"] >= 0, "No active attack at " + str(t))
        require(shot["client"]["tick"] - ctx["zero"] == t, "Stale capture at " + str(t))
        for key in ("frame", "hit", "phase", "stage", "clip", "warningFrom"):
            require(
                client[key] == server[key],
                f"{key} differs at {t}: client={client[key]}, server={server[key]}",
            )
        require(
            client["renderedFrame"] == server["frame"],
            f"No matching render at tick {t}",
        )
        visible = server["hit"] > 0 and server["warningFrom"] <= server["frame"] <= server["hit"] + 6
        require(client["decal"] == visible, f"Unexpected decal state at tick {t}")
        require(
            abs(client["pose"] - server["pose"]) < 0.01,
            f"Unexpected animation time at tick {t}",
        )
        radius = abs(client["radius"] - server["radius"])
        distance = math.dist(client["center"], server["center"])
        require(
            radius < 0.0001 and distance < 0.002,
            f"Region mismatch at tick {t}: center={distance}, radius={radius}",
        )
        observations.append({"tick": t, "frame": client["frame"], "delta": round(distance, 6)})
    return observations


def assess(rule, ctx, rows):
    record = {"rule": rule, "ok": False}
    try:
        check = resolve(rule, ctx)
        if "event" in check:
            items = []
            for r in rows:
                if r["event"] != check["event"]:
                    continue
                if "actor" in check and r["actor"] != check["actor"]:
                    continue
                if "at" in check and r["tick"] != check["at"]:
                    continue
                try:
                    if all(field(r["data"], k) == v for k, v in check.get("where", {}).items()):
                        items.append(r)
                except (KeyError, IndexError, TypeError):
                    continue
            n = len(items)
            record.update(actual=n, ticks=[q["tick"] for q in items[:20]])
            if "count" in check:
                record["ok"] = n == check["count"]
            else:
                record["ok"] = (
                    check.get("minimum", 0 if "maximum" in check else 1)
                    <= n
                    <= check.get("maximum", math.inf)
                )
            if not record["ok"]:
                limit = check.get("count", check.get("maximum", n))
                if n > limit:
                    record["differenceTick"] = items[limit]["tick"]
                    record["eventSeq"] = items[limit]["seq"]
                elif "at" in check:
                    record["differenceTick"] = check["at"]
        elif "sync" in check:
            observations = []
            for tick in check["ticks"]:
                record["differenceTick"] = tick
                observations.extend(sync(check["sync"], [tick], ctx))
            record.pop("differenceTick", None)
            record.update(actual=observations, ok=True)
        else:
            actual = field(ctx, check["path"])
            op = next(iter(check.keys() & COMPARISONS))
            record.update(actual=actual, ok=compare(actual, op, check[op]))
    except (TypeError, KeyError, IndexError, ValueError, StopIteration) as err:
        record["error"] = f"{type(err).__name__}: {err}"
    if not record["ok"] and "path" in rule:
        path = rule["path"].split(".")
        if len(path) > 1 and path[0] == "frames" and path[1].isdigit():
            record["differenceTick"] = int(path[1])
    return record
