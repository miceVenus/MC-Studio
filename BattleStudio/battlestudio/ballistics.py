"""Small deterministic projectile pool. Distances are blocks, angles degrees, time in ticks."""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, replace


class RecipeError(ValueError):
    def __init__(self, path, actual, expected, code="invalid_field", hint=None):
        super().__init__(f"{path}: expected {expected}")
        self.details = dict(
            code=code,
            path=path,
            actual=actual,
            expected=expected,
            hint=hint or "Correct the indicated recipe field before compiling.",
        )


def require(ok, path, actual, expected):
    if not ok:
        raise RecipeError(path, actual, expected)


def fields(data, path, required="", optional=""):
    require(isinstance(data, dict), path, type(data).__name__, "object")
    for k in required.split():
        require(k in data, path + "/" + k, None, "required field")
    allowed = (required + " " + optional).split()
    for k in data:
        if k not in allowed:
            raise RecipeError(path + "/" + k, k, allowed, "unknown_field")


def number(value, path, low, high, integer=False):
    require(
        type(value) in ((int,) if integer else (int, float)) and low <= value <= high,
        path,
        value,
        f"{'integer ' if integer else ''}in [{low}, {high}]",
    )
    return value


def vector(v, path, n=3):
    require(isinstance(v, list) and len(v) == n, path, v, f"{n} coordinates")
    return tuple(number(x, path + f"/{i}", -30000000, 30000000) for i, x in enumerate(v))


def add(a, b):
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def mul(a, s):
    return (a[0] * s, a[1] * s, a[2] * s)


def unit(a):
    d = math.hypot(*a)
    return mul(a, 1 / d) if d > 1e-12 else (0.0, 0.0, 0.0)


def yaw(v, degree):
    angle = math.radians(degree)
    c, s = math.cos(angle), math.sin(angle)
    return (v[0] * c + v[2] * s, v[1], v[2] * c - v[0] * s)


def point(a, v, d):
    return add(a, mul(v, d))


def box_at(feet, width, height):
    x, y, z = feet
    r = width * 0.5
    return (x - r, y, z - r, x + r, y + height, z + r)


def clip(a, b, box, pad=0.0):
    """Closed segment versus expanded AABB. Return entry fraction and the hit face axis."""
    lo, hi, face = 0.0, 1.0, None
    for i in range(3):
        v = b[i] - a[i]
        lower, upper = box[i] - pad - a[i], box[i + 3] + pad - a[i]
        if abs(v) < 1e-12:
            if lower > 1e-10 or upper < -1e-10:
                return None
            continue
        x, y = lower / v, upper / v
        if x > y:
            x, y = y, x
        if x > lo:
            lo, face = x, i
        hi = min(hi, y)
        if lo > hi + 1e-10:
            return None
    return min(lo, 1.0), face


def barrier(a, b, walls):
    best = None
    for w in walls:
        hit = clip(a, b, w["box"])
        if hit is not None and (best is None or hit[0] < best[0]):
            best = (*hit, w["id"])
    if best is None:
        return None
    t, face, key = best
    end = point(a, sub(b, a), t)
    inside = point(end, unit(sub(b, a)), 1e-7)
    return dict(id=key, at=end, axis=face, block=[math.floor(x) for x in inside])


LIMITS = {
    "depth": (3, 8),
    "lifetime": (96, 1200),
    "total": (512, 8192),
    "perTick": (256, 2048),
    "steps": (100000, 500000),
}
BEHAVIORS = {
    "delay": {"ticks": (1, 1200, True)},
    "seek": {"turn": (0, 180, False)},
    "return": {"age": (1, 1200, True)},
    "split": {"age": (1, 1200, True), "count": (2, 32, True), "arc": (0, 360, False), "depth": (1, 8, True)},
    "bounce": {"count": (1, 16, True)},
}


def budget_check(limits, key, value, path):
    if value > limits[key]:
        raise RecipeError(
            path,
            value,
            {"limit": limits[key], "field": "/barrage/budgets/" + key},
            "budget_exceeded",
            "Reduce the pattern or adjust the named budget within its hard cap.",
        )


