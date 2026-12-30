"""Data-only cast compiler and deterministic per-target sweep simulation."""

from __future__ import annotations

import math
import re
from collections import Counter
from copy import deepcopy
from itertools import pairwise

try:
    from studio_common import combat_clock
except ModuleNotFoundError as exc:
    if exc.name != "studio_common":
        raise
    from ._standalone import combat_clock

from . import spec
from .ballistics import (
    Pool,
    RecipeError,
    add,
    barrier,
    box_at,
    clip,
    fields,
    number,
    point,
    require,
    sub,
    unit,
    validate_recipe,
    vector,
    yaw,
)
from .replay import canonical, sha

KEYS = "lock focus fire reset end fadeEnd transition".split()


def event_time(ref, events, path):
    if isinstance(ref, str):
        require(ref in events, path, ref, "declared event")
        return events[ref]
    if isinstance(ref, dict):
        fields(ref, path, "event offset")
        key = ref["event"]
        require(isinstance(key, str) and key in events, path + "/event", key, "declared event")
        ref = events[key] + number(ref["offset"], path + "/offset", -12000, 12000, True)
    return number(ref, path, 0, 12000, True)


def resolve_events(definitions, *, required=KEYS):
    """The event+offset subset of mcstudio.combat/1, also usable in standalone installs."""
    base = "/barrage/events"
    require(
        isinstance(definitions, dict) and len(definitions) <= 256,
        base,
        type(definitions).__name__,
        "map of up to 256 events",
    )
    try:
        out = combat_clock.Clock(definitions).events
    except combat_clock.Problem as exc:
        d = exc.details
        raise RecipeError("/barrage" + d["path"], d["actual"], d["expected"], d["code"], d["hint"]) from exc
    last = -1
    for key in required:
        require(key in out and out[key] > last, base + "/" + key, out.get(key), "ordered " + ", ".join(KEYS))
        last = out[key]
    return dict(sorted(out.items(), key=lambda i: (i[1], i[0])))


def _check_schedule(clock):
    if clock.get("format") == "mcstudio.schedule/1":
        try:
            combat_clock.validate_schedule(clock)
        except combat_clock.Problem as exc:
            d = exc.details
            raise RecipeError("/clock" + d["path"], d["actual"], d["expected"], d["code"], d["hint"]) from exc


def bind_times(clock, mapping):
    """Import event times only. A foreign scene never lends us its capture identity."""
    require(isinstance(clock, dict) and "events" in clock, "/clock", None, "--clock with event definitions")
    require(
        isinstance(mapping, dict) and "fire" in mapping, "/event-map", None, "local to shared event names"
    )
    _check_schedule(clock)
    shared = resolve_events(clock["events"], required=())
    times = {}
    for local, key in mapping.items():
        require(isinstance(key, str) and key in shared, "/event-map/" + local, key, "declared shared event")
        times[local] = shared[key]
    return dict(events=times)


def waypoints(rows, times, path, ticks):
    require(isinstance(rows, list) and len(rows) <= 1024, path, type(rows).__name__, "list of waypoints")
    result = []
    for i, row in enumerate(rows):
        p = f"{path}/{i}"
        fields(row, p, "at offset")
        t = event_time(row["at"], times, p + "/at")
        require(
            (not result or result[-1][0] < t) and t < ticks,
            p + "/at",
            t,
            "strictly increasing tick within case",
        )
        result.append((t, number(row["offset"], p + "/offset", -512, 512)))
    if not result or result[0][0] > 0:
        result.insert(0, (0, 0))
    return result


def offset_at(moves, t):
    for (a, x), (b, y) in pairwise(moves):
        if t <= b:
            return x + (y - x) * (t - a) / (b - a)
    return moves[-1][1]


def variants(case):
    return case.get("variants", {"base": case.get("moves", [])})


