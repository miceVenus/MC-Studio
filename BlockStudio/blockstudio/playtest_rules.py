"""Acceptance rules shared by the playtest controller and offline receipt checks."""

from __future__ import annotations

import math
from pathlib import Path

from .common import integer, items, keys, load, mapping, number, require
from .journey_bridge import PLAN, _look, _node_target, _point, _read
from .state import pos

CASE = "blockstudio.playtest/1"
RUN = "blockstudio.playtest-run/1"
MODES = ("forward_only", "walk", "normal", "sprint", "explore", "sight", "chase", "escape")
PURE = ("forward_only", "walk")
PURSUIT = ("chase", "escape")
HITS = {"wall_hits": "wall", "head_hits": "head"}
LIMITS = {
    "interval": (2, 1, 4),
    "max_ticks": (1200, 1, 36000),
    "max_stuck_ticks": (20, 1, 36000),
    "max_jump_inputs": (None, 0, 36000),
    "max_jumps": (None, 0, 36000),
    "max_head_hits": (None, 0, 36000),
    "max_wall_hits": (None, 0, 36000),
    "max_lag_ticks": (20, 0, 36000),
}
RANGES = {
    "tolerance": (0.68, 0.2, 0.8),
    "max_drift": (3, 1, 16),
    "max_damage": (None, 0, 10000),
    "max_detour": (None, 1, 100),
    "max_gap": (10, 0.1, 512),
    "escape_distance": (8, 0.1, 512),
    "fov": (70, 15, 120),
    "aspect": (16 / 9, 0.25, 5),
    "eye_height": (1.62, 0.1, 8),
}


def _label(value):
    require(isinstance(value, str) and 0 < len(value.strip()) <= 128, "Expected a short test identifier")
    return value


def _gates(raw):
    result = []
    for gate in items(raw):
        keys(gate, "id box cue", "id box")
        key = _label(gate["id"])
        require(key not in result, "Duplicate gate", "duplicate_id", gate=key)
        box = items(gate["box"])
        require(len(box) == 6, "Gate needs two world corners", "gate", gate=key)
        lo, hi = _point(box[:3]), _point(box[3:])
        require(all(a <= b for a, b in zip(lo, hi)), "Reversed gate bounds", "gate", gate=key)
        result.append(key)
    require(len(result) <= 256, "Too many gates", "limit")


def rules(spec):
    """Normalize one policy. Limits on physical events always require measured values."""
    spec = load(spec) if isinstance(spec, (str, Path)) else mapping(spec)
    fields = "format id mode clock auto_jump failure_capture gates landmarks target"
    keys(spec, " ".join((fields, *LIMITS, *RANGES)), "id mode")
    mode = spec["mode"]
    require(spec.get("format", CASE) == CASE and mode in MODES, "Unknown playtest format or mode", "playtest")
    result = {"format": CASE, "id": _label(spec["id"]), "mode": mode}
    result["clock"] = spec.get("clock", "realtime")
    require(result["clock"] in ("realtime", "stepped"), "Use realtime or stepped server clock")
    for k, (default, lo, hi) in LIMITS.items():
        value = spec.get(k, default)
        if value is not None:
            result[k] = integer(value, lo, hi)
        else:
            require(default is None, f"Missing {k}")
    for k, (default, lo, hi) in RANGES.items():
        value = spec.get(k, default)
        if value is not None:
            require(lo <= number(value) <= hi, f"Invalid {k}")
            result[k] = value
        else:
            require(default is None, f"Missing {k}")
    if "auto_jump" in spec:
        require(type(spec["auto_jump"]) is bool, "auto_jump must be a boolean")
        result["auto_jump"] = spec["auto_jump"]
    if mode in PURE:
        for k, required in (("auto_jump", False), ("max_jumps", 0), ("max_jump_inputs", 0)):
            require(result.get(k, required) == required, f"{mode} requires {k}={required}")
            result[k] = required
    if mode in PURSUIT:
        target = mapping(spec.get("target"), "target")
        keys(target, "id uuid")
        require(len(target) == 1, "Select one GameBridge actor id or UUID")
        _label(next(iter(target.values())))
        result["target"] = target
    else:
        require(
            not {"target", "max_gap", "max_lag_ticks", "escape_distance"}.intersection(spec),
            "Use chase or escape for a target",
        )
        for k in ("max_gap", "max_lag_ticks", "escape_distance"):
            result.pop(k)
    capture = spec.get("failure_capture", {})
    keys(capture, "history_seconds screenshot")
    result["failure_capture"] = {
        "history_seconds": integer(capture.get("history_seconds", 5), 1, 30),
        "screenshot": capture.get("screenshot", True),
    }
    require(type(result["failure_capture"]["screenshot"]) is bool, "screenshot must be a boolean")
    result["gates"] = list(items(spec.get("gates", [])))
    _gates(result["gates"])
    require(mode != "explore" or result["gates"], "Exploration needs at least one room gate", "gate")
    result["landmarks"] = list(items(spec.get("landmarks", [])))
    require(mode != "sight" or result["landmarks"], "Sight test needs landmarks", "landmark")
    for marker in result["landmarks"]:
        mapping(marker, "landmark")
    for gate in result["gates"]:
        if "cue" in gate:
            cue = _label(gate["cue"])
            require(
                any(m.get("id") == cue for m in result["landmarks"]),
                "Gate cue must be a listed landmark",
                "landmark",
                gate=gate["id"],
            )
    return result


