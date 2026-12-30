"""Offline collision, line-of-sight and movement tests over sixteenth-block shapes."""

from __future__ import annotations

import heapq
import itertools
import math
from collections import deque
from functools import lru_cache

from .common import integer, keys, mapping, number, require
from .preview import _boxes, shape
from .state import STEPS, add, within

EPS = 1.0e-6
FULL = ((0.0, 0.0, 0.0, 1.0, 1.0, 1.0),)
FLUIDS = {"minecraft:water", "minecraft:lava", "minecraft:bubble_column", "minecraft:powder_snow"}
EMPTY_SUFFIX = ("_torch", "_sapling", "_flower", "_sign", ":short_grass", ":vine", ":ladder", ":fern", ":air")
DELTAS = (*STEPS, (0, 1, 0), (0, -1, 0))


def entity(spec=None):
    spec = mapping(spec if spec is not None else {})
    keys(spec, "width height depth step drop support fluids")
    width = number(spec.get("width", 0.6))
    result = {
        "width": width,
        "height": number(spec.get("height", 1.8)),
        "depth": number(spec.get("depth", width)),
        "step": number(spec.get("step", 1)),
        "drop": number(spec.get("drop", 1)),
        "support": spec.get("support", "center"),
        "fluids": spec.get("fluids", False),
    }
    require(
        all(0.01 <= result[k] <= 64 for k in ("width", "height", "depth"))
        and 0 <= result["step"] <= 8
        and 0 <= result["drop"] <= 64
        and result["support"] in ("center", "full")
        and type(result["fluids"]) is bool,
        "Invalid entity geometry",
        "entity_size",
    )
    return result


def bounds(p, body):
    # Integral X/Z denote the voxel containing the centre of the feet.
    x, y, z = p
    a, b = body["width"] * 0.5, body["depth"] * 0.5
    return x + 0.5 - a, y, z + 0.5 - b, x + 0.5 + a, y + body["height"], z + 0.5 + b


def _segment(a, b, box):
    t0, t1 = 0.0, 1.0
    for axis in range(3):
        d = b[axis] - a[axis]
        if abs(d) < EPS:
            if not box[axis] - EPS <= a[axis] <= box[axis + 3] + EPS:
                return None
        else:
            low = (box[axis] - a[axis]) / d
            high = (box[axis + 3] - a[axis]) / d
            t0 = max(t0, min(low, high))
            t1 = min(t1, max(low, high))
            if t0 > t1:
                return None
    return t0


