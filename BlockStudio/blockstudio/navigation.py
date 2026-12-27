"""Shortest cardinal steps, not a weighted travel cost. A search frontier can serve many destinations."""

from __future__ import annotations

import math
from collections import deque
from functools import lru_cache

from .common import integer, items, keys, mapping, number, require, resource
from .physics import EPS, FLUIDS, Physics, bounds, entity
from .state import DIRECTIONS, STEPS, add, corners, pos, within

FLOWERS = set(
    "short_grass fern allium blue_orchid poppy cornflower oxeye_daisy lily_of_the_valley red_tulip orange_tulip azure_bluet white_tulip pink_tulip dandelion torchflower".split()
)
NO_FLOOR = set("chain lantern soul_lantern iron_bars chest trapped_chest ender_chest".split())


def _box(a, b):
    return tuple((min if i < 3 else max)(u, v) for i, (u, v) in enumerate(zip(a, b)))


def _match(p, rect):
    return all(lo <= n <= hi for lo, n, hi in zip(rect[0], p, rect[1]))


def rect(scene, coords, world):
    require(len(items(coords)) == 6, "A region is [x0,y0,z0,x1,y1,z1] inclusive", "route_region")
    a, b = pos(coords[:3]), pos(coords[3:])
    if world:
        a, b = scene.local(a), scene.local(b)
    require(
        within(a, scene.size) and within(b, scene.size),
        "Route region extends beyond the map",
        "route_region",
        region=coords,
    )
    return corners(a, b)


def anchor(scene, value, world):
    """Return feet in local space. UIDs survive changes to display paths."""
    if isinstance(value, str):
        m = scene.markers.get(value)
        if not m:
            m = next((v for v in scene.markers.values() if v["uid"] == value), None)
        require(
            m is not None,
            "Unknown route marker",
            "unknown_marker",
            marker=value,
            hint="Use an existing marker path or its exact UID, including @.",
        )
        return tuple(m["at"]), m["uid"]
    require(len(items(value)) == 3, "Expected a marker or XYZ feet coordinate", "coordinate")
    x, y, z = value
    p = integer(x), number(y), integer(z)
    if world:
        p = scene.local(p)
    require(within(p, scene.size), "Route endpoint outside map", "out_of_bounds", world=scene.world(p), pos=p)
    return p, None


def tile_rules(rules):
    keys(mapping(rules), "passable unsupported")
    return {k: sorted(set(resource(v) for v in items(rules.get(k, [])))) for k in ("passable", "unsupported")}


def _stair(cell):
    if cell and cell.state.id.endswith("_stairs"):
        props = dict(cell.state.properties)
        if props.get("half", "bottom") == "bottom":
            return props.get("facing", "north")
    return None