class Plan:
    def __init__(self, suite, *, fire=None, clock=None):
        fields(suite, "", "format id barrage cases", "title")
        require(suite["format"] == "battlestudio/1", "/format", suite["format"], "battlestudio/1")
        spec.label(suite["id"])
        self.suite = deepcopy(suite)
        r = self.recipe = self.suite["barrage"]
        p = "/barrage"
        fields(
            r,
            p,
            "skill instance seed events boss player range laserInflation shardInflation debounce visual emission",
            "budgets motion sampleTicks dodge sceneStart",
        )
        require(
            isinstance(r["skill"], str) and re.fullmatch(r"[a-z0-9_.-]+:[a-zA-Z0-9_./-]+", r["skill"]),
            p + "/skill",
            r["skill"],
            "namespace:name",
        )
        inst = r["instance"]
        fields(inst, p + "/instance", "actor cast dimension startGameTime")
        for key in ("actor", "cast", "dimension"):
            require(
                isinstance(inst[key], str) and inst[key] or key == "cast" and type(inst[key]) is int,
                p + "/instance/" + key,
                inst[key],
                "identifier",
            )
        number(inst["startGameTime"], p + "/instance/startGameTime", 0, 2**53 - 1, True)
        number(r.get("sceneStart", 0), p + "/sceneStart", 0, 12000, True)
        number(r["seed"], p + "/seed", -(2**53), 2**53, True)
        if clock is not None:
            require(
                isinstance(clock, dict) and isinstance(clock.get("events"), dict),
                "/clock",
                type(clock).__name__,
                "shared events map",
            )
            for key, value in (
                ("id", r["skill"]),
                ("skill", r["skill"]),
                ("instance", inst),
                ("seed", r["seed"]),
            ):
                require(clock.get(key, value) == value, "/clock/" + key, clock.get(key), value)
            require(fire is None, "/clock", fire, "one time source, omit --fire")
            _check_schedule(clock)
            shared = clock["events"]
            if clock.get("format") == "mcstudio.schedule/1":
                # Only the battle track's bindings are simulation events. The outer
                # clock also includes exclusive stop boundaries and other Studios' cues.
                bindings = None
                for i, track in enumerate(clock.get("tracks", [])):
                    if track.get("component") != "battlestudio:barrage@1.0.0":
                        continue
                    path = f"/clock/tracks/{i}/bindings"
                    mapping = track.get("bindings")
                    require(isinstance(mapping, dict), path, mapping, "event bindings")
                    require(bindings is None or bindings == mapping, path, mapping, "one battle clock")
                    for key, event in mapping.items():
                        require(
                            isinstance(event, str) and event in shared,
                            path + "/" + key,
                            event,
                            "shared event",
                        )
                    bindings = mapping
                if bindings is not None:
                    shared = {key: shared[event] for key, event in bindings.items()}
            require("fire" in shared, "/clock/events/fire", None, "authoritative event")
            r["events"] = {**r["events"], **shared}
        if fire is not None:
            require(isinstance(r["events"], dict), p + "/events", None, "event definitions")
            r["events"]["fire"] = number(fire, p + "/events/fire", 1, 12000, True)
        times = self.times = resolve_events(r["events"])
        self.revision = sha(canonical(self.suite))
        self.capture_revision = self.revision
        self.bound_trials = set()
        if clock is not None and clock.get("format") == "mcstudio.schedule/1":
            require(
                all(k in clock for k in ("instance", "skill", "seed"))
                and isinstance(clock.get("revision"), str)
                and bool(clock["revision"]),
                "/clock",
                None,
                "compiled cast identity and revision",
            )
            # A clock lends its evidence only to the exact compiled case and variant.
            # Other cases in a large suite, and edited recipes, retain their local revision.
            for track in clock.get("tracks", []):
                if track.get("component") != "battlestudio:barrage@1.0.0":
                    continue
                compiled = track["compiled"]
                case = compiled["case"]
                selected = [c for c in self.suite["cases"] if c["id"] == case]
                local = sha(canonical(dict(self.suite, cases=selected)))
                if len(selected) == 1 and local == compiled["revision"]:
                    self.bound_trials.add((case, compiled["variant"]))
                    self.capture_revision = clock["revision"]
        self.limits = validate_recipe(r, times)
        number(r["debounce"], p + "/debounce", 1, 12000, True)
        for k in ("range", "laserInflation", "shardInflation"):
            number(r[k], p + "/" + k, 0.001 if k == "range" else 0, 1024)
        pl = self.player = r["player"]
        fields(pl, p + "/player", "feet width height")
        self.feet = vector(pl["feet"], p + "/player/feet")
        for key in ("width", "height"):
            number(pl[key], p + "/player/" + key, 0.001, 128)
        b = r["boss"]
        fields(b, p + "/boss", "feet yaw forward up minAim minRun aimHeight slopeRange")
        boss = vector(b["feet"], p + "/boss/feet")
        for key in ("yaw", "forward", "up", "minAim", "minRun", "aimHeight"):
            number(b[key], p + "/boss/" + key, 0.001 if key in ("minAim", "minRun") else -360, 360)
        lo, hi = vector(b["slopeRange"], p + "/boss/slopeRange", 2)
        require(-10 <= lo <= hi <= 10, p + "/boss/slopeRange", [lo, hi], "ordered slopes")
        self.forward = yaw((0, 0, 1), -b["yaw"])
        self.normal = yaw(self.forward, 90)
        self.origin = add(point(boss, self.forward, b["forward"]), (0, b["up"], 0))
        v = r["visual"]
        fields(v, p + "/visual", "outer core decor tolerance minimumWarning")
        for key in ("outer", "core", "decor", "tolerance"):
            number(v[key], p + "/visual/" + key, 0, 1024)
        number(v["minimumWarning"], p + "/visual/minimumWarning", 0, 12000, True)
        require(v["core"] <= v["outer"] <= v["decor"], p + "/visual", v, "core <= outer <= decor")
        if "dodge" in r:
            d = r["dodge"]
            fields(d, p + "/dodge", "speed distance starts")
            for key in ("speed", "distance"):
                number(d[key], p + "/dodge/" + key, 0.001, 512)
            starts = d["starts"]
            require(
                isinstance(starts, list) and 1 <= len(starts) <= 128,
                p + "/dodge/starts",
                None,
                "1..128 start ticks",
            )
            for i, t in enumerate(starts):
                number(t, p + f"/dodge/starts/{i}", times["lock"], times["end"] - 1, True)
        cases = self.suite["cases"]
        require(isinstance(cases, list) and 1 <= len(cases) <= 64, "/cases", None, "1..64 cases")
        samples = r.get("sampleTicks", [])
        require(isinstance(samples, list) and len(samples) <= 2048, p + "/sampleTicks", None, "tick list")
        self.runs = {}
        seen = set()
        for i, c in enumerate(cases):
            path = f"/cases/{i}"
            fields(
                c, path, "id ticks expect", "title walls moves variants expectedDamageCount requireFirstHit"
            )
            key = spec.label(c["id"])
            require(key not in seen, path + "/id", key, "unique case")
            seen.add(key)
            n = number(c["ticks"], path + "/ticks", max(times.values()) + 1, 12000, True)
            for t in samples:
                number(t, p + "/sampleTicks", 0, n - 1)
            if "expectedDamageCount" in c:
                number(c["expectedDamageCount"], path + "/expectedDamageCount", 0, n, True)
            if "requireFirstHit" in c:
                require(
                    type(c["requireFirstHit"]) is bool,
                    path + "/requireFirstHit",
                    c["requireFirstHit"],
                    "boolean",
                )
            require(isinstance(c["expect"], list), path + "/expect", None, "path assertions")
            for rule in c["expect"]:
                spec.validate_check(rule)
                require("path" in rule, path + "/expect", rule, "path assertion")
            walls = c.get("walls", [])
            require(isinstance(walls, list) and len(walls) <= 64, path + "/walls", None, "up to 64 walls")
            geometry = []
            for j, w in enumerate(walls):
                wp = path + f"/walls/{j}"
                fields(w, wp, "id box start", "end")
                box = vector(w["box"], wp + "/box", 6)
                require(all(box[a] < box[a + 3] for a in range(3)), wp + "/box", box, "min < max")
                start = event_time(w["start"], times, wp + "/start")
                end = event_time(w.get("end", n), times, wp + "/end")
                require(start < end <= n, wp + "/end", end, "nonempty interval in case")
                geometry.append(dict(id=spec.label(w["id"]), box=box, start=start, end=end))
            vs = variants(c)
            require(
                isinstance(vs, dict) and 1 <= len(vs) <= 16 and not ("moves" in c and "variants" in c),
                path,
                None,
                "moves or 1..16 variants",
            )
            for variant, moves in vs.items():
                subpath = "/variants/" + variant if "variants" in c else "/moves"
                self.runs[key, spec.label(variant)] = (
                    c,
                    waypoints(moves, times, path + subpath, n),
                    geometry,
                )
        require(len(self.runs) <= 128, "/cases", len(self.runs), "up to 128 runs")
        for key in self.runs:
            Trial(self, *key)

    def trial(self, case, variant="base"):
        require((case, variant) in self.runs, "/case", [case, variant], "known case and variant")
        return Trial(self, case, variant)


