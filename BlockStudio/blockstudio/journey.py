"""Mixed movement on immutable maps. Each state retains its mode, breathing and steering history."""

from __future__ import annotations

import heapq
import math
from collections import Counter, defaultdict
from dataclasses import dataclass
from functools import lru_cache
from itertools import count, pairwise
from pathlib import Path
from typing import Callable

from .common import integer, items, keys, mapping, number, require, resource, save
from .compiler import name
from .integrity import selector
from .markers import digest
from .navigation import Walker, anchor, rect
from .physics import DELTAS, Physics, bounds, entity
from .state import STEPS, add, pos, within
from .web_io import publish

FORMAT = "blockstudio.journey/1"
REPORT = "blockstudio.journey-report/1"
WATER = {"minecraft:water", "minecraft:bubble_column"}
KINDS = {"walk", "swim", "boat", "inverted", "rail", "airflow", "custom"}
MODE_FIELDS = "type body engine movement tiles water surface_y max_depth air refill draft turn_steps support rails requires rule eye_height cost"
RAILS = {
    "north_south": ((0, 0), (2, 0)),
    "east_west": ((1, 0), (3, 0)),
    "north_east": ((0, 0), (1, 0)),
    "south_east": ((1, 0), (2, 0)),
    "south_west": ((2, 0), (3, 0)),
    "north_west": ((0, 0), (3, 0)),
    "ascending_north": ((0, 1), (2, 0)),
    "ascending_east": ((1, 1), (3, 0)),
    "ascending_south": ((2, 1), (0, 0)),
    "ascending_west": ((3, 1), (1, 0)),
}


@dataclass(frozen=True)
class MovementRule:
    """Trusted Python only. Callbacks receive (scene, local feet tuple), return bool / iterable of local feet."""

    valid: Callable
    neighbors: Callable


def _tags(values):
    return frozenset(name(v) for v in items(values))


def _feet(p):
    # Physics floors include fractional slab heights. Packed buffers need integer indices.
    x, y, z = p
    return (x, int(y) if int(y) == y else y, z)


def _interpolate(a, b):
    n = math.ceil(max(abs(u - v) for u, v in zip(a, b)))
    for i in range(1, n + 1):
        yield tuple(round(u + (v - u) * i / n) for u, v in zip(a, b)) if i < n else b