def validate_recipe(recipe, times):
    base = "/barrage"
    limits = recipe.get("budgets", {})
    fields(limits, base + "/budgets", optional=" ".join(LIMITS))
    limits = {
        k: number(limits.get(k, d), base + "/budgets/" + k, 0 if k == "depth" else 1, cap, True)
        for k, (d, cap) in LIMITS.items()
    }
    p = base + "/emission"
    e = recipe["emission"]
    fields(e, p, "kind rows speed", "arc decay edgeLift wave waveDecay twist spacing jitter wallMode")
    require(e["kind"] in ("fan", "ring", "spiral"), p + "/kind", e["kind"], "fan, ring or spiral")
    require(
        e.get("wallMode", "dynamic") in ("locked", "dynamic"),
        p + "/wallMode",
        e.get("wallMode"),
        "locked or dynamic",
    )
    for k, default, lo, hi in [
        ("speed", 1, 0.001, 128),
        ("arc", 360, 0, 360),
        ("decay", 1, 0, 4),
        ("edgeLift", 0, -5, 5),
        ("wave", 0, -5, 5),
        ("waveDecay", 0, 0, 1),
        ("twist", 0, -360, 360),
        ("jitter", 0, 0, 180),
    ]:
        number(e.get(k, default), p + "/" + k, lo, hi)
    number(e.get("spacing", 0), p + "/spacing", 0, 1200, True)
    rows = e["rows"]
    require(isinstance(rows, list) and len(rows) <= 128, p + "/rows", type(rows).__name__, "up to 128 rows")
    count = 0
    for i, row in enumerate(rows):
        path = f"{p}/rows/{i}"
        fields(row, path, "at count", "yaw")
        require(isinstance(row["at"], str) and row["at"] in times, path + "/at", row["at"], "event name")
        number(row.get("yaw", 0), path + "/yaw", -360, 360)
        count += number(row["count"], path + "/count", 1, 2048, True)
        budget_check(limits, "total", count, path + "/count")
    motion = recipe.get("motion", {})
    fields(motion, base + "/motion", optional=" ".join(BEHAVIORS))
    for mode, m in motion.items():
        schema = BEHAVIORS[mode]
        path = base + "/motion/" + mode
        fields(m, path, " ".join(schema))
        for k, (lo, hi, is_int) in schema.items():
            number(m[k], path + "/" + k, lo, hi, is_int)
        if mode == "split":
            budget_check(limits, "depth", m["depth"], path + "/depth")
    return limits


@dataclass
class Shot:
    key: str
    row: int
    index: int
    born: int
    pos: tuple
    direction: tuple
    remaining: float
    depth: int = 0
    bounces: int = 0


def steer(direction, desired, turn):
    if not any(desired):
        return direction
    cosine = max(-1.0, min(1.0, sum(x * y for x, y in zip(direction, desired))))
    angle = math.acos(cosine)
    limit = math.radians(turn)
    if angle <= limit:
        return desired
    axis = unit(sub(desired, mul(direction, cosine)))
    if not any(axis):
        axis = unit((direction[2], 0, -direction[0])) if abs(direction[1]) < 0.999 else (1, 0, 0)
    return unit(add(mul(direction, math.cos(limit)), mul(axis, math.sin(limit))))


