"""Read-only pose adapter. Shared event times come from the caller, never from a host mod."""

from __future__ import annotations

import math
from bisect import bisect_right

from . import trace_evidence
from .combat_view import NEAR, perspective
from .geometry import add, binding, dot, mul, scaled, sub
from .pose import matrices, rotation, transform
from .schema import number, require, revision, validate
from .timeline import schedule
from .trace_tracks import RootTrack, fields, vector

FORMAT = "entitystudio.joint/1"
STILL = [{"tick": 0, "position": [0, 0, 0], "yaw": 0}]
SPACE = {
    "world": "blocks",
    "model": "pixels, 16 per block",
    "basis": "columns, +Y up, +Z forward",
    "yaw": "degrees, positive toward -X",
    "screen": "top-left pixels, vertical FOV in degrees",
}


def lens(camera, position, yaw, size):
    """Convert a fixed world-space camera to the root-local WebGL frame."""
    fields(camera, "eye target fov", "camera")
    eye, aim = vector(camera["eye"]), vector(camera["target"])
    number(camera["fov"], 1, 179.99, "fov")
    inv = rotation([0, yaw, 0])

    def local(p):
        return transform(inv, sub(p, position))

    visual, _ = perspective(local(eye), local(aim), camera["fov"])
    _, (_, forward, right, up, _) = _projection(eye, aim, camera["fov"])
    visual["basis"] = [transform(inv, a) for a in (right, up, scaled(forward, -1))]
    delta = sub(eye, position)
    return {
        "camera": camera,
        "resolution": list(size),
        "lens": visual,
        "forward": list(forward),
        "right": list(right),
        "up": list(up),
        "horizontal": math.hypot(delta[0], delta[2]),
        "distance": math.hypot(*delta),
        "eyeHeight": delta[1],
    }


def _projection(eye, target, fov):
    visual, (origin, forward, right, up, tangent, _) = perspective(eye, target, fov)
    if abs(forward[1]) >= 0.999:
        r = [forward[1], -forward[0], 0]
        right = scaled(r, 1 / math.hypot(*r))
        x, y, _ = right
        a, b, c = forward
        up = (y * c, -x * c, x * b - y * a)
    return visual, (origin, forward, right, up, tangent)


def project(view, p):
    camera = view["camera"]
    v = sub(p, camera["eye"])
    depth = dot(v, view["forward"])
    if depth < NEAR:
        return None
    w, h = view["resolution"]
    k = 0.5 * h / math.tan(math.radians(camera["fov"]) * 0.5) / depth
    return [w / 2 + k * dot(v, view["right"]), h / 2 - k * dot(v, view["up"])]


def reproject(frame, camera, size):
    """Reuse one pose for an arbitrary number of locked views."""
    view = lens(camera, frame["origin"], frame["yaw"], size)

    def nodes(key):
        return {k: {**p, "screen": project(view, p["pos"])} for k, p in frame[key].items()}

    return {**frame, "view": view, "bones": nodes("bones"), "sockets": nodes("sockets")}


def _convert(t, knots):
    i = min(len(knots) - 2, max(0, bisect_right(knots, (t, math.inf)) - 1))
    (a, x), (b, y) = knots[i : i + 2]
    return x + (t - a) * (y - x) / (b - a)


def _tick(t, label):
    number(t, 0, 12000, label, integer=True)
    return t