class Walker:
    """Two explicit movement models. Tile mode matches generators using discrete two-high occupancy."""

    def __init__(
        self,
        scene,
        *,
        engine="collision",
        movement="walk",
        body=None,
        tiles=None,
        area=None,
        blocked=(),
        physics=None,
    ):
        self.scene = scene
        self.body = b = entity(body)
        self.area = area
        self.blocked = tuple(blocked)
        self.movement = movement
        self.engine = engine
        require(
            engine in ("tiles", "collision") and movement in ("walk", "jump"),
            "Invalid navigation model",
            "route_mode",
        )
        self.get = scene.grid.get
        self.physics = None
        if engine == "collision":
            require(not tiles or not any(tiles.values()), "Tile rules require engine=tiles", "route_mode")
            self.physics = physics or Physics(scene, movement_only=True)
        else:
            require(
                b["width"] <= 1 and b["depth"] <= 1 and b["step"] <= 1 and b["drop"] <= 1,
                "Tile mode checks a single column and one block of elevation. Use collision for larger bodies.",
                "route_mode",
            )
            opts = tile_rules(tiles or {})
            self.passable = {"minecraft:" + s for s in FLOWERS} | set(opts["passable"])
            self.unsupported = {"minecraft:" + s for s in NO_FLOOR} | set(opts["unsupported"]) | FLUIDS
            self.head = math.ceil(b["height"])
            self.tile = lru_cache(maxsize=4096)(self._classify)
        self.stands = lru_cache(maxsize=262144)(self._stands)

    def _classify(self, state):
        rid = state.id
        open_ = state.air or rid in self.passable or (self.body["fluids"] and rid in FLUIDS)
        floor = (
            not open_
            and rid not in self.unsupported
            and not rid.endswith(("_wall", "_fence", "_pane", "_torch", "_sign"))
        )
        return open_, floor

    def _open(self, x, y, z):
        cell = self.get((x, y, z))
        return cell is None or self.tile(cell.state)[0]

    def allowed(self, p):
        if self.area and not _match(p, self.area):
            return False
        return not self.blocked or not any(_match(p, r) for r in self.blocked)

    def _stands(self, p):
        if not within(p, self.scene.size) or not self.allowed(p):
            return False
        if self.physics:
            return self.physics.stands(p, self.body)
        x, y, z = p
        if y < 1 or y + self.head > self.scene.size[1]:
            return False
        floor = self.get((x, y - 1, z))
        return bool(
            floor and self.tile(floor.state)[1] and all(self._open(x, h, z) for h in range(y, y + self.head))
        )

    def locate(self, p, snap):
        x, y, z = p
        if self.physics:
            candidates = self.physics.floors(x, z, y - snap, y + snap)
        else:
            candidates = range(math.ceil(y - snap), math.floor(y + snap) + 1)
        return next(
            ((x, h, z) for h in sorted(candidates, key=lambda v: (abs(v - y), v)) if self.stands((x, h, z))),
            None,
        )

    def describe(self, p):
        """Report the first object blocking this cell, or its floor when the issue is support."""
        where = p
        if not self.allowed(p):
            reason = "closed" if any(_match(p, r) for r in self.blocked) else "outside_corridor"
        elif not within(p, self.scene.size):
            reason = "outside"
        elif self.physics:
            hit = self.physics.obstruction(bounds(p, self.body), self.body["fluids"])
            reason = hit["reason"] if hit else "no_support"
            where = hit.get("at", p) if hit else (p[0], math.ceil(p[1]) - 1, p[2])
        else:
            x, y, z = p
            y = math.floor(y)
            reason, where = "no_support", (x, y - 1, z)
            for h in range(y, y + self.head):
                if h >= self.scene.size[1] or not self._open(x, h, z):
                    reason, where = "obstructed", (x, h, z)
                    break
        where = tuple(math.floor(n) for n in where)
        c = self.get(where) if within(where, self.scene.size) else None
        foot = (p[0], math.ceil(p[1]) - 1, p[2])
        below = self.get(foot) if within(foot, self.scene.size) else None
        return {
            "reason": reason,
            "feet": list(self.scene.world(p)),
            "world": list(self.scene.world(where)),
            "state": str(c.state) if c else None,
            "group": c.group if c else None,
            "node": c.node if c else None,
            "support": {
                "world": list(self.scene.world(foot)),
                "state": str(below.state),
                "group": below.group,
                "node": below.node,
            }
            if below
            else None,
        }

    def crosses(self, p, q, d):
        """Check direction of the high tread and sweep the full entity through its raised position."""
        y, h = p[1], q[1]
        if abs(h - y) > 0.6 + EPS and self.movement == "walk":
            if abs(h - y) > 1 + EPS:
                return False
            high = q if h > y else p
            stair = self.get((high[0], math.ceil(high[1]) - 1, high[2]))
            if _stair(stair) != DIRECTIONS[d if h > y else (d + 2) % 4]:
                return False
        if not self.physics:
            return h == y or self._open(
                *((p[0], y + self.head, p[2]) if h > y else (q[0], h + self.head, q[2]))
            )
        top = max(h, y)
        left = bounds((p[0], top, p[2]), self.body)
        right = bounds((q[0], top, q[2]), self.body)
        if self.physics.obstruction(_box(left, right), self.body["fluids"]):
            return False
        if abs(y - h) > EPS:
            low = p if y < h else q
            vertical = _box(bounds(low, self.body), left if y < h else right)
            if self.physics.obstruction(vertical, self.body["fluids"]):
                return False
        return True

    def neighbors(self, p):
        y = p[1]
        for i, (dx, _, dz) in enumerate(STEPS):
            x, z = p[0] + dx, p[2] + dz
            if self.physics:
                heights = sorted(
                    self.physics.floors(x, z, y - self.body["drop"], y + self.body["step"]),
                    key=lambda v: (abs(v - y), -v),
                )
            else:
                heights = [y]
                if self.body["step"] >= 1:
                    heights.append(y + 1)
                if self.body["drop"] >= 1:
                    heights.append(y - 1)
            for h in heights:
                q = x, h, z
                if self.stands(q) and self.crosses(p, q, i):
                    yield q


class Frontier:
    """Stable BFS ranks make the answer and the budget independent of goal query order."""

    def __init__(self, walker, start, limit):
        self.walker = walker
        self.start = start
        self.limit = integer(limit, 1, 1000000)
        self.queue = deque([start])
        self.parent = {start: None}
        self.rank = {}

    def search(self, goals, *, ordered=False):
        choices = set(goals)
        best = (
            next((p for p in goals if p in self.rank), None)
            if ordered
            else min((p for p in choices if p in self.rank), key=self.rank.get, default=None)
        )
        while self.queue and len(self.rank) < self.limit and (best is None or (ordered and best != goals[0])):
            p = self.queue.popleft()
            self.rank[p] = len(self.rank) + 1
            for q in self.walker.neighbors(p):
                if q not in self.parent:
                    self.parent[q] = p
                    self.queue.append(q)
            if p in choices and (best is None or not ordered or goals.index(p) < goals.index(best)):
                best = p
        if self.queue and len(self.rank) >= self.limit and ordered and best != goals[0]:
            best = None
        if best is None:
            closest = min(self.rank, key=lambda p: math.dist(p, goals[0]))
            return {
                "reachable": False,
                "reason": "budget" if self.queue else "disconnected",
                "visited": len(self.rank),
                "closest": list(self.walker.scene.world(closest)),
            }
        path = []
        p = best
        while p is not None:
            path.append(list(self.walker.scene.world(p)))
            p = self.parent[p]
        return {"reachable": True, "visited": self.rank[best], "path": path[::-1]}


def shortest(walker, start, goal, *, reach=0, snap=0.001, limit=100000, approach="shortest", trees=None):
    integer(reach, 0, 16)
    require(0 <= number(snap) <= 2, "Invalid snap distance", "route_mode")
    require(approach in ("shortest", "ordered"), "Unknown approach mode", "route_mode")
    a = walker.locate(start, snap)
    if a is None:
        return {"reachable": False, "reason": "invalid_start", "detail": walker.describe(start), "visited": 0}
    goals = []
    for dx in range(-reach, reach + 1):
        for dz in range(-reach, reach + 1):
            if abs(dx) + abs(dz) <= reach:
                v = walker.locate(add(goal, (dx, 0, dz)), snap)
                if v is not None:
                    goals.append(v)
    if not goals:
        return {"reachable": False, "reason": "invalid_goal", "detail": walker.describe(goal), "visited": 0}
    if trees is None:
        trees = {}
    key = (walker, a, limit)
    if key not in trees:
        trees[key] = Frontier(walker, a, limit)
    return trees[key].search(goals, ordered=approach == "ordered")
