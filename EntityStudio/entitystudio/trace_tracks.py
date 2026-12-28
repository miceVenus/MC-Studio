"""Bounded world tracks, in simulation ticks. A pose change is a step, not a morph."""

from __future__ import annotations

from bisect import bisect_right
from itertools import product

from .schema import number, require

HEIGHT = {"standing": 1.8, "crouching": 1.5, "swimming": 0.6}
MAX_PLAYERS = 512


def fields(obj, allowed, label):
    require(
        isinstance(obj, dict) and obj.keys() <= set(allowed.split()),
        f"Unexpected fields in {label}; expected {allowed}",
    )


def vector(value, label="position", n=3):
    require(isinstance(value, list) and len(value) == n, f"{label} expects {n} numbers")
    for x in value:
        number(x, -60000000, 60000000, label)
    return value


def mix(a, b, f):
    return [x + (y - x) * f for x, y in zip(a, b, strict=True)]


def _times(frames, length):
    require(isinstance(frames, list) and 1 <= len(frames) <= 12000, "Expected a nonempty movement list")
    ticks = []
    for row in frames:
        require(isinstance(row, dict), "Invalid keyframe")
        t = row.get("tick")
        number(t, 0, length, "tick")
        require(not ticks or ticks[-1] < t, "Movement ticks must increase strictly")
        ticks.append(t)
    return ticks


def _pair(rows, times, t):
    i = bisect_right(times, t) - 1
    if i < 0 or i == len(times) - 1:
        row = rows[max(i, 0)]
        return row, row, 0.0
    return rows[i], rows[i + 1], (t - times[i]) / (times[i + 1] - times[i])


class RootTrack:
    def __init__(self, frames, length):
        self.times = _times(frames, length)
        self.frames = frames
        for row in frames:
            fields(row, "position yaw tick aim", "movement")
            vector(row.get("position"))
            number(row.get("yaw"), -1e6, 1e6, "body yaw")
            require(("aim" in row) == ("aim" in frames[0]), "Provide aim at all keyframes or none")
            if "aim" in row:
                vector(row["aim"], "aim")

    def at(self, t):
        a, b, u = _pair(self.frames, self.times, t)
        delta = (b["yaw"] - a["yaw"] + 180) % 360 - 180
        if delta == -180 and b["yaw"] > a["yaw"]:
            delta = 180
        return (
            mix(a["position"], b["position"], u),
            a["yaw"] + u * delta,
            mix(a["aim"], b["aim"], u) if "aim" in a else None,
        )


def player_box(feet, pose):
    x, y, z = feet
    return [x - 0.3, y, z - 0.3, x + 0.3, y + HEIGHT[pose], z + 0.3]


class PlayerTrack:
    def __init__(self, config, length):
        fields(config, "id movement position pose box", "player")
        self.name = config.get("id", "player")
        require(isinstance(self.name, str) and 0 < len(self.name) <= 90, "Invalid player ID")
        require(
            "movement" not in config or not config.keys() & {"box", "position"},
            "Use a track or a fixed player",
        )
        rows = config.get("movement", [{k: v for k, v in config.items() if k != "id"} | {"tick": 0}])
        self.times = _times(rows, length)
        self.frames = []
        self.measured = "box" in rows[0]
        pose = config.get("pose", "standing")
        for frame in rows:
            if self.measured:
                fields(frame, "tick box", "recorded player")
                box = vector(frame.get("box"), "box", 6)
                require(all(box[i] < box[i + 3] for i in range(3)), "Empty or inverted player AABB")
                self.frames.append((box, None))
            else:
                fields(frame, "tick position pose", "player movement")
                pose = frame.get("pose", pose)
                require(pose in HEIGHT, "Unknown player pose")
                self.frames.append((vector(frame.get("position")), pose))

    def at(self, t, *, before=False):
        (a, pose), (b, _), u = _pair(self.frames, self.times, t)
        value = mix(a, b, u)
        if self.measured:
            return value
        if before:
            i = bisect_right(self.times, t) - 1
            if i > 0 and self.times[i] == t:
                pose = self.frames[i - 1][1]
        return player_box(value, pose)


def players(plan, length):
    require(not ("player" in plan and "players" in plan), "Choose player or players")
    specs = [plan["player"]] if "player" in plan else plan.get("players", [])
    require(isinstance(specs, list) and len(specs) <= MAX_PLAYERS, "Invalid players list")
    tracks = [PlayerTrack(s, length) for s in specs]
    cells = []
    if "grid" in plan:
        g = plan["grid"]
        fields(g, "origin nx nz spacing pose", "grid")
        x, y, z = vector(g.get("origin"), "grid origin")
        for k in ("nx", "nz"):
            number(g.get(k), 1, MAX_PLAYERS, k, integer=True)
        spacing = g.get("spacing", 1)
        number(spacing, 0.01, 200, "grid spacing")
        require(len(specs) + g["nx"] * g["nz"] <= MAX_PLAYERS, "Too many grid players")
        for j, i in product(range(g["nz"]), range(g["nx"])):
            name = f"grid-{i}-{j}"
            feet = [x + i * spacing, y, z + j * spacing]
            tracks.append(
                PlayerTrack({"id": name, "position": feet, "pose": g.get("pose", "standing")}, length)
            )
            cells.append({"id": name, "position": feet, "i": i, "j": j})
    require(
        tracks and len({p.name for p in tracks}) == len(tracks), "Supply a player, unique players or grid"
    )
    return tracks, cells