class _Network:
    def __init__(self, scene, spec, rules):
        self.scene = scene
        self.size = scene.size
        self.world = spec.get("space", "world") == "world"
        self.area = rect(scene, spec["bounds"], self.world) if "bounds" in spec else None
        self.flags = _tags(spec.get("flags", []))
        self.hits = Counter()
        self.examples = {}
        self.links = defaultdict(list)
        self.zones = []
        self.track_cells = defaultdict(set)
        self.track_edges = defaultdict(list)
        self.modes = {}
        self.physics = Physics(scene, movement_only=True)
        self.rules = rules or {}
        for key, mode in mapping(spec["modes"]).items():
            keys(mode, MODE_FIELDS)
            kind = mode.get("type", key)
            require(isinstance(kind, str) and kind in KINDS, "Unknown movement mode", "mode", mode=key)
            self.modes[name(key)] = _Mode(self, key, kind, mode)
        require(1 <= len(self.modes) <= 32, "Expected 1 to 32 modes", "limit")
        self.known = set()
        self.heuristic = (
            0
            if any(m.kind == "custom" for m in self.modes.values())
            else min(m.cost for m in self.modes.values())
        )
        for row in items(spec.get("tracks", [])):
            self.track(row)
        for row in items(spec.get("transfers", [])):
            self.link(row)

    def coordinate(self, raw):
        return _feet(anchor(self.scene, raw, self.world)[0])

    def inside(self, p):
        return within(p, self.size) and (
            not self.area or all(lo <= n <= hi for lo, n, hi in zip(self.area[0], p, self.area[1]))
        )

    def mode(self, key):
        require(isinstance(key, str) and key in self.modes, "Unknown mode ID", "mode", mode=key)
        return self.modes[key]

    def register(self, key):
        name(key)
        require(key not in self.known, "Duplicate track or transfer", "duplicate_id", id=key)
        self.known.add(key)

    def reject(self, mode, why, p, edge=None):
        self.hits[why] += 1
        if why not in self.examples:
            cell = self.scene.grid.get(tuple(map(math.floor, p))) if within(p, self.size) else None
            self.examples[why] = {
                "reason": why,
                "mode": mode,
                "world": list(self.scene.world(p)),
                "state": str(cell.state) if cell else None,
                "node": cell.node if cell else None,
                "link": edge,
            }

    def track(self, row):
        keys(row, "id mode path requires bidirectional", "id mode path")
        uid = row["id"]
        self.register(uid)
        m = self.mode(row["mode"])
        require(m.kind in ("airflow", "rail"), "Tracks require airflow or rail", "mode", track=uid)
        reverse = row.get("bidirectional", m.kind == "rail")
        require(type(reverse) is bool, "Expected boolean bidirectional")
        path = [pos(self.coordinate(x)) for x in items(row["path"])]
        require(2 <= len(path) <= 65536, "Supply at least two track points", "track")
        missing = _tags(row.get("requires", [])) - self.flags
        n = 0
        for start, end in pairwise(path):
            a = start
            for b in _interpolate(start, end):
                n += 1
                require(n <= 250000, "Track is too long", "limit")
                self.track_cells[m.key].update((a, b))
                self.track_edges[m.key, a].append((b, uid, missing))
                if reverse:
                    self.track_edges[m.key, b].append((a, uid, missing))
                a = b
        require(n, "Track needs distinct points", "track", track=uid)
        self.heuristic = min(self.heuristic, m.cost / 2)

    def link(self, row):
        keys(row, "id from to at region exit offset requires action cost via", "id from to")
        uid = row["id"]
        self.register(uid)
        src = self.mode(row["from"])
        dst = self.mode(row["to"])
        require(("at" in row) != ("region" in row), "Choose at or region", "transfer", link=uid)
        require(not ("offset" in row and "exit" in row), "Choose exit or offset", "transfer", link=uid)
        action = name(row.get("action", "change"))
        cost = integer(row.get("cost", 1), 1, 1000000)
        target = self.coordinate(row["exit"]) if "exit" in row else None
        offset = pos(row.get("offset", [0, 0, 0]))
        via = [self.coordinate(v) for v in items(row.get("via", []))]
        link = (uid, dst.key, target, offset, action, cost, _tags(row.get("requires", [])) - self.flags, via)
        if "at" in row:
            p = self.coordinate(row["at"])
            self.links[src.key, p].append(link)
            ends = (p, p)
        else:
            ends = rect(self.scene, row["region"], self.world)
            self.zones.append((src.key, ends, link))
        span = (
            sum(max(abs(ends[0][i] - target[i]), abs(ends[1][i] - target[i])) for i in (0, 2))
            if target
            else abs(offset[0]) + abs(offset[2])
        )
        if span:
            self.heuristic = min(self.heuristic, cost / span)

    def outgoing(self, key, p):
        yield from self.links.get((key, p), ())
        for source, (lo, hi), link in self.zones:
            if key == source and all(a <= v <= b for a, v, b in zip(lo, p, hi)):
                yield link


