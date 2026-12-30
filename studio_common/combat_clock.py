"""Single-authority event clock. Use integer ticks for events and fractional ticks for queries."""

import hashlib
import json
import math
import re
from decimal import Decimal

LIMIT = 12000
MAX_FRAMES = 2048


class Problem(ValueError):
    def __init__(self, code, path, expected, actual, hint):
        super().__init__(f"{path}: {hint}")
        self.details = dict(
            code=code, path=path, expected=expected, actual=actual, hint=hint, message=str(self)
        )


def check(ok, path, expected, actual, hint=None, code="invalid_field"):
    if not ok:
        raise Problem(code, path, expected, actual, hint or f"Supply {expected}.")


def name(value, path, *, qualified=False):
    pattern = r"[a-z0-9_.-]+:[a-zA-Z0-9_./-]+" if qualified else r"[a-zA-Z0-9_.$-]+"
    check(
        isinstance(value, str) and re.fullmatch(pattern, value),
        path,
        "namespace:name" if qualified else "a stable name",
        value,
    )
    return value


def fields(obj, path, required, optional=()):
    check(isinstance(obj, dict), path, "object", type(obj).__name__)
    for key in required:
        check(key in obj, f"{path}/{key}", "required field", None)
    for key in sorted(obj.keys() - set(required) - set(optional)):
        raise Problem(
            "unknown_field",
            f"{path}/{key}",
            [*required, *optional],
            key,
            "Check the field name or move module-specific values into data.",
        )


def tick(value, path, *, integer=False):
    ok = type(value) is int or (not integer and type(value) is float and math.isfinite(value))
    check(ok and 0 <= value <= LIMIT, path, f"{'integer ' if integer else ''}tick in [0, {LIMIT}]", value)
    return value


class Clock:
    def __init__(self, definitions):
        check(isinstance(definitions, dict) and definitions, "/events", "nonempty event map", definitions)
        self.definitions = definitions
        self.events = {}
        self.visiting = set()
        for key in definitions:
            self.resolve(name(key, f"/events/{key}"), "/events")
        # Object member order does not affect the revision or tie-breaking.
        self.events = dict(sorted(self.events.items(), key=lambda entry: (entry[1], entry[0])))

    def resolve(self, key, path):
        name(key, path)
        check(
            key in self.definitions,
            path,
            list(self.definitions),
            key,
            "Define this event in /events before referencing it.",
            "unknown_event",
        )
        if key in self.events:
            return self.events[key]
        here = f"/events/{key}"
        check(
            key not in self.visiting and len(self.visiting) < 128,
            here,
            "acyclic event chain",
            key,
            "Break the reference cycle or shorten the chain.",
            "event_cycle",
        )
        self.visiting.add(key)
        value = self.definitions[key]
        if isinstance(value, dict):
            fields(value, here, ("event", "offset"))
            offset = value["offset"]
            check(type(offset) is int, here + "/offset", "integer ticks", offset)
            value = self.resolve(value["event"], here + "/event") + offset
        self.visiting.remove(key)
        self.events[key] = tick(value, here, integer=True)
        return value

    def tracks(self, rows):
        check(isinstance(rows, list) and len(rows) <= 512, "/tracks", "up to 512 tracks", type(rows).__name__)
        seen = set()
        for i, row in enumerate(rows):
            path = f"/tracks/{i}"
            fields(row, path, ("id", "lane", "start"), ("end", "data", "component", "params", "bindings"))
            key = name(row["id"], path + "/id")
            check(key not in seen, path + "/id", "unique track id", key)
            seen.add(key)
            check(
                row["lane"] in ("entity", "vfx", "battle"),
                path + "/lane",
                "entity, vfx or battle",
                row["lane"],
            )
            check(
                "params" not in row or "component" in row, path + "/component", "component for params", None
            )
            check(isinstance(row.get("data", {}), dict), path + "/data", "object", row.get("data"))
            start = self.resolve(row["start"], path + "/start")
            stop = self.resolve(row["end"], path + "/end") if "end" in row else None
            check(stop is None or stop > start, path + "/end", f"event after {start}", stop)
            bindings = row.get("bindings", {})
            check(isinstance(bindings, dict), path + "/bindings", "map of input names to events", bindings)
            timing = {k: self.resolve(v, f"{path}/bindings/{k}") for k, v in bindings.items()}
            yield dict(row, path=path, startTick=start, endTick=stop, timing=timing)

    def select(self, args):
        values = [tick(t, "/ticks") for t in args.get("ticks", [])]
        if "range" in args:
            start, stop, step = [Decimal(str(tick(x, "/range"))) for x in args["range"]]
            check(
                step > 0 and start <= stop and step * MAX_FRAMES > stop - start,
                "/range",
                f"ascending [first,last,step] up to {MAX_FRAMES} frames",
                args["range"],
            )
            while start <= stop:
                values.append(float(start))
                start += step
        for event in args.get("around", []):
            center = self.resolve(event, "/around")
            values.extend(t for t in (center - 1, center, center + 1) if 0 <= t <= LIMIT)
        check(
            0 < len(values) <= MAX_FRAMES,
            "/ticks",
            f"1 to {MAX_FRAMES} ticks",
            len(values),
            "Select ticks, range or around. Split large queries into batches.",
        )
        return [int(v) if v == int(v) else v for v in values]