class Pool:
    def __init__(self, recipe, times, limits, instance, origin, forward, slope, locked_walls, seed):
        self.origin = origin
        self.limits = limits
        self.motion = recipe.get("motion", {})
        e = recipe["emission"]
        self.locked = locked_walls if e.get("wallMode") == "locked" else None
        self.speed = e["speed"]
        self.inflate = recipe["shardInflation"]
        self.debounce = recipe["debounce"]
        self.next_hit = 0
        self.active = []
        self.pending = {}
        self.launches = []
        self.steps = self.peak = self.total = 0
        rng = random.Random(seed)
        delay = self.motion.get("delay", {}).get("ticks", 0)
        for i, row in enumerate(e["rows"]):
            n = row["count"]
            arc = e.get("arc", 360) * e.get("decay", 1) ** i
            for j in range(n):
                f = 0 if n == 1 else (2 * j - (n - 1)) / (n - 1)
                if e["kind"] == "fan":
                    angle = arc * f * 0.5
                elif e["kind"] == "ring":
                    angle = 360 * j / n
                else:
                    angle = e.get("twist", 30) * self.total
                angle += row.get("yaw", 0) + rng.uniform(-1, 1) * e.get("jitter", 0)
                lift = e.get("edgeLift", 0) * abs(f) + e.get("wave", 0) * math.sin(f * math.tau) * (
                    1 - i * e.get("waveDecay", 0)
                )
                direction = unit(add(yaw(forward, angle), (0, slope + lift, 0)))
                born = times[row["at"]] + delay + j * e.get("spacing", 0)
                path = f"/barrage/emission/rows/{i}"
                require(
                    times["lock"] <= born < times["fire"],
                    path + "/at",
                    born,
                    "all launches within [lock, fire)",
                )
                key = f"{instance}/{i}/{j}"
                shot = Shot(key, i, j, born, origin, direction, recipe["range"])
                self.enqueue(shot, path + "/count")
                self.launches.append(
                    dict(
                        id=key,
                        row=i,
                        index=j,
                        born=born,
                        origin=origin,
                        direction=direction,
                        velocity=mul(direction, self.speed),
                        angle=angle,
                    )
                )

    def enqueue(self, shot, path):
        self.total += 1
        budget_check(self.limits, "total", self.total, path)
        bucket = self.pending.setdefault(shot.born, [])
        budget_check(self.limits, "perTick", len(bucket) + 1, path)
        bucket.append(shot)

    def advance(self, t, box, center, walls, stop):
        initial_steps = self.steps
        self.active.extend(self.pending.pop(t, []))
        self.peak = max(self.peak, len(self.active))
        rows, alive = [], []
        colliders = walls if self.locked is None else self.locked
        for shot in self.active:
            age = t - shot.born
            path = "/barrage/motion/split/count" if shot.depth else f"/barrage/emission/rows/{shot.row}/count"
            motion = self.motion
            returning = "return" in motion and age >= motion["return"]["age"]
            target = self.origin if returning else center
            if "seek" in motion or returning:
                desired = unit(sub(target, shot.pos))
                shot.direction = steer(shot.direction, desired, motion.get("seek", {}).get("turn", 180))
            split = motion.get("split")
            start = shot.pos
            end_reason = None
            contact = False
            parts = []
            travel = min(self.speed, shot.remaining)
            if returning:
                travel = min(travel, math.dist(self.origin, start))
            while travel > 1e-9:
                self.steps += 1
                budget_check(self.limits, "perTick", self.steps - initial_steps, path)
                budget_check(self.limits, "steps", self.steps, path)
                a = shot.pos
                b = point(a, shot.direction, travel)
                wall = barrier(a, b, colliders)
                if wall:
                    b = wall["at"]
                hit = clip(a, b, box, self.inflate) is not None
                contact |= hit
                parts.append(dict(start=a, end=b, contact=hit, wall=wall))
                distance = math.dist(a, b)
                shot.remaining -= distance
                travel -= distance
                shot.pos = b
                if not wall:
                    break
                face = wall["axis"]
                if face is None or shot.bounces >= motion.get("bounce", {}).get("count", 0):
                    end_reason = "wall"
                    break
                shot.direction = tuple(-q if i == face else q for i, q in enumerate(shot.direction))
                shot.pos = point(b, shot.direction, 1e-7)
                shot.bounces += 1
            if end_reason is None:
                if returning and math.dist(shot.pos, self.origin) < 1e-6:
                    end_reason = "returned"
                elif shot.remaining < 1e-8:
                    end_reason = "range"
                elif age + 1 >= self.limits["lifetime"]:
                    end_reason = "lifetime"
                elif t + 1 >= stop:
                    end_reason = "phase_end"
                elif split and age + 1 == split["age"] and shot.depth < split["depth"]:
                    end_reason = "split"
                    for k in range(split["count"]):
                        offset = split["arc"] * (k / (split["count"] - 1) - 0.5)
                        self.enqueue(
                            replace(
                                shot,
                                key=shot.key + "." + str(k),
                                born=t + 1,
                                direction=yaw(shot.direction, offset),
                                depth=shot.depth + 1,
                                bounces=0,
                            ),
                            "/barrage/motion/split/count",
                        )
                else:
                    alive.append(shot)
            block = barrier(self.origin, center, walls) if contact else None
            reason = (
                "outside"
                if not contact
                else "occluded"
                if block
                else "debounce"
                if t < self.next_hit
                else "eligible"
            )
            if reason == "eligible":
                self.next_hit = t + self.debounce
            rows.append(
                dict(
                    id=shot.key,
                    row=shot.row,
                    index=shot.index,
                    born=shot.born,
                    age=age,
                    previous=start,
                    current=shot.pos,
                    segments=parts,
                    contact=contact,
                    eligibility=reason,
                    blockedBy=block,
                    expired=end_reason,
                    limitField="/barrage/budgets/lifetime" if end_reason == "lifetime" else None,
                )
            )
        self.active = alive
        return rows
