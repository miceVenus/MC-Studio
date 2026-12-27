"""Layered motion in local bone space. A transition captures the displayed pose, even mid-fade."""

from __future__ import annotations

from .pose import sample_deltas
from .procedural import Motion, animate, compile_procedures, preview_signals
from .schema import keys, number, require, valid_name

__all__ = ["Motion", "bake", "compile_graph", "edge_for", "layers_at"]

REST = [0] * 6 + [1] * 3
BLEND = "__motion"


def compile_graph(rig, doc):
    keys(
        doc,
        "initial states transitions preview"
        + (" procedures" if "procedures" in doc else ""),
        "motion",
    )
    names = [b["name"] for b in rig["bones"]]
    lookup = set(names)
    states = doc["states"]
    require(
        isinstance(states, dict)
        and 1 <= len(states) <= 128
        and doc["initial"] in states,
        "Invalid states or initial state",
    )
    result = {"initial": doc["initial"], "states": {}, "transitions": []}
    for name, layers in states.items():
        valid_name(name, "state")
        require(
            isinstance(layers, list) and 1 <= len(layers) <= 16,
            "Expected 1..16 layers for " + name,
        )
        out = result["states"][name] = []
        for layer in layers:
            require(
                isinstance(layer, dict)
                and set(layer)
                <= {
                    "clip",
                    "weight",
                    "mode",
                    "mask",
                    "subtree",
                    "speed",
                    "clock",
                    "look",
                    "offset",
                    "scale",
                },
                "Invalid layer in " + name,
            )
            clip = layer.get("clip")
            require(
                clip in rig["clips"]
                or (clip is None and set(layer) & {"look", "offset", "scale"}),
                "Unknown or empty layer in " + name,
            )
            roots = layer.get("mask", names)
            require(
                isinstance(roots, list) and roots and set(roots) <= lookup,
                "Unknown bone mask in " + name,
            )
            include = set(roots)
            require(
                type(layer.get("subtree", False)) is bool, "subtree must be boolean"
            )
            if layer.get("subtree"):
                for b in rig["bones"]:
                    if b["parent"] in include:
                        include.add(b["name"])
            weight, speed = layer.get("weight", 1), layer.get("speed", 1)
            number(weight, 0, 1, "weight")
            number(speed, 0, 16, "speed")
            mode, clock = layer.get("mode", "add"), layer.get("clock", "state")
            require(
                mode in ("add", "override") and clock in ("state", "global"),
                "Use add/override and state/global",
            )
            extra = {}
            for key, default, lo, hi in (
                ("look", [0, 0], -2, 2),
                ("offset", [0] * 6, -360, 360),
                ("scale", [1] * 3, 0, 8),
            ):
                vec = layer.get(key, default)
                require(
                    isinstance(vec, list) and len(vec) == len(default), "Invalid " + key
                )
                for n in vec:
                    number(n, lo, hi, key)
                extra[key] = vec
            out.append(
                dict(
                    clip=clip,
                    weight=weight,
                    speed=speed,
                    mode=mode,
                    clock=clock,
                    mask=sorted(include),
                    **extra,
                )
            )
    edges = set()
    require(
        isinstance(doc["transitions"], list) and len(doc["transitions"]) <= 512,
        "Invalid transitions",
    )
    for row in doc["transitions"]:
        keys(row, "from on to fade", "transition")
        valid_name(row["on"], "trigger")
        edge = (row["from"], row["on"])
        require(
            edge not in edges
            and (edge[0] == "*" or edge[0] in states)
            and row["to"] in states,
            "Duplicate or unknown transition",
        )
        edges.add(edge)
        number(row["fade"], 0, 1200, "fade", integer=True)
        result["transitions"].append(row.copy())
    preview = doc["preview"]
    keys(
        preview,
        "length events yaw pitch" + (" samples" if "samples" in preview else ""),
        "preview",
    )
    number(preview["length"], 1, 2400, "length", integer=True)
    require((preview["length"] + 1) * len(names) <= 160000, "Preview too large")
    number(preview["yaw"], -180, 180, "yaw")
    number(preview["pitch"], -90, 90, "pitch")
    require(isinstance(preview["events"], list), "Expected preview.events")
    state = result["initial"]
    previous = -1
    for event in preview["events"]:
        keys(event, "tick trigger", "preview event")
        number(event["tick"], previous + 1, preview["length"], "tick", integer=True)
        previous = event["tick"]
        state = edge_for(result, state, event["trigger"])["to"]
    if "procedures" in doc:
        result["procedures"] = compile_procedures(rig, doc)
    if "samples" in preview:
        preview_signals(preview, rig)
    return result