class _Mode:
    def __init__(self, net, key, kind, cfg):
        self.net, self.key, self.kind = net, key, kind
        self.get = net.scene.grid.get
        self.missing = _tags(cfg.get("requires", [])) - net.flags
        self.cost = integer(cfg.get("cost", 1), 1, 100000)
        defaults = {"boat": {"width": 1.4, "height": 2}, "rail": {"width": 1, "height": 2}}.get(kind, {})
        self.body = entity({**defaults, **mapping(cfg.get("body", {}))})
        self.eye = number(cfg.get("eye_height", min(1.62, self.body["height"] * 0.9)))
        require(0 < self.eye <= self.body["height"], "Eye height outside body", "mode", mode=key)
        self.valid = lru_cache(maxsize=262144)(self._valid)
        self.water = set(resource(t) for t in items(cfg.get("water", sorted(WATER))))
        self.air = integer(cfg.get("air", 0), 0, 100000)
        self.refill = selector(cfg.get("refill", ["minecraft:bubble_column"]))
        self.surface = (
            integer(cfg["surface_y"]) - (net.scene.origin[1] if net.world else 0)
            if "surface_y" in cfg
            else None
        )
        self.depth = integer(cfg.get("max_depth", 1000000), 0)
        require(
            "max_depth" not in cfg or self.surface is not None,
            "Depth limit needs surface_y",
            "depth",
            mode=key,
        )
        self.draft = integer(cfg.get("draft", 1), 1, 64)
        self.turn = integer(cfg.get("turn_steps", 0), 0, 64)
        self.support = selector(cfg.get("support", ["*"]))
        self.rails = selector(cfg.get("rails", ["minecraft:rail", "minecraft:*_rail"]))
        if kind == "walk":
            self.walk = Walker(
                net.scene,
                engine=cfg.get("engine", "collision"),
                movement=cfg.get("movement", "walk"),
                tiles=cfg.get("tiles"),
                body=self.body,
                area=net.area,
                physics=net.physics,
            )
        if kind == "custom":
            rule = cfg.get("rule", key)
            require(
                isinstance(rule, str) and isinstance(net.rules.get(rule), MovementRule),
                "Supply trusted Python MovementRule",
                "movement_rule",
                mode=key,
            )
            self.custom = net.rules[rule]
        self.rx = math.ceil((self.body["width"] - 1) / 2)
        self.rz = math.ceil((self.body["depth"] - 1) / 2)
        self.h = math.ceil(self.body["height"])

    def hull(self, p):
        if self.kind == "inverted":
            p = add(p, (0, -self.body["height"], 0))
        return bounds(p, self.body)

    def blocked(self, a, b, *, transfer_water=None):
        """Conservative swept envelope of one track step."""
        lo, hi = self.hull(a), self.hull(b)
        box = tuple((min if i < 3 else max)(u, v) for i, (u, v) in enumerate(zip(lo, hi)))
        if self.kind == "rail" and self.rail(a) and self.rail(b) and a[1] != b[1]:
            # Both endpoints are checked separately. The higher tread's
            # support is below the track, not a wall intersecting the car.
            box = (*box[:1], max(lo[1], hi[1]), *box[2:])
        ignore = self.rails if self.kind == "rail" else None
        if transfer_water:

            def ignore(state):
                return state.id in transfer_water or (self.kind == "rail" and self.rails(state))

        hit = self.net.physics.obstruction(box, ignore=ignore)
        if hit:
            return hit["reason"], hit.get("at", b)

    def rail(self, p):
        if p[1] != int(p[1]):
            return None
        c = self.get(_feet(p))
        if c and self.rails(c.state):
            return RAILS.get(dict(c.state.properties).get("shape"))
        return None

    def _valid(self, p):
        if not self.net.inside(p):
            return "outside", p
        if self.missing:
            return "requires:" + ",".join(sorted(self.missing)), p
        x, y, z = p
        if self.kind == "walk":
            if self.walk.engine == "tiles" and int(y) != y:
                return "non_integral", p
            if not self.walk.stands(p):
                hit = self.walk.describe(p)
                return hit["reason"], self.net.scene.local(hit["world"])
            return None
        if self.kind == "custom":
            return None if self.custom.valid(self.net.scene, p) else ("custom", p)
        if int(y) != y:
            return "non_integral", p
        y = int(y)
        if self.kind == "inverted":
            full = self.body["support"] == "full"
            rx, rz = (self.rx, self.rz) if full else (0, 0)
            for u in range(x - rx, x + rx + 1):
                for v in range(z - rz, z + rz + 1):
                    at = u, y, v
                    cell = self.get(at)
                    if (
                        not cell
                        or cell.state.air
                        or cell.state.id in self.water
                        or not self.support(cell.state)
                    ):
                        return "no_ceiling", at
                    if not any(
                        a <= 0.5 <= A and c <= 0.5 <= C and b == 0
                        for a, b, c, A, _, C in self.net.physics.material(cell.state)[0]
                    ):
                        return "no_ceiling", at
            return self.blocked(p, p)
        if self.kind in ("airflow", "rail"):
            cells = self.net.track_cells[self.key]
            if p not in cells and (cells or self.kind != "rail" or not self.rail(p)):
                return "off_track", p
            return self.blocked(p, p)
        boat = self.kind == "boat"
        if self.surface is not None:
            if boat and y != self.surface:
                return "waterline", p
            if not boat and self.surface - y > self.depth:
                return "pressure", p
        for u in range(x - self.rx, x + self.rx + 1):
            for v in range(z - self.rz, z + self.rz + 1):
                for h in range(y - self.draft if boat else y, y if boat else y + self.h):
                    at = u, h, v
                    c = self.get(at)
                    if not c or c.state.id not in self.water:
                        return ("draft" if boat else "not_water"), at
        if boat:
            return self.blocked(p, p)
        return None

    def remaining(self, p, air):
        if self.kind != "swim" or not self.air:
            return 0
        top = self.get(add(p, (0, self.h - 1, 0)))
        if self.refill(top.state) or (self.surface is not None and p[1] + self.h == self.surface):
            return self.air
        return air - 1

    def moves(self, p, heading, run):
        if self.kind == "walk":
            for q in self.walk.neighbors(p):
                yield _feet(q), "walk", None, -1, 0, None
        elif self.kind == "custom":
            for q in self.custom.neighbors(self.net.scene, p):
                yield pos(q), "custom", None, -1, 0, None
        elif self.kind in ("airflow", "rail"):
            for q, uid, missing in self.net.track_edges.get((self.key, p), ()):
                if missing:
                    self.net.reject(self.key, "requires:" + ",".join(sorted(missing)), p, uid)
                    continue
                yield q, self.kind, uid, -1, 0, self.blocked(p, q)
            # Explicit tracks govern direction and permissions even if the
            # underlying blocks also happen to be vanilla rails.
            if self.kind == "rail" and not self.net.track_cells[self.key]:
                for d, rise in self.rail(p) or ():
                    for dy in (rise, rise - 1):
                        q = add(add(p, STEPS[d]), (0, dy, 0))
                        if ((d + 2) % 4, rise - dy) in (self.rail(q) or ()):
                            yield q, "rail", None, -1, 0, self.blocked(p, q)
        else:
            for i, d in enumerate(DELTAS if self.kind == "swim" else STEPS):
                q = add(p, d)
                if self.kind == "boat" and self.turn:
                    if heading >= 0 and heading != i and (run < self.turn or (heading + 2) % 4 == i):
                        self.net.reject(self.key, "turn", q)
                        continue
                    yield q, "boat", None, i, min(self.turn, run + 1 if heading == i else 1), None
                else:
                    yield q, self.kind, None, -1, 0, None