class Trial:
    def __init__(self, plan, key, variant):
        self.plan = plan
        self.key = key
        self.variant = variant
        self.case, self.moves, self.geometry = plan.runs[key, variant]
        self.t = plan.times
        self.r = plan.recipe
        self.origin = plan.origin
        self.normal = plan.normal
        self.width = plan.player["width"]
        self.height = plan.player["height"]
        target = self.position(self.t["lock"])
        b = self.r["boss"]
        dx, _, dz = sub(target, b["feet"])
        distance = max(math.hypot(dx, dz), b["minAim"])
        run = max(b["minRun"], abs(distance - b["forward"]))
        self.slope = max(
            b["slopeRange"][0], min(b["slopeRange"][1], (target[1] + b["aimHeight"] - self.origin[1]) / run)
        )
        self.direction = unit(add(plan.forward, (0, self.slope, 0)))
        self.end = point(self.origin, self.direction, self.r["range"])
        self.pool = Pool(
            self.r,
            self.t,
            plan.limits,
            self.r["instance"]["cast"],
            self.origin,
            plan.forward,
            self.slope,
            self.walls(self.t["lock"]),
            self.r["seed"],
        )
        self.frames = []
        self.consumed = False

    @property
    def capture_revision(self):
        if self.plan.bound_trials and (self.key, self.variant) not in self.plan.bound_trials:
            return self.plan.revision
        return self.plan.capture_revision

    def position(self, t):
        return point(self.plan.feet, self.normal, offset_at(self.moves, t))

    def walls(self, t):
        return [w for w in self.geometry if w["start"] <= t < w["end"]]

    def target(self, feet):
        return box_at(feet, self.width, self.height), add(feet, (0, self.height * 0.5, 0))

    def probe(self, feet, walls):
        box, center = self.target(feet)
        wall = barrier(self.origin, self.end, walls)
        end = wall["at"] if wall else self.end
        occlusion = barrier(self.origin, center, walls)
        contact = clip(self.origin, end, box, self.r["laserInflation"]) is not None
        return dict(endpoint=end, firstBlock=wall, blockedBy=occlusion, contact=contact, clear=not occlusion)

    def _advance(self, t):
        e = self.t
        feet = self.position(t)
        walls = self.walls(t)
        box, center = self.target(feet)
        warning = e["focus"] <= t < e["fire"]
        active = e["fire"] <= t < e["end"]
        fade = e["end"] <= t < e["fadeEnd"]
        if t == e["reset"]:
            self.consumed = False
        laser = self.probe(feet, walls)
        laser["eligible"] = active and not self.consumed
        if not active:
            reason = "inactive"
        elif not laser["clear"]:
            reason = "occluded"
        elif not laser["contact"]:
            reason = "outside"
        elif self.consumed:
            reason = "already_attempted"
        else:
            reason = "eligible"
            self.consumed = True
        laser.update(
            active=active,
            attempt=reason == "eligible",
            eligibility=reason,
            window=(1 if t < e["reset"] else 2) if active else None,
        )
        shards = self.pool.advance(t, box, center, walls, e["fire"]) if t < e["fire"] else []
        return dict(
            tick=t,
            sceneTick=t + self.r.get("sceneStart", 0),
            skillTick=t,
            gameTime=self.r["instance"]["startGameTime"] + t,
            events=[k for k, v in e.items() if v == t],
            phaseTick=t - e["transition"] if t >= e["transition"] else t,
            player=dict(feet=feet, box=box),
            walls=walls,
            shards=shards,
            ray=dict(origin=self.origin, direction=self.direction, locked=t >= e["lock"]),
            visual=dict(warning=warning, beam=active, fade=fade, **self.r["visual"]),
            laser=laser,
        )

    def at(self, t):
        """Integer sweeps are authoritative. Subtick positions follow each reflected segment."""
        number(t, "/tick", 0, self.case["ticks"] - 1)
        i = math.floor(t)
        while len(self.frames) <= i:
            self.frames.append(self._advance(len(self.frames)))
        out = deepcopy(self.frames[i])
        fraction = t - i
        out["partialTick"] = fraction
        for shot in out["shards"]:
            left = self.pool.speed * fraction
            pos = shot["previous"]
            for s in shot["segments"]:
                a, b = s["start"], s["end"]
                d = math.dist(a, b)
                pos = point(a, unit(sub(b, a)), min(left, d))
                if left <= d:
                    break
                left -= d
            shot["position"] = pos
        return out

    def finish(self):
        self.at(self.case["ticks"] - 1)
        return self.frames

    def summary(self):
        frames = self.finish()
        lasers = [f["laser"] for f in frames if f["laser"]["active"]]
        attempts = [f["tick"] for f in frames if f["laser"]["attempt"]]
        wall = next((f for f in frames if f["ray"]["locked"] and f["laser"]["firstBlock"]), None)
        hits = [(f["tick"], s) for f in frames for s in f["shards"] if s["contact"]]
        windows = Counter(x["window"] for x in lasers if x["attempt"])
        result = dict(
            pool=dict(
                launched=len(self.pool.launches),
                total=self.pool.total,
                peakActive=self.pool.peak,
                sweptSegments=self.pool.steps,
                registeredEntities=0,
                expired=dict(Counter(s["expired"] for f in frames for s in f["shards"] if s["expired"])),
            ),
            shards=dict(
                contacts=len(hits),
                attempts=[dict(tick=t, id=s["id"]) for t, s in hits if s["eligibility"] == "eligible"],
            ),
            laser=dict(
                contacts=sum(laser["contact"] for laser in lasers),
                attemptCount=len(attempts),
                attemptTicks=attempts,
                repeatAttempts=sum(v - 1 for v in windows.values()),
                blockedTicks=sum(not laser["clear"] for laser in lasers),
                firstWallTick=wall["tick"] if wall else None,
                firstBlock=wall["laser"]["firstBlock"] if wall else None,
                displacement=math.dist(self.position(self.t["lock"]), self.position(self.t["end"] - 1)),
                reasons=dict(Counter(laser["eligibility"] for laser in lasers)),
            ),
        )
        context = dict(result, events=self.t)
        checks = [spec.assess(rule, context, []) for rule in self.case["expect"]]
        return dict(**result, checks=checks, ok=all(c["ok"] for c in checks))