def route(plan, offset):
    plan = _read(plan, PLAN)
    nodes = items(plan["nodes"])
    require(2 <= len(nodes) <= 36001, "Use a walking route with 2–36001 nodes", "route")
    offset = pos(offset)
    targets = []
    for i, node in enumerate(nodes):
        require(
            node["index"] == i and node["kind"] == "walk" and not node.get("transfer"),
            "Use journey-run for a mixed route",
            "route",
            index=i,
        )
        feet = _node_target(node, offset)
        if targets:
            require(0 < math.dist(feet, targets[-1]) <= 2, "Non-contiguous walk", "route", index=i)
        targets.append(list(feet))
    return plan, targets


def _through(p, gates, count):
    while count < len(gates):
        box = gates[count]["box"]
        if not all(box[i] <= p[i] <= box[i + 3] for i in range(3)):
            break
        count += 1
    return count


def _near(p, q, tolerance):
    return math.hypot(p[0] - q[0], p[2] - q[2]) <= tolerance and abs(p[1] - q[1]) <= tolerance


def _crossed(before, after, target, radius):
    """A short sample can straddle a stair centre. Never interpolate the start or goal."""
    if _near(after, target, radius):
        return True
    delta = [b - a for a, b in zip(before, after)]
    length = sum(d * d for d in delta)
    if length <= 0 or length > 3**2:
        return False
    t = sum((x - a) * d for a, x, d in zip(before, target, delta)) / length
    return 0 < t < 1 and _near([a + t * d for a, d in zip(before, delta)], target, radius)


def _error(code, **details):
    return {"code": code, **details}


def _angle(a, b):
    return abs((a - b + 180) % 360 - 180)