def _search(net, spec):
    start = net.coordinate(spec["from"])
    goal = net.coordinate(spec["to"])
    first = net.mode(spec["start_mode"])
    end = net.mode(spec["goal_mode"])
    cap = integer(spec.get("limit", 200000), 1, 2000000)
    sequence = items(spec.get("itinerary", []))
    if sequence:
        require(
            sequence[0] == first.key and sequence[-1] == end.key,
            "Itinerary endpoints differ from mode selection",
            "itinerary",
        )
        for ident in sequence:
            net.mode(ident)
    for m, p, reason in ((first, start, "invalid_start"), (end, goal, "invalid_goal")):
        hit = m.valid(p)
        if hit:
            net.reject(m.key, *hit)
            return {"reachable": False, "reason": reason, "visited": 0, "nodes": []}
    vertical = all(m.kind == "swim" for m in net.modes.values()) and not net.known

    def estimate(p):
        return net.heuristic * (
            abs(goal[0] - p[0]) + abs(goal[2] - p[2]) + (abs(goal[1] - p[1]) if vertical else 0)
        )

    seed = (first.key, start, first.air, -1, 0, 0)
    serial = count()
    queue = [(estimate(start), 0, next(serial), seed)]
    parent = {seed: None}
    costs = {seed: 0}
    best_air = {}
    visited = 0
    while queue:
        _, neg, _, state = heapq.heappop(queue)
        key, p, air, heading, run, stage = state
        if -neg != costs[state]:
            continue
        if key == end.key and p == goal and (not sequence or stage == len(sequence) - 1):
            nodes = []
            cursor = state
            while cursor:
                m, point, left, _, _, _ = cursor
                mode = net.modes[m]
                entry = parent[cursor]
                previous, action, link = entry if entry else (None, "start", None)
                node = {
                    "mode": m,
                    "kind": mode.kind,
                    "world": list(net.scene.world(point)),
                    "action": action,
                    "cost": costs[cursor],
                    "eye_height": mode.eye,
                }
                if mode.kind == "inverted":
                    node["body_height"] = mode.body["height"]
                if mode.kind == "swim" and mode.air:
                    node["air"] = left
                if link:
                    node["link"] = link
                nodes.append(node)
                cursor = previous
            nodes.reverse()
            for i, n in enumerate(nodes):
                n["index"] = i
            return {
                "reachable": True,
                "visited": visited,
                "cost": -neg,
                "steps": len(nodes) - 1,
                "nodes": nodes,
            }
        if visited >= cap:
            return {"reachable": False, "reason": "budget", "visited": visited, "nodes": []}
        visited += 1
        mode = net.modes[key]
        # At the same cost and position, more air dominates. Do not let swimming
        # cycles create an unbounded queue of strictly worse breathing states.
        if mode.air:
            ident = (key, p, stage)
            if best_air.get(ident, -1) >= air:
                continue
            best_air[ident] = air

        def offer(dst, q, cost, action, link, new_air, direction, straight, phase, state=state, neg=neg):
            other = (dst, q, new_air, direction, straight, phase)
            g = cost - neg
            if g < costs.get(other, math.inf):
                parent[other] = (state, action, link)
                costs[other] = g
                heapq.heappush(queue, (g + estimate(q), -g, next(serial), other))

        for q, action, uid, direction, straight, hit in mode.moves(p, heading, run):
            hit = hit or mode.valid(q)
            if hit:
                net.reject(key, *hit, uid)
                continue
            remaining = mode.remaining(q, air)
            if remaining < 0:
                net.reject(key, "oxygen", q)
                continue
            offer(key, q, mode.cost, action, uid, remaining, direction, straight, stage)
        for uid, dst, target, offset, action, cost, missing, via in net.outgoing(key, p):
            if sequence and (stage + 1 == len(sequence) or sequence[stage + 1] != dst):
                continue
            if missing:
                net.reject(key, "requires:" + ",".join(sorted(missing)), p, uid)
                continue
            dest = net.modes[dst]
            q = target or add(p, offset)
            hit = dest.valid(q)
            if hit:
                net.reject(dst, *hit, uid)
                continue
            # A declared transition is an explicit mechanism, not free motion.
            # Optional intermediate points must be clear under the source body.
            if any(not net.inside(v) for v in via):
                net.reject(key, "outside", p, uid)
                continue
            if via:
                water = set().union(*(m.water for m in (mode, dest) if m.kind == "swim"))
                hit = next(
                    (h for a, b in pairwise([p, *via, q]) if (h := mode.blocked(a, b, transfer_water=water))),
                    None,
                )
                if hit:
                    net.reject(key, *hit, uid)
                    continue
            left = dest.air
            if mode.kind == dest.kind == "swim" and mode.air and dest.air:
                left = min(dest.air, air)
            offer(dst, q, cost, action, uid, left, -1, 0, stage + 1 if sequence else 0)
    return {"reachable": False, "reason": "disconnected", "visited": visited, "nodes": []}