def edge_for(graph, state, trigger):
    for key in (state, "*"):
        for row in graph["transitions"]:
            if row["from"] == key and row["on"] == trigger:
                return row
    raise ValueError(f"No transition for {state} on {trigger}")


def layers_at(rig, layers, elapsed, tick, yaw, pitch, inputs=None):
    pose = {bone["name"]: REST.copy() for bone in rig["bones"]}
    for layer in layers:
        weight = layer["weight"]
        clip = rig["clips"].get(layer["clip"])
        t = (tick if layer["clock"] == "global" else elapsed) * layer["speed"]
        if clip:
            t = t % clip["length"] if clip["loop"] else min(t, clip["length"])
        for name in layer["mask"]:
            v = REST.copy()
            if clip:
                value = sample_deltas(
                    clip,
                    name,
                    t,
                    {
                        "life_time": tick / 20,
                        "head_y_rotation": yaw,
                        "head_x_rotation": pitch,
                        **(inputs or {}),
                    },
                )
                v[: len(value)] = value
            for i, delta in enumerate(layer["offset"]):
                v[i] += delta
            v[4] += yaw * layer["look"][0]
            v[3] += pitch * layer["look"][1]
            for i, scale in enumerate(layer["scale"]):
                v[6 + i] *= scale
            out = pose[name]
            for i, x in enumerate(v):
                out[i] += weight * (
                    x - (out[i] if layer["mode"] == "override" else REST[i])
                )
            for i in range(6, 9):
                out[i] = max(0.0001, out[i])
    return pose


def bake(rig, doc):
    graph = compile_graph(rig, doc)
    preview = doc["preview"]
    triggers = {e["tick"]: e["trigger"] for e in preview["events"]}
    tracks = {b["name"]: [] for b in rig["bones"]}
    state = graph["initial"]
    start = fade = 0
    old = None
    events = []
    labels = []

    signals = preview_signals(preview, rig)

    def turn_at(t):
        return signals[max(0, min(len(signals) - 1, int(t)))].get("yaw_speed", 0)

    def current(t):
        q = signals[t]
        pose = layers_at(
            rig,
            graph["states"][state],
            t - start,
            t,
            q["head_y_rotation"],
            q["head_x_rotation"],
            q,
        )
        if fade and t - start < fade:
            u = (t - start) / fade
            for name, v in pose.items():
                pose[name] = [
                    a + (b - a) * u for a, b in zip(old[name], v, strict=True)
                ]
        return pose

    for tick in range(preview["length"] + 1):
        if tick in triggers:
            old = current(tick)
            edge = edge_for(graph, state, triggers[tick])
            start, state, fade = tick, edge["to"], edge["fade"]
            events.append(
                {
                    "tick": tick,
                    "track": "marker",
                    "action": f"{edge['on']} → {state} · {fade} T",
                    "id": f"state_{tick}",
                }
            )
        elif not tick:
            events.append(
                {"tick": 0, "track": "marker", "action": state, "id": "initial"}
            )
        labels.append(
            {
                "state": state,
                "weight": round(min(1, (tick - start) / fade), 4) if fade else 1,
                "layers": [r["clip"] or "pose" for r in graph["states"][state]],
            }
        )
        pose = animate(
            rig,
            current(tick),
            graph.get("procedures", []),
            tick,
            state,
            signals[tick],
            turn_at,
        )
        for bone, values in pose.items():
            tracks[bone].append([tick, *[round(n, 6) for n in values]])
    return (
        {
            "length": preview["length"],
            "loop": False,
            "curve": "linear",
            "tracks": tracks,
        },
        events,
        labels,
    )