class Judge:
    """One bounded pass over sampled poses. Arrival and acceptance are separate facts."""

    def __init__(self, policy, targets, offset, observer):
        self.cfg = policy
        self.targets = targets
        self.offset = offset
        self.observer = observer
        self.mode = policy["mode"]
        self.yaw = _look(targets[0], targets[-1])[0]
        self.length = sum(math.dist(a, b) for a, b in zip(targets, targets[1:]))
        self.next = 0
        self.previous = None
        self.origin = None
        self.last_progress = 0
        self.best = math.inf
        self.lag_since = None
        self.actor = None
        self.gates = self.actor_gates = 0
        self.missing = set()
        self.reached = False
        self.visibility = {}
        self.metrics = {
            "ticks": 0,
            "nodes": 0,
            "distance": 0.0,
            "damage": 0.0,
            "jump_inputs": 0,
            "jumps": None,
            "head_hits": None,
            "wall_hits": None,
            "max_stall_ticks": 0,
            "ascents": 0,
            "max_rise": 0,
            "airborne_ticks": 0,
            "max_gap": 0.0,
            "max_lag_ticks": 0,
        }
        if self.mode not in PURSUIT:
            self.metrics.pop("max_gap")
            self.metrics.pop("max_lag_ticks")

    @property
    def index(self):
        return min(self.next, len(self.targets) - 1)

    def _movement(self, frame):
        cfg, m = self.cfg, self.metrics
        prev = self.previous
        p = frame["feet"]
        if prev:
            d = math.dist(p, prev["feet"])
            m["distance"] += d
            m["damage"] += max(0, prev["hp"] - frame["hp"])
            if not prev["grounded"]:
                m["airborne_ticks"] += frame["tick"] - prev["tick"]
            rise = p[1] - prev["feet"][1]
            if rise > 0.05 and frame["grounded"] and prev["grounded"]:
                m["ascents"] += 1
                m["max_rise"] = max(m["max_rise"], rise)
        m["ticks"] = frame["tick"]
        if frame["tick"] > cfg["max_ticks"]:
            return _error("timeout")
        if "elapsed_ms" in frame:
            m["elapsed_ms"] = frame["elapsed_ms"]
        m["detour"] = m["distance"] / self.length
        m["end_y"] = p[1]
        m["jump_inputs"] = frame["jump_inputs"]
        count = frame["jump_count"]
        if count is None or (prev and m["jumps"] is None):
            m["jumps"] = None
        else:
            if prev and count < prev["jump_count"]:
                return _error("jump_counter_reset")
            m["jumps"] = count - self.origin["jump_count"]
        for metric, field in HITS.items():
            if not prev:
                m[metric] = 0
            if frame[field] is None:
                m[metric] = None
            elif m[metric] is not None and frame[field] and not (prev and prev[field]):
                m[metric] += 1
        if "auto_jump" in cfg:
            if frame["auto_jump"] is None:
                self.missing.add("auto_jump")
            elif frame["auto_jump"] != cfg["auto_jump"]:
                return _error("auto_jump", actual=frame["auto_jump"])
        for metric in ("jumps", "jump_inputs", "wall_hits", "head_hits", "damage", "detour"):
            limit = cfg.get("max_" + metric)
            if limit is None:
                continue
            if m[metric] is None:
                self.missing.add(metric)
            elif m[metric] > limit:
                return _error("max_" + metric, actual=m[metric], limit=limit)
        if self.mode in PURE:
            if prev and "forward" not in frame["held"]:
                return _error("lost_forward")
            if frame["sprinting"] or set(frame["held"]) - {"forward"}:
                return _error("unexpected_input", held=frame["held"])
            if self.mode == "forward_only" and _angle(frame["yaw"], self.yaw) > 1:
                return _error("heading_changed", expected=self.yaw, actual=frame["yaw"])
        if frame["sprinting"]:
            m["sprinted"] = True
        return None

    def _pursuit(self, frame):
        actor, cfg = frame.get("actor"), self.cfg
        if not actor or not actor["alive"]:
            return _error("target_unavailable")
        if self.actor is None:
            self.actor = actor["uuid"]
        if actor["uuid"] != self.actor:
            return _error("target_replaced")
        gap = math.dist(frame["server_feet"], actor["feet"])
        self.metrics["end_gap"] = gap
        self.metrics["max_gap"] = max(gap, self.metrics["max_gap"])
        engaged = actor["target"] == self.observer and actor["ai"]
        if not self.previous and (not engaged or gap > cfg["max_gap"]):
            return _error("threat_not_engaged", gap=gap)
        if self.mode == "escape":
            return None
        actor_world = [x - o for x, o in zip(actor["feet"], self.offset)]
        self.actor_gates = _through(actor_world, cfg["gates"], self.actor_gates)
        if not engaged or gap > cfg["max_gap"]:
            if self.lag_since is None:
                self.lag_since = frame["tick"]
            lag = frame["tick"] - self.lag_since
            self.metrics["max_lag_ticks"] = max(lag, self.metrics["max_lag_ticks"])
            if lag >= cfg["max_lag_ticks"]:
                return _error("lost_pursuer", gap=gap)
        else:
            self.lag_since = None
        return None

    def sample(self, frame):
        p, tick, cfg = frame["feet"], frame["tick"], self.cfg
        if self.origin is None:
            self.origin = frame
        for key, result in frame.get("sight", {}).items():
            stat = self.visibility.setdefault(key, {"visible": 0, "samples": 0, "first_tick": None})
            stat["samples"] += 1
            if result["visible"]:
                stat["visible"] += 1
                if stat["first_tick"] is None:
                    stat["first_tick"] = tick
            else:
                stat["last_miss"] = result
        if frame["hp"] <= 0 or frame["flying"] or frame["mounted"]:
            return _error("invalid_player")
        failure = self._movement(frame)
        if failure:
            return failure
        if self.mode in PURSUIT:
            failure = self._pursuit(frame)
            if failure:
                return failure
        previous, self.previous = self.previous, frame
        world = [x - o for x, o in zip(frame["server_feet"], self.offset)]
        entered = self.gates
        self.gates = _through(world, cfg["gates"], self.gates)
        for gate in cfg["gates"][entered : self.gates]:
            cue = gate.get("cue")
            if cue:
                first = self.visibility.get(cue, {}).get("first_tick")
                if first is None or first >= tick:
                    return _error("unseen_approach", gate=gate["id"], landmark=cue)
        radius = cfg["tolerance"]
        while self.next < len(self.targets):
            target = self.targets[self.next]
            if previous and 0 < self.next < len(self.targets) - 1:
                arrived = all(
                    _crossed(previous[k], frame[k], target, radius) for k in ("feet", "server_feet")
                )
            else:
                arrived = _near(p, target, radius) and _near(frame["server_feet"], target, radius)
            if not arrived:
                break
            self.next += 1
            self.best = math.inf
            self.last_progress = tick
        self.reached = self.next == len(self.targets)
        self.metrics["nodes"] = self.next
        self.metrics["gates"] = self.gates
        if self.mode == "chase":
            self.metrics["actor_gates"] = self.actor_gates
        if self.next == 0:
            return _error("start_mismatch")
        if self.reached:
            for marker in cfg["landmarks"]:
                if marker.get("required", marker.get("role") != "competitor") and not self.visibility.get(
                    marker["id"], {}
                ).get("visible"):
                    return _error("unseen_landmark", landmark=marker["id"])
            if self.gates < len(cfg["gates"]):
                return _error("missed_gate", gate=cfg["gates"][self.gates]["id"])
            if self.mode == "chase" and (self.lag_since is not None or self.actor_gates < self.gates):
                return _error("pursuer_behind")
            if self.mode == "escape" and self.metrics["end_gap"] < cfg["escape_distance"]:
                return _error("unsafe_exit", gap=self.metrics["end_gap"])
            if self.mode == "sprint" and not self.metrics.get("sprinted"):
                return _error("no_sprint")
            return None
        distance = math.dist(p, self.targets[self.index])
        if distance < self.best - 0.05:
            self.last_progress, self.best = tick, distance
        stalled = tick - self.last_progress
        self.metrics["max_stall_ticks"] = max(self.metrics["max_stall_ticks"], stalled)
        if distance > cfg["max_drift"]:
            return _error("drift")
        if stalled >= cfg["max_stuck_ticks"]:
            return _error("stalled", ticks=stalled)
        if tick >= cfg["max_ticks"]:
            return _error("timeout")
        return None

    def outcome(self, failure):
        if failure:
            return "failed"
        return "unverified" if self.missing else "passed"