def audit_journey(scene, spec, *, rules=None, assets=(), output=None):
    """Find one least-cost mixed route. Export an input-verification plan and optional wayfinding views."""
    from .journey_bridge import bridge_plan

    keys(
        spec,
        "format id space from to start_mode goal_mode modes tracks transfers flags limit bounds itinerary guidance dimension",
        "id from to start_mode goal_mode modes",
    )
    require(spec.get("format", FORMAT) == FORMAT, "Expected " + FORMAT, "version")
    require(spec.get("space", "world") in ("local", "world"), "Unknown coordinate space")
    net = _Network(scene, spec, rules)
    result = _search(net, spec)
    legs = []
    for node in result["nodes"]:
        if not legs or node["mode"] != legs[-1]["mode"] or node["action"] not in KINDS:
            legs.append({"mode": node["mode"], "start": node["index"], "entry": node["action"]})
        legs[-1]["end"] = node["index"]
    report = {
        "format": REPORT,
        "id": name(spec["id"]),
        "source": {
            "id": scene.id,
            "revision": scene.project_revision,
            "origin": list(scene.origin),
            "size": list(scene.size),
        },
        "space": "world",
        "request_revision": digest(spec),
        "dimension": resource(spec["dimension"]) if spec.get("dimension") is not None else None,
        "simulation": "geometry",
        "legs": legs,
        "rejected": dict(net.hits),
        "examples": list(net.examples.values()),
        "approximate_collisions": sorted(net.physics.approximate),
        **result,
    }
    report["revision"] = digest(report)
    plan = bridge_plan(report) if result["reachable"] else None
    report["passed"] = result["reachable"]

    def finish(stage):
        if "guidance" in spec and result["reachable"]:
            from .wayfinding import audit_guidance

            options = {"space": spec.get("space", "world"), **mapping(spec["guidance"])}
            guide = audit_guidance(
                scene, report, options, assets=assets, output=stage / "views" if stage else None
            )
            report["guidance"] = guide
            report["passed"] &= guide["passed"]
        if stage:
            from .wayfinding import journey_page

            save(stage / "journey.json", report)
            if plan:
                save(stage / "gamebridge.json", plan)
            save(stage / "index.html", journey_page(report))

    if output is not None:
        with publish(output) as stage:
            finish(stage)
        root = Path(output)
        report["files"] = {"report": str(root / "journey.json"), "viewer": str(root / "index.html")}
        if plan:
            report["files"]["plan"] = str(root / "gamebridge.json")
    else:
        finish(None)
    return report
