"""GameBridge route exchange. Import no game code. A live call only drives an explicitly supplied session."""

from __future__ import annotations

import math
from pathlib import Path

from .common import StudioError, integer, items, load, mapping, number, require, save
from .markers import digest
from .state import add, pos

PLAN = "blockstudio.gamebridge-route/1"
RUN = "blockstudio.gamebridge-run/1"


def _signed(data):
    return {**data, "revision": digest(data)}


def _read(obj, fmt):
    data = load(obj) if isinstance(obj, (str, Path)) else mapping(obj)
    require(data.get("format") == fmt, "Expected " + fmt, "version")
    require(
        data.get("revision") == digest({k: v for k, v in data.items() if k != "revision"}),
        "Plan or receipt changed",
        "revision",
    )
    return data


def _point(v):
    require(len(items(v)) == 3, "Expected three coordinates", "coordinate")
    return tuple(number(n) for n in v)


def _look(a, b):
    dx, dy, dz = (v - u for u, v in zip(a, b))
    return [
        round(math.degrees(math.atan2(-dx, dz)), 4),
        round(-math.degrees(math.atan2(dy, math.hypot(dx, dz))), 4),
    ]


def bridge_plan(journey, output=None):
    """Build a passive plan with continuous world feet, not game commands or inferred origin shifts."""
    from .journey import REPORT

    journey = load(journey) if isinstance(journey, (str, Path)) else mapping(journey)
    require(
        journey.get("format") == REPORT and journey.get("reachable"),
        "A reachable journey is required",
        "journey",
    )
    require(
        journey.get("revision")
        == digest({k: v for k, v in journey.items() if k not in ("revision", "files", "guidance", "passed")}),
        "Journey was changed since search",
        "revision",
    )
    nodes = []
    for i, row in enumerate(journey["nodes"]):
        x, y, z = _point(row["world"])
        feet = [x + 0.5, y - row.get("body_height", 0), z + 0.5]
        node = {k: row[k] for k in ("index", "world", "mode", "kind", "action", "link") if k in row}
        node.update(feet=feet, transfer=bool(i and row["mode"] != nodes[-1]["mode"]))
        if i:
            node["aim"] = _look(nodes[-1]["feet"], feet)
        nodes.append(node)
    result = _signed(
        {
            "format": PLAN,
            "journey": journey["revision"],
            "source": journey["source"],
            "id": journey["id"],
            "dimension": journey["dimension"],
            "space": "world_feet",
            "nodes": nodes,
            "simulated": False,
            "executed": False,
        }
    )
    if output is not None:
        save(output, result)
    return result


def _distance(a, b):
    return math.dist(a, b)


def _near(actual, target, radius):
    return _distance(actual, target) <= radius


def _node_target(node, offset):
    return add(_point(node["feet"]), offset)


def _binding(status):
    return {k: status[k] for k in ("session", "level", "dimension", "observer", "blockOrigin")}


def _attempt(bridge, node, actual, target, previous, first, controls):
    """One short, bounded movement. Re-observe actual feet after every pulse."""
    kind = node["kind"]
    action = node["action"]
    passenger = actual.get("passenger", False)
    if action in controls or kind in controls:
        handler = controls[action] if action in controls else controls[kind]
        handler(bridge, node, actual, target)
        return "handler"
    if (
        node["transfer"]
        and previous.get("kind") in ("boat", "rail")
        and passenger
        and kind not in ("boat", "rail")
    ):
        require(first, "Dismount failed", "dismount")
        bridge.call("input", action="hold", key="sneak", ticks=2)
        return "dismount"
    if kind in ("boat", "rail") and not passenger:
        require(node["transfer"] and action == "board" and first, "No passenger confirmation", "board")
        hit = actual.get("crosshair", {})
        rid = hit.get("type", "").split(":")[-1]
        require(
            hit.get("kind") == "entity"
            and (("boat" in rid or "raft" in rid) if kind == "boat" else "minecart" in rid),
            "Aim at the intended vehicle or register a board handler",
            "board",
            hit=hit,
        )
        bridge.call("input", action="click", button="right", ticks=1)
        return "board"
    if kind in ("rail", "airflow") and not (node["transfer"] and action == "jump"):
        bridge.call("input", action="crosshair")
        return "coast"
    require(
        kind in ("walk", "swim", "boat", "inverted", "airflow"),
        "Register a Python controller for this action",
        "controller",
    )
    feet = actual["worldPos"]
    dx, dy, dz = [q - p for p, q in zip(feet, target)]
    distance = math.hypot(dx, dz)
    yaw, pitch = _look(feet, target)
    if kind == "boat":
        yaw_delta = (yaw - actual["yaw"] + 180) % 360 - 180
        if abs(yaw_delta) > 18:
            bridge.call("input", action="hold", key="right" if yaw_delta > 0 else "left", ticks=2)
            return "steer"
    elif distance > 0.12:
        bridge.call("input", action="aim", yaw=yaw, pitch=pitch if kind == "swim" else 0)
    if kind == "swim" and abs(dy) > 0.38 and abs(dy) > distance and not (dy < 0 and actual.get("onGround")):
        key = "jump" if dy > 0 else "sneak"
        ticks = 4
    else:
        key = "forward"
        ticks = max(1, min(5, round(distance * 3)))
    jump = kind == "walk" and dy > 0.55 and actual.get("onGround") or action == "jump" and first
    if jump:
        bridge.call("input", action="press", key="jump")
    try:
        bridge.call("input", action="hold", key=key, ticks=ticks)
    finally:
        if jump:
            bridge.call("input", action="release", key="jump")
    return key