class Physics:
    def __init__(self, scene, *, movement_only=False):
        self.scene = scene
        self.approximate = set()
        self.material = lru_cache(16384)(self._material)
        self.lights = None
        self.tops = {}
        self.sources = []
        self.pad = [0, 0, 0]
        if movement_only:
            # Only need the collision overhang for navigation. Fixed volumes expose a compact palette.
            states = scene.states() if hasattr(scene, "states") else {c.state for c in scene.grid.values()}
            for state in states:
                if not state.air:
                    self.material(state)
            return
        for (x, y, z), c in scene.grid.items():
            if c.state.air:
                continue
            boxes, opaque, light = self.material(c.state)
            if light:
                self.sources.append(((x, y, z), light))
            if opaque:
                self.tops[x, z] = max(y, self.tops.get((x, z), -1))

    def _material(self, state):
        info = self.scene.catalog.physical(state)
        rid = state.id
        form = shape(rid)
        look = getattr(self.scene, "appearance", self.scene.source.get("appearance", {})).get(rid, {})
        if "collision" in info and not info.get("dynamic"):
            raw = info["collision"]
        elif info.get("passable", False) or rid in FLUIDS or rid.endswith(EMPTY_SUFFIX):
            raw = []
        else:
            raw = _boxes(look, form, info["state"], info, rid)
            self.approximate.add(rid)
        boxes = tuple(tuple(v / 16 for v in box) for box in raw)
        for box in boxes:
            for i in range(3):
                self.pad[i] = max(self.pad[i], math.ceil(-box[i]), math.ceil(box[i + 3] - 1))
        transparent = "glass" in rid or rid in FLUIDS or look.get("opacity", 100) < 100
        opaque = not transparent and (info.get("solid", boxes == FULL) or rid.endswith("_leaves"))
        level = info.get(
            "light",
            15
            if any(k in rid for k in ("glowstone", "sea_lantern", "froglight", "shroomlight"))
            else 14
            if "torch" in rid or "lantern" in rid
            else 0,
        )
        if "light" not in info and info["state"].get("lit") == "false":
            level = 0
        return boxes, opaque, integer(look.get("glow", level), 0, 15)

    def obstruction(self, box, fluids=False, *, ignore=None):
        """Return the first intersecting block, including protruding fences, or None."""
        x0, y0, z0, x1, y1, z1 = box
        sx, sy, sz = self.scene.size
        if x0 < -EPS or y0 < -EPS or z0 < -EPS or x1 > sx + EPS or y1 > sy + EPS or z1 > sz + EPS:
            return {"reason": "outside"}
        a, b, c = self.pad
        for y in range(math.floor(y0 + EPS) - b, math.ceil(y1 - EPS) + b):
            for x in range(math.floor(x0 + EPS) - a, math.ceil(x1 - EPS) + a):
                for z in range(math.floor(z0 + EPS) - c, math.ceil(z1 - EPS) + c):
                    cell = self.scene.grid.get((x, y, z))
                    if not cell or cell.state.air or (ignore is not None and ignore(cell.state)):
                        continue
                    liquid = not fluids and cell.state.id in FLUIDS
                    boxes = FULL if liquid else self.material(cell.state)[0]
                    for u, v, w, U, V, W in boxes:
                        if (
                            x + u < x1 - EPS
                            and x + U > x0 + EPS
                            and y + v < y1 - EPS
                            and y + V > y0 + EPS
                            and z + w < z1 - EPS
                            and z + W > z0 + EPS
                        ):
                            return {
                                "reason": "fluid" if liquid else "collision",
                                "at": (x, y, z),
                                "state": str(cell.state),
                                "group": cell.group,
                                "box": [x + u, y + v, z + w, x + U, y + V, z + W],
                            }
        return None

    def floors(self, x, z, low, high):
        """Candidate foot heights. Slabs and stairs may offer multiple heights per column."""
        surfaces = set()
        for y in range(math.floor(low) - 1 - self.pad[1], math.floor(high) + 1 + self.pad[1]):
            cell = self.scene.grid.get((x, y, z))
            if not cell or cell.state.air or cell.state.id in FLUIDS:
                continue
            for a, _, b, A, h, B in self.material(cell.state)[0]:
                if (
                    a <= 0.5 + EPS
                    and A >= 0.5 - EPS
                    and b <= 0.5 + EPS
                    and B >= 0.5 - EPS
                    and low - EPS <= h + y <= high + EPS
                ):
                    surfaces.add(h + y)
        return surfaces

    def stands(self, p, body):
        x, y, z = p
        if self.obstruction(bounds(p, body), body["fluids"]):
            return False
        if body["support"] == "full":
            a, _, b, A, _, B = bounds(p, body)
            return all(
                self.floors(i, j, y, y)
                for i in range(math.floor(a + EPS), math.ceil(A - EPS))
                for j in range(math.floor(b + EPS), math.ceil(B - EPS))
            )
        return bool(self.floors(x, z, y, y))

    def route(self, start, goal, body, *, limit=100_000, snap=0.001):
        """Axis-aligned A* over standable surfaces. Check the swept body during each step."""
        integer(limit, 1, 1_000_000)
        require(0 <= number(snap) <= 2, "Invalid path snap")

        def locate(p):
            x, y, z = p
            integer(x)
            integer(z)
            for floor in sorted(self.floors(x, z, y - snap, y + snap), key=lambda h: (abs(h - y), h)):
                q = x, floor, z
                if self.stands(q, body):
                    return q
            return None

        a = locate(start)
        b = locate(goal)
        if a is None or b is None:
            point = start if a is None else goal
            hit = self.obstruction(bounds(point, body), body["fluids"])
            return {
                "pass": False,
                "reason": "invalid_start" if a is None else "invalid_goal",
                "at": point,
                "detail": hit or {"reason": "no_support"},
            }

        def distance(p):
            return abs(p[0] - b[0]) + abs(p[2] - b[2]) + abs(p[1] - b[1]) * 0.05

        @lru_cache(None)
        def clear(p):
            return self.stands(p, body)

        queue = [(distance(a), 0, a)]
        parent = {a: None}
        costs = {a: 0}
        closest = a
        visited = 0
        while queue and visited < limit:
            _, cost, p = heapq.heappop(queue)
            if cost > costs[p] + EPS:
                continue
            visited += 1
            if distance(p) < distance(closest):
                closest = p
            if p == b:
                path = []
                while p is not None:
                    path.append(p)
                    p = parent[p]
                return {"pass": True, "steps": len(path) - 1, "visited": visited, "path": path[::-1]}
            y = p[1]
            for dx, _, dz in STEPS:
                x, z = p[0] + dx, p[2] + dz
                for h in sorted(self.floors(x, z, y - body["drop"], y + body["step"])):
                    q = x, h, z
                    score = cost + 1 + abs(h - y) * 0.05
                    if score >= costs.get(q, math.inf) or not clear(q):
                        continue
                    left = bounds((p[0], max(y, h), p[2]), body)
                    right = bounds((x, max(y, h), z), body)
                    box = tuple((min if k < 3 else max)(u, v) for k, (u, v) in enumerate(zip(left, right)))
                    if self.obstruction(box, body["fluids"]):
                        continue
                    costs[q] = score
                    parent[q] = p
                    heapq.heappush(queue, (score + distance(q), score, q))
        return {
            "pass": False,
            "reason": "budget" if queue else "disconnected",
            "visited": visited,
            "closest": closest,
        }

    def ray(self, a, b, *, glass=True, ignore_target=True, hit_point=False):
        """Ray from exact continuous world-relative coordinates. DDA plus per-box intersection."""
        d = tuple(y - x for x, y in zip(a, b))
        p = list(map(math.floor, a))
        end = tuple(map(math.floor, b))
        step = [1 if v > 0 else -1 if v < 0 else 0 for v in d]
        delta = [abs(1 / v) if v else math.inf for v in d]
        next_t = [(p[k] + (1 if v > 0 else 0) - a[k]) / v if v else math.inf for k, v in enumerate(d)]
        seen = set()
        first = None
        for _ in range(3 + sum(abs(i - j) for i, j in zip(p, end))):
            for offset in itertools.product(*(range(-r, r + 1) for r in self.pad)):
                q = add(p, offset)
                if q in seen or (ignore_target and q == end):
                    continue
                seen.add(q)
                c = self.scene.grid.get(q)
                if not c or c.state.air or (glass and ("glass" in c.state.id or c.state.id in FLUIDS)):
                    continue
                for local in self.material(c.state)[0]:
                    shape = tuple(v + q[i % 3] for i, v in enumerate(local))
                    t = _segment(a, b, shape)
                    if t is not None and (first is None or t < first[0]):
                        first = (
                            t,
                            {
                                "at": q,
                                "state": str(c.state),
                                "group": c.group,
                                "distance": round(t * math.dist(a, b), 5),
                            },
                        )
            axis = min(range(3), key=next_t.__getitem__)
            if next_t[axis] > 1 or (first and first[0] <= next_t[axis]):
                break
            p[axis] += step[axis]
            next_t[axis] += delta[axis]
        if first and hit_point:
            first[1]["point"] = [a[i] + first[0] * d[i] for i in range(3)]
        return first[1] if first else None

    def block_light(self):
        if self.lights is not None:
            return self.lights
        lights = {}
        buckets = [deque() for i in range(16)]
        for p, level in self.sources:
            lights[p] = level
            buckets[level].append(p)
        for level in range(15, 1, -1):
            for p in buckets[level]:
                if lights[p] != level:
                    continue
                for direction in DELTAS:
                    q = add(p, direction)
                    if not within(q, self.scene.size) or lights.get(q, 0) >= level - 1:
                        continue
                    cell = self.scene.grid.get(q)
                    if cell and not cell.state.air and self.material(cell.state)[1]:
                        continue
                    lights[q] = level - 1
                    buckets[level - 1].append(q)
        self.lights = lights
        return lights

    def light(self, p, sky=False):
        if sky and self.tops.get((p[0], p[2]), -1) < p[1]:
            return 15
        return self.block_light().get(p, 0)