class JointSampler:
    """Random-access clip sequence. Segment boundaries and named windows are half-open."""

    def __init__(self, data, plan, *, capture=None):
        validate(data)
        fields(
            plan,
            "format segments events windows bones sockets movement camera identity sceneStart clockRevision lock volume",
            "joint plan",
        )
        require(plan.get("format", FORMAT) == FORMAT, "Unsupported joint format")
        self.data = data
        self.source = revision(data)
        self.events = plan.get("events", {})
        require(isinstance(self.events, dict), "Expected a flat map of resolved ticks")
        for name, t in self.events.items():
            _tick(t, name)
        self.clock = plan.get("clockRevision") or revision(self.events)
        self.plan = plan
        self.identity = plan.get("identity", {})
        fields(self.identity, "scene actor cast dimension startGameTime skill", "identity")
        if "startGameTime" in self.identity:
            number(self.identity["startGameTime"], 0, 2**53 - 1, "startGameTime", integer=True)
        self.scene_start = _tick(plan.get("sceneStart", 0), "sceneStart")
        self.bones = plan.get("bones", [b["name"] for b in data["bones"]])
        require(
            isinstance(self.bones, list) and set(self.bones) <= {b["name"] for b in data["bones"]},
            "Unknown pose bone",
        )
        self.sockets = plan.get("sockets", list(data.get("sockets", {})))
        require(
            isinstance(self.sockets, list) and set(self.sockets) <= data.get("sockets", {}).keys(),
            "Unknown socket",
        )
        self.windows = {}
        for name, pair in plan.get("windows", {}).items():
            require(isinstance(pair, list) and len(pair) == 2, "Expected two event names")
            a, b = map(self.resolve, pair)
            require(a < b, "Empty window " + name)
            self.windows[name] = (a, b)
        self.segments = []
        self.timeline = [
            {"id": name, "tick": t, "source": "events/" + name} for name, t in self.events.items()
        ]
        end = 0
        for seg in plan["segments"]:
            fields(seg, "clip start markers", "segment")
            clip = seg["clip"]
            schedule_ = schedule(data, clip)
            start = self.resolve(seg.get("start", end))
            require(start == end, "Segments must start at 0 and meet without gaps")
            end = start + schedule_["length"]
            markers = {e["id"]: e["tick"] for e in schedule_["events"] if e["track"] == "marker"}
            anchors = {start: 0, end: end - start}
            bindings = seg.get("markers", {})
            require(
                isinstance(bindings, dict) and bindings.keys() <= markers.keys(),
                "Unknown local marker in " + clip,
            )
            require(
                all(isinstance(k, str) for k in bindings.values()), "Bind markers to resolved event names"
            )
            for name, t in markers.items():
                if name in self.events and name not in bindings:
                    require(
                        self.events[name] == start + t,
                        f"Conflicting events/{name} and timelines/{clip}/{name}. Bind the marker explicitly.",
                    )
                dest = self.resolve(bindings[name]) if name in bindings else start + t
                require(start <= dest <= end and anchors.get(dest, t) == t, "Conflicting marker " + name)
                anchors[dest] = t
            knots = sorted(anchors.items())
            orig = [(t, d) for d, t in knots]
            require(all(a[0] < b[0] for a, b in zip(orig, orig[1:])), "Retiming reverses or splits markers")
            for e in schedule_["events"]:
                local = e["tick"]
                self.timeline.append(
                    {
                        **e,
                        "clip": clip,
                        "localTick": local,
                        "tick": math.floor(0.5 + _convert(local, orig)),
                        "source": f"timelines/{clip}/{e['id']}",
                    }
                )
            self.segments.append((start, clip, knots))
        require(self.segments and end <= 12000, "Expected a sequence of 1..12000 ticks")
        require(all(b <= end for _, b in self.windows.values()), "Window exceeds the pose sequence")
        self.length = end
        self.timeline.sort(key=lambda e: e["tick"])
        self.observed = {}
        self.evidence = {"status": "untested"}
        movement = plan.get("movement", STILL)
        if capture is not None:
            fields(capture, "clockRevision trace", "evidence envelope")
            require(capture.get("clockRevision") == self.clock, "Capture clock revision mismatch")
            doc = capture["trace"]
            require(doc.get("revision") == self.source, "Capture model revision mismatch")
            cfg, self.observed, meta = trace_evidence.merge(
                {}, [doc], data, self.segments[0][1], end, plan.get("volume")
            )
            require(
                all(self.identity.get(k) == meta["identity"][k] for k in trace_evidence.IDENTITY),
                "Capture identity mismatch",
            )
            movement = cfg.get("movement", movement)
            self.evidence = {
                **meta,
                "status": "insufficient" if meta["warnings"] or not doc.get("hits") else "observed",
                "captureRevision": revision(capture),
            }
        self.track = RootTrack(movement, end)
        self.lock = None
        if "lock" in plan:
            spec = plan["lock"]
            fields(spec, "event offset range", "ray lock")
            t = self.resolve(spec["event"])
            require(t <= end, "Ray lock outside sequence")
            pos, yaw, aim = self.track.at(t)
            require(aim is not None, "Supply the target at lock via movement.aim")
            origin = add(pos, transform(rotation([0, -yaw, 0]), vector(spec["offset"])))
            number(spec["range"], 0.001, 10000, "range")
            require(math.dist(origin, aim) > 1e-6, "Target coincides with ray source")
            self.lock = dict(
                tick=t,
                origin=origin,
                aim=aim,
                range=spec["range"],
                direction=scaled(sub(aim, origin), 1 / math.dist(origin, aim)),
                source="planned",
            )

    def resolve(self, key):
        if isinstance(key, str):
            require(key in self.events, "Unresolved event " + key)
            return self.events[key]
        return _tick(key, "time")

    def sample(self, t, *, camera=None, size=(960, 540)):
        number(t, 0, self.length, "skill tick")
        start, clip, knots = next(s for s in reversed(self.segments) if s[0] <= t)
        local = _convert(t, knots)
        origin, yaw, aim = self.track.at(t)
        axes = rotation([0, -yaw, 0])
        world = matrices(self.data, clip, local)
        camera = camera or self.plan.get("camera")

        def node(p, frame):
            pos = add(origin, scaled(transform(axes, p), 1 / 16))
            basis = mul(axes, frame)
            return {
                "modelPx": p,
                "modelAxes": frame,
                "pos": pos,
                "axes": basis,
                "forward": basis[2],
                "screen": None,
            }

        bones = {name: node(*world[name]) for name in self.bones}
        sockets = {name: node(*binding(self.data, name, world)) for name in self.sockets}
        game_start = self.identity.get("startGameTime")
        frame = {
            "tick": t,
            "skillTick": t,
            "partial": t - math.floor(t),
            "sceneTick": t + self.scene_start,
            "gameTime": game_start + math.floor(t) if game_start is not None else None,
            "clip": clip,
            "clipTick": t - start,
            "poseTick": local,
            "origin": origin,
            "yaw": yaw,
            "aim": aim,
            "sockets": sockets,
            "bones": bones,
            "view": None,
            "events": [e for e in self.timeline if e["tick"] == t],
            "active": [k for k, (a, b) in self.windows.items() if a <= t < b],
            "ray": self.lock if self.lock and t >= self.lock["tick"] else None,
            "observations": self.observed.get(round(t, 9), []),
        }
        return reproject(frame, camera, size) if camera else frame

    def at(self, t):
        """Combat Trace wire representation for consumers of rig columns in blocks per pixel."""
        frame = self.sample(t)
        frame["position"] = frame["origin"]
        frame["rig"] = [[p["pos"], *[scaled(a, 1 / 16) for a in p["axes"]]] for p in frame["bones"].values()]
        return frame

    def batch(self, ticks, *, size=(960, 540)):
        require(1 <= len(ticks) <= 12001, "Expected 1..12001 samples")
        return {
            "format": FORMAT,
            "entity": self.data["id"],
            "revision": self.source,
            "planRevision": revision(self.plan),
            "clockRevision": self.clock,
            "space": SPACE,
            "identity": self.identity,
            "events": self.timeline,
            "windows": self.windows,
            "evidence": self.evidence,
            "frames": [self.sample(t, size=size) for t in ticks],
        }