def schedule_digest(doc):
    """Cover the resolved schedule, including compiled data. Ignore the CLI success envelope."""
    body = {k: v for k, v in doc.items() if k not in ("scheduleDigest", "ok")}
    raw = json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(raw.encode()).hexdigest()


def _match(actual, expected, path, origin):
    check(
        type(actual) is type(expected) and actual == expected,
        path,
        expected,
        actual,
        f"Conflicts with {origin}. Re-export the combat source.",
        "schedule_conflict",
    )


def validate_schedule(doc):
    """Check legacy and sealed schedules without importing any Studio implementation."""
    check(isinstance(doc, dict), "/", "a schedule object", type(doc).__name__)
    _match(doc.get("format"), "mcstudio.schedule/1", "/format", "the schedule contract")
    for key in ("skill", "revision"):
        check(isinstance(doc.get(key), str) and doc[key], "/" + key, "nonempty string", doc.get(key))
    check(type(doc.get("seed")) is int, "/seed", "integer", doc.get("seed"))
    instance = doc.get("instance")
    check(isinstance(instance, dict), "/instance", "cast identity", instance)
    for key in ("actor", "cast", "dimension"):
        check(
            isinstance(instance.get(key), str)
            and instance[key]
            or key == "cast"
            and type(instance.get(key)) is int,
            "/instance/" + key,
            "identifier",
            instance.get(key),
        )
    start = instance.get("startGameTime")
    check(type(start) is int and 0 <= start <= 2**53 - 1, "/instance/startGameTime", "world tick", start)
    for k, v in (("unit", "tick"), ("interval", "[start,end)")):
        _match(doc.get(k, v), v, "/" + k, "the simulation clock")
    events = doc.get("events")
    clock = Clock(events)
    for key, time in clock.events.items():
        _match(events[key], time, "/events/" + key, "the resolved clock")
    tracks = doc.get("tracks", [])
    check(isinstance(tracks, list) and len(tracks) <= 512, "/tracks", "track array", type(tracks).__name__)
    records = []
    for i, t in enumerate(tracks):
        check(isinstance(t, dict), f"/tracks/{i}", "track", t)
        records.append({k: t[k] for k in ("id", "lane", "start", "end", "bindings") if k in t})
    for t, row in zip(tracks, clock.tracks(records), strict=True):
        p = row["path"]
        for field in ("start", "end"):
            _match(
                t.get(field + "Tick"),
                row[field + "Tick"],
                p + "/" + field + "Tick",
                "/events/" + str(row.get(field)),
            )
        times = row["timing"]
        bound = row.get("bindings", {})
        check(isinstance(t.get("timing", {}), dict), p + "/timing", "bound event times", t.get("timing"))
        for k, time in times.items():
            _match(t.get("timing", {}).get(k), time, p + "/timing/" + k, "/events/" + bound[k])
        _match(t.get("timing", {}), times, p + "/timing", p + "/bindings")
        compiled = t.get("compiled")
        if t.get("component") in ("battlestudio:barrage@1.0.0", "vfx:HelixBeam@1.0.0"):
            check(isinstance(compiled, dict), p + "/compiled", "compiled track", compiled)
        if not isinstance(compiled, dict):
            continue
        base = p + "/compiled/"
        if t.get("component") == "battlestudio:barrage@1.0.0":
            _match(compiled.get("format"), "battlestudio.schedule/1", base + "format", p + "/component")
            for key in ("case", "variant", "revision"):
                check(
                    isinstance(compiled.get(key), str) and compiled[key],
                    base + key,
                    "identifier",
                    compiled.get(key),
                )
            for key in ("focus", "fire", "end", "fadeEnd", "reset", "transition"):
                check(key in times, p + "/timing/" + key, "a bound battle event", None)
            for k in ("skill", "instance", "seed"):
                _match(compiled.get(k), doc.get(k), base + k, "/" + k)
            _match(compiled.get("events"), times, base + "events", p + "/timing")
            for k, a, b in (
                ("warning", "focus", "fire"),
                ("damage", "fire", "end"),
                ("fade", "end", "fadeEnd"),
            ):
                _match(compiled.get(k), [times[a], times[b]], base + k, p + "/timing")
            for k, ref in (("eligibleAgain", "reset"), ("transition", "transition")):
                _match(compiled.get(k), times[ref], base + k, p + "/timing/" + ref)
        elif t.get("component") == "vfx:HelixBeam@1.0.0":
            _match(compiled.get("component"), t["component"], base + "component", p + "/component")
            check(
                set(times) == {"focus", "fire", "end"} and row["endTick"] is not None,
                p + "/timing",
                "focus, fire, end and an exclusive stop",
                times,
            )
            expected = dict(
                start=row["startTick"],
                focus=times["focus"],
                fire=times["fire"],
                duration=times["end"] - times["fire"],
                fade=row["endTick"] - times["end"],
            )
            _match(compiled.get("timing"), expected, base + "timing", p + "/timing")
    if "scheduleDigest" in doc:
        _match(doc["scheduleDigest"], schedule_digest(doc), "/scheduleDigest", "the exported content")
    return doc