def follow_route(
    bridge,
    plan,
    *,
    offset=(0, 0, 0),
    execute=False,
    tolerance=0.68,
    attempts=16,
    max_inputs=1000,
    photos=(),
    controls=None,
    output=None,
):
    """Validate binding, then optionally follow an explicitly selected, prepared GameBridge sandbox.
    Offset is a translation of world feet. Never place structures, teleport or reset a world.
    """
    plan = _read(plan, PLAN)
    nodes = items(plan["nodes"])
    require(nodes and all(n["index"] == i for i, n in enumerate(nodes)), "Invalid route index", "route")
    require(type(execute) is bool, "Expected explicit execute flag")
    tolerance = number(tolerance)
    require(0 < tolerance <= 1.5, "Use a radius in (0, 1.5]", "coordinate")
    attempts = integer(attempts, 1, 200)
    max_inputs = integer(max_inputs, 1, 100000)
    offset = pos(offset)
    photos = {integer(i, 0, len(nodes) - 1) for i in items(photos)}
    status = bridge.call("status")
    binding = _binding(status)
    require(
        plan.get("dimension") in (None, status["dimension"]), "Plan and game dimension differ", "dimension"
    )
    targets = [_node_target(n, offset) for n in nodes]

    def observe():
        data = bridge.call("observe", limit=1)
        player = data["player"]
        require(
            data["dimension"] == binding["dimension"] and player["uuid"] == binding["observer"],
            "Observer or dimension changed",
            "context_changed",
        )
        _point(player["worldPos"])
        return player

    start = observe()
    near = _near(start["worldPos"], targets[0], tolerance)
    mounted = bool(start.get("passenger")) == (nodes[0]["kind"] in ("boat", "rail"))
    common = {
        "plan": plan["revision"],
        "binding": binding,
        "offset": list(offset),
        "tolerance": tolerance,
        "start": start["worldPos"],
        "target": list(targets[0]),
        "start_matches": near,
    }
    if not execute:
        return {
            "format": "blockstudio.gamebridge-preflight/1",
            **common,
            "executed": False,
            "nodes": len(nodes),
            "ready": near
            and mounted
            and not start.get("held")
            and start["hp"] > 0
            and not start.get("flying"),
        }
    require(near, "Place the observer at the route start before execution", "start_mismatch", **common)
    require(mounted, "Initial passenger state differs from plan", "mount_mismatch")
    require(not start.get("held"), "Release previously held inputs first", "held_input")
    if output is not None:
        path = Path(output)
        require(not path.exists() and not path.is_symlink(), "Use a new receipt path", "output_conflict")
        path.parent.mkdir(parents=True, exist_ok=True)
    checkpoints = []
    commands = []
    problem = None
    paused = status["frozen"]
    current = start
    i = 0
    try:
        bridge.call("camera", mode="first")
        if paused:
            bridge.call("resume")
        for i, node in enumerate(nodes):
            target = targets[i]
            for turn in range(attempts + 1):
                current = observe()
                require(
                    current["hp"] > 0 and not current.get("flying"),
                    "Observer died or is in free flight",
                    "observer",
                )
                riding = node["kind"] in ("rail", "boat")
                near = _near(current["worldPos"], target, tolerance)
                pending = i and turn == 0 and node["transfer"] and node["action"] in (controls or {})
                if near and bool(current["passenger"]) == riding and not pending:
                    break
                require(i > 0, "Observer moved off start or mount state is wrong", "start_mismatch")
                require(turn < attempts and len(commands) < max_inputs, "Input budget reached", "stalled")
                require(
                    _distance(current["worldPos"], target) <= max(4, math.dist(targets[i - 1], target) + 2),
                    "Player drifted away from the route",
                    "drift",
                )
                key = _attempt(bridge, node, current, target, nodes[i - 1], turn == 0, controls or {})
                commands.append({"index": i, "action": key, "from": current["worldPos"]})
            state = bridge.call("status")
            require(_binding(state) == binding, "Game session, level or origin changed", "context_changed")
            row = {
                "index": i,
                "feet": current["worldPos"],
                "tick": state["tick"],
                "passenger": current["passenger"],
                "server_feet": state["observerWorld"],
                "yaw": current["yaw"],
                "pitch": current["pitch"],
            }
            if i in photos:
                shot = bridge.call("photo", name=f"journey-{i:05}", frames=3)
                row["photo"] = shot.get("path", shot.get("file"))
            checkpoints.append(row)
        confirmation = bridge.call("status")
        require(_binding(confirmation) == binding, "Game session, level or origin changed", "context_changed")
        checkpoints[-1]["server_feet"] = confirmation["observerWorld"]
        require(
            _near(confirmation["observerWorld"], targets[-1], tolerance),
            "Server did not confirm arrival",
            "server_position",
        )
    except (RuntimeError, OSError, ValueError, KeyError, TypeError) as exc:
        problem = exc.as_dict() if isinstance(exc, StudioError) else {"code": "bridge", "message": str(exc)}
        problem.update(index=i, feet=current["worldPos"], target=list(targets[i]))
    finally:
        cleanup = [("input", {"action": "clear"})]
        if paused:
            cleanup.append(("freeze", {}))
        for method, args in cleanup:
            try:
                bridge.call(method, **args)
            except (RuntimeError, OSError, ValueError, KeyError, TypeError) as exc:
                if problem is None:
                    problem = {
                        "code": "cleanup",
                        "message": "Could not restore input or pause state",
                        "index": i,
                        "feet": current["worldPos"],
                        "target": list(targets[i]),
                    }
                problem.setdefault("cleanup", []).append({"method": method, "message": str(exc)})
    result = _signed(
        {
            "format": RUN,
            **common,
            "executed": True,
            "passed": problem is None,
            "checkpoints": checkpoints,
            "pulses": commands,
            "failure": problem,
        }
    )
    if output:
        save(output, result)
    return result


