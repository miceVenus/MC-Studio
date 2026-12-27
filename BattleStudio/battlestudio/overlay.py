"""Project recorded world samples on a copy of the camera view. Never modify a client capture."""

from __future__ import annotations

import json
import math
from itertools import pairwise


def project(camera):
    """Minecraft uses a vertical FOV, positive pitch down and positive Z at zero yaw."""
    eye = camera["worldEye"]
    w, h = camera["width"], camera["height"]
    yaw, pitch = map(math.radians, (camera["yaw"], camera["pitch"]))
    sy, cy = math.sin(yaw), math.cos(yaw)
    sp, cp = math.sin(pitch), math.cos(pitch)
    focal = h * 0.5 / math.tan(math.radians(camera["fov"]) * 0.5)

    def pixel(point):
        x, y, z = (p - e for p, e in zip(point, eye, strict=True))
        forward = z * cy - x * sy
        depth = forward * cp - y * sp
        if depth < 0.05:
            return None
        return [
            round(w * 0.5 - focal * (x * cy + z * sy) / depth, 2),
            round(h * 0.5 - focal * (y * cp + forward * sp) / depth, 2),
        ]

    return pixel


def distance(p, a, b):
    v = [y - x for x, y in zip(a, b, strict=True)]
    length = sum(i * i for i in v)
    if not length:
        return math.dist(p, a)
    t = max(
        0, min(1, sum((y - x) * z for x, y, z in zip(a, p, v, strict=True)) / length)
    )
    return math.dist(p, [x + t * z for x, z in zip(a, v, strict=True)])


def overlay(shot, warning, judgements):
    camera = shot["client"]
    if (
        not {"worldEye", "width", "height", "eye", "fov", "yaw", "pitch"}
        <= camera.keys()
    ):
        return
    pixel = project(camera)
    origin = [w - r for w, r in zip(camera["worldEye"], camera["eye"], strict=True)]
    contact = warning["contact"]
    path = contact["path"]
    radius = contact["radius"]
    if len(path) < 2:
        return
    y = warning["aim"][1] + 0.075
    ground = [pixel([x, y, z]) for x, _, z in path]
    trajectory = list(map(pixel, path))
    if None in ground or None in trajectory:
        return
    rings = []
    for index in sorted({round(i * (len(path) - 1) / 5) for i in range(6)}):
        x, _, z = path[index]
        ring = [
            pixel(
                [
                    x + radius * math.cos(j * math.tau / 36),
                    y,
                    z + radius * math.sin(j * math.tau / 36),
                ]
            )
            for j in range(36)
        ]
        if None not in ring:
            rings.append(ring)
    players = []
    for name, actor in shot["server"].items():
        if actor.get("type") != "minecraft:player" or not actor.get("box"):
            continue
        box = actor["box"]
        midpoint = [
            (a + b) / 2 + c for a, b, c in zip(box[:3], box[3:], origin, strict=True)
        ]
        delta = min(distance(midpoint, a, b) for a, b in pairwise(path))
        if not pixel(midpoint):
            continue
        outcome = judgements.get(actor["uuid"])
        players.append(
            {
                "name": name,
                "pixel": pixel(midpoint),
                "distance": round(delta, 5),
                "inRange": delta <= radius,
                "tipDistance": round(math.dist(midpoint, path[-1]), 5),
                "outcome": outcome["result"] if outcome else None,
                "outcomeTick": outcome["tick"] if outcome else None,
            }
        )
    return {
        "width": camera["width"],
        "height": camera["height"],
        "actor": warning["actor"],
        "cast": warning["cast"],
        "volume": warning["cue"]["volume"],
        "radius": radius,
        "trajectory": trajectory,
        "ground": ground,
        "rings": rings,
        "players": players,
    }


def collect(path, events):
    file = path / "state.json"
    if not file.exists():
        return {}
    active = {}
    windows = []

    def key(data):
        return data.get("entityUUID"), data.get("cast")

    for t, event, actor, d in events:
        cue = d.get("cue", {})
        k = key(d)
        if (
            event == "timeline"
            and cue.get("action") == "warning"
            and d.get("contact", {}).get("kind") == "sweep"
            and d.get("aim")
        ):
            data = {
                "start": t,
                "end": math.inf,
                "warning": {**d, "actor": actor},
                "judgements": {},
            }
            active[k] = data
            windows.append(data)
        elif k in active:
            data = active[k]
            if event == "timeline" and cue.get("action") == "damage":
                data["end"] = t
            if event in {
                "skill.cancel",
                "animation.cancel",
                "skill.unload",
                "animation.unload",
            }:
                data["end"] = min(t - 1, data["end"])
            if event == "hit.check":
                data["judgements"][d["victim"]] = {"result": d["result"], "tick": t}
    if not windows:
        return {}
    state = json.loads(file.read_bytes())
    shots = list(state.get("frames", {}).values())
    for view in state.get("views", {}).values():
        shots.extend(view.values())
    overlays = {}
    for shot in shots:
        for window in windows:
            if window["start"] <= shot["tick"] <= window["end"]:
                view = overlay(shot, window["warning"], window["judgements"])
                if view:
                    overlays.setdefault(shot["file"], []).append(view)
    return overlays