def verify_run(plan, receipt):
    """Check revision, ordered observations and target distances. This checks consistency, not authenticity."""
    plan = _read(plan, PLAN)
    r = _read(receipt, RUN)
    require(r["plan"] == plan["revision"], "Run belongs to another plan", "revision")
    require(r["executed"] and r["passed"] and not r["failure"], "Run is incomplete", "run_failed")
    require(plan["dimension"] in (None, r["binding"]["dimension"]), "Dimension mismatch", "dimension")
    radius = number(r["tolerance"])
    require(
        0 < radius <= 1.5 and len(r["checkpoints"]) == len(plan["nodes"]) > 0,
        "Missing observations",
        "receipt",
    )
    start = _node_target(plan["nodes"][0], pos(r["offset"]))
    require(
        r["start_matches"] and _point(r["target"]) == start and _near(_point(r["start"]), start, radius),
        "Start position outside tolerance",
        "receipt",
    )
    for i, (n, c) in enumerate(zip(plan["nodes"], r["checkpoints"], strict=True)):
        target = _node_target(n, pos(r["offset"]))
        require(
            c["index"] == n["index"] == i
            and (not i or c["tick"] >= r["checkpoints"][i - 1]["tick"])
            and _near(_point(c["feet"]), target, radius)
            and c["passenger"] == (n["kind"] in ("boat", "rail")),
            "Observation mismatch",
            "receipt",
            index=i,
        )
    require(
        _near(_point(r["checkpoints"][-1]["server_feet"]), target, radius),
        "Server arrival outside tolerance",
        "receipt",
    )
    return {"passed": True, "nodes": len(plan["nodes"]), "plan": plan["revision"], "binding": r["binding"]}
