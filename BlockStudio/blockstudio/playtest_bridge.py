"""Opt-in input driver for a prepared, explicitly chosen GameBridge test session."""

from __future__ import annotations

import math
import time
import uuid
from pathlib import Path

from .common import StudioError, integer, number, require, save
from .journey_bridge import _binding, _look, _point, _signed
from .playtest_rules import PURSUIT, RUN, Judge, _angle, _near, route, rules
from .state import pos

BRIDGE_ERRORS = (RuntimeError, OSError, ValueError, KeyError, TypeError, IndexError, AttributeError)


class Sight:
    """Project real poses into the exact source geometry. No screen recognition."""

    def __init__(self, scene, plan, cfg):
        from .physics import Physics
        from .wayfinding import _landmarks

        self.markers = _landmarks(scene, cfg["landmarks"], True, len(plan["nodes"]))
        rays = sum(len(m["points"]) for m in self.markers.values())
        require(
            (1 + math.ceil(cfg["max_ticks"] / cfg["interval"])) * rays <= 500000,
            "Reduce landmark samples or the tick budget",
            "limit",
        )
        self.physics = Physics(scene, movement_only=True)
        self.v = math.tan(math.radians(cfg["fov"] / 2))
        self.h = self.v * cfg["aspect"]
        self.height = cfg["eye_height"]

    def observe(self, row, offset):
        from .wayfinding import _visible

        eye = [a - b for a, b in zip(row["feet"], offset)]
        eye[1] += self.height
        yaw, pitch = math.radians(row["yaw"]), math.radians(row["pitch"])
        forward = [-math.sin(yaw) * math.cos(pitch), -math.sin(pitch), math.cos(yaw) * math.cos(pitch)]
        view = {"eye": eye, "forward": forward}
        results = {}
        for key, marker in self.markers.items():
            if marker["start"] <= row["index"] <= marker["end"]:
                results[key] = _visible(self.physics, view, marker, self.h, self.v, 128)
        return results


def _observation(bridge, binding):
    data = bridge.call("observe", limit=1)
    p = data["player"]
    require(
        data["dimension"] == binding["dimension"] and p["uuid"] == binding["observer"],
        "Observer or dimension changed",
        "context_changed",
    )
    _point(p["worldPos"])
    return p


def _actor(bridge, cfg, binding):
    data = bridge.call("entity", **cfg["target"], client=False, limit=1)
    require(data["dimension"] == binding["dimension"], "Target changed dimension", "context_changed")
    if not data["entities"]:
        return None
    a = data["entities"][0]
    return {
        "uuid": a["uuid"],
        "type": a["type"],
        "feet": list(_point(a["worldPos"])),
        "alive": a["alive"],
        "target": a.get("targetUUID"),
        "ai": a.get("ai"),
        "path_remaining": len(a["path"]) if "path" in a else None,
    }


def _flag(value):
    return value if type(value) is bool else None


def _frame(player, state, index, tick, jumps, auto):
    # verticalCollision also means standing on the floor. Never count that as a head hit.
    head = _flag(player.get("headCollision"))
    if head is None and _flag(player.get("verticalCollisionBelow")) is not None:
        vertical = _flag(player.get("verticalCollision"))
        if vertical is not None:
            head = vertical and not player["verticalCollisionBelow"]
    value = player.get("jumpCount")
    return {
        "tick": tick,
        "server_tick": state["tick"],
        "index": index,
        "feet": list(_point(player["worldPos"])),
        "server_feet": list(_point(state["observerWorld"])),
        "yaw": number(player["yaw"]),
        "pitch": number(player["pitch"]),
        "hp": number(player["hp"]),
        "grounded": player["onGround"],
        "mounted": player["passenger"],
        "flying": player.get("flying", False),
        "sprinting": player.get("sprinting", False),
        "held": sorted(k.removeprefix("key.") for k in player["held"]),
        "jump_inputs": jumps,
        "jump_count": integer(value, 0) if value is not None else None,
        "auto_jump": _flag(player.get("autoJump", auto)),
        "head": head,
        "wall": _flag(player.get("horizontalCollision")),
    }


def _nearby(scene, world):
    if scene is None:
        return []
    base = scene.local(tuple(math.floor(x) for x in world))
    found = []
    for dy in (0, 1, 2, -1):
        for dx, dz in ((0, 0), (1, 0), (-1, 0), (0, 1), (0, -1)):
            p = (base[0] + dx, base[1] + dy, base[2] + dz)
            if cell := scene.grid.get(p):
                if not cell.state.air:
                    found.append(
                        {
                            "world": list(scene.world(p)),
                            "block": str(cell.state),
                            "group": cell.group,
                            "node": cell.node,
                        }
                    )
    return found


def _capture(bridge, stage):
    name = "playtest-" + uuid.uuid4().hex[:12]
    shot = bridge.call("photo", name=name, frames=3)
    path = Path(shot.get("file") or shot["path"])
    require(path.suffix.lower() == ".png" and path.stat().st_size <= 64 << 20, "Invalid screenshot")
    image = path.read_bytes()
    require(image.startswith(b"\x89PNG\r\n\x1a\n"), "Invalid screenshot")
    if stage:
        save(stage / "failure.png", image)
        return "failure.png"
    return str(path)


def _status(bridge, binding):
    state = bridge.call("status")
    require(_binding(state) == binding, "Session, observer, level or coordinates changed", "context_changed")
    return state


def _run(bridge, plan, cfg, offset, judge, sight, status, start, scene, stage):
    binding = _binding(status)
    frames, inputs, cleanup = [], [], []
    failure = None
    old_auto = auto = _flag(start.get("autoJump"))
    restore_auto = False
    tick = jumps = 0
    mode = cfg["mode"]
    hold = set()
    camera = False
    shot = shot_error = None
    player = start
    last_jump = -20
    started = time.monotonic()
    epoch = None

    def elapsed():
        return round((time.monotonic() - started) * 1000)

    def send(action, **args):
        entry = {"tick": tick, "elapsed_ms": elapsed(), "index": judge.index, "action": action, **args}
        inputs.append(entry)
        info = bridge.call("input", action=action, **args)
        entry["sent"] = True
        if "start" in info:
            entry["client_tick"] = info["start"]
        if action == "press":
            hold.add(args["key"])
        elif action == "release":
            hold.discard(args["key"])

    try:
        if not status["frozen"]:
            bridge.call("freeze")
        bridge.call("camera", mode="first")
        camera = True
        if "auto_jump" in cfg:
            if auto is None:
                auto = old_auto = _flag(bridge.call("settings").get("autoJump"))
            if auto is not None and auto != cfg["auto_jump"]:
                restore_auto = True
                auto = _flag(bridge.call("settings", autoJump=cfg["auto_jump"]).get("autoJump"))
        # Align with travel before measuring the entrance. Never aim at a landmark.
        heading = judge.yaw if mode == "forward_only" else _look(*judge.targets[:2])[0]
        send("aim", yaw=heading, pitch=0)
        while True:
            state = _status(bridge, binding)
            if epoch is not None:
                # The client may advance while a stepped server is frozen. Let AI,
                # physics and the player share continuous game time instead.
                due = epoch + min(tick + cfg["interval"], cfg["max_ticks"])
                deadline = time.monotonic() + 5
                while state["tick"] < due:
                    require(
                        not state["frozen"] and time.monotonic() < deadline,
                        "Server clock stopped",
                        "clock_stopped",
                    )
                    time.sleep(0.01)
                    state = _status(bridge, binding)
                tick = state["tick"] - epoch
                if "jump" in hold:
                    send("release", key="jump")
            player = _observation(bridge, binding)
            row = _frame(player, state, judge.index, tick, jumps, auto)
            row["elapsed_ms"] = elapsed()
            hit = player.get("crosshair", {})
            if hit.get("kind") == "block" and "block" in hit:
                row["crosshair"] = {
                    "block": hit.get("type"),
                    "face": hit.get("face"),
                    "world": [a - b for a, b in zip(pos(hit["block"]), offset)],
                }
            if mode in PURSUIT:
                row["actor"] = _actor(bridge, cfg, binding)
            if sight:
                row["sight"] = sight.observe(row, offset)
            frames.append(row)
            failure = judge.sample(row)
            if failure or judge.reached:
                break
            target = judge.targets[judge.index]
            if mode != "forward_only":
                yaw = _look(row["feet"], target)[0]
                if _angle(row["yaw"], yaw) > 1:
                    send("aim", yaw=yaw, pitch=0)
            if "forward" not in hold:
                send("press", key="forward")
            if mode == "sprint" and "sprint" not in hold:
                send("press", key="sprint")
            if (
                mode in ("normal", "sprint", "escape", "chase")
                and target[1] - row["feet"][1] > 0.6
                and row["grounded"]
                and tick - last_jump >= 8
                and cfg.get("max_jumps", 1) > 0
                and jumps < cfg.get("max_jump_inputs", 36000)
            ):
                send("press", key="jump")
                last_jump = tick
                jumps += 1
            if cfg["clock"] == "realtime":
                if epoch is None:
                    epoch = state["tick"]
                    bridge.call("resume")
            else:
                count = min(cfg["interval"], cfg["max_ticks"] - tick)
                result = bridge.step(count, continuous=True)
                tick += integer(result["ticks"], 1, count)
                if "jump" in hold:
                    send("release", key="jump")
    except BRIDGE_ERRORS as exc:
        failure = exc.as_dict() if isinstance(exc, StudioError) else {"code": "bridge", "message": str(exc)}
    finally:
        try:
            send("clear")
        except BRIDGE_ERRORS as exc:
            cleanup.append({"action": "clear", "message": str(exc)})
        if epoch is not None:
            try:
                bridge.call("freeze")
            except BRIDGE_ERRORS as exc:
                cleanup.append({"action": "freeze", "message": str(exc)})
        if (failure or judge.missing or cleanup) and camera and cfg["failure_capture"]["screenshot"]:
            try:
                _status(bridge, binding)
                shot = _capture(bridge, stage)
            except BRIDGE_ERRORS as exc:
                shot_error = str(exc)
        if restore_auto:
            try:
                restored = bridge.call("settings", autoJump=old_auto)
                require(restored.get("autoJump") is old_auto, "Could not confirm auto-jump restoration")
            except BRIDGE_ERRORS as exc:
                cleanup.append({"action": "auto_jump", "message": str(exc)})
        if not status["frozen"]:
            try:
                bridge.call("resume")
            except BRIDGE_ERRORS as exc:
                cleanup.append({"action": "resume", "message": str(exc)})

    if cleanup and not failure:
        failure = {"code": "cleanup"}
    outcome = judge.outcome(failure)
    issue = None
    if outcome != "passed":
        point = list(player["worldPos"])
        world = [a - b for a, b in zip(point, offset)]
        issue = {
            **(failure or {"code": "missing_telemetry"}),
            "index": judge.index,
            "tick": tick,
            "feet": point,
            "world": world,
            "target": judge.targets[judge.index],
            "nearby": _nearby(scene, world),
            "crosshair": frames[-1].get("crosshair") if frames else None,
            "photo": shot,
            "photo_error": shot_error,
        }
    rate = status.get("simulationRate", 20)
    return {
        "format": RUN,
        "plan": plan["revision"],
        "route": plan["id"],
        "source": plan["source"],
        "binding": binding,
        "offset": list(offset),
        "policy": cfg,
        "endpoints": [plan["nodes"][i]["feet"] for i in (0, -1)],
        "executed": True,
        "outcome": outcome,
        "passed": outcome == "passed",
        "reached": judge.reached,
        "metrics": judge.metrics,
        "unverified": sorted(judge.missing),
        "landmarks": judge.visibility,
        "failure": issue,
        "cleanup": cleanup,
        "trace": frames,
        "inputs": inputs,
        "simulation_rate": rate,
        "history_from_ms": max(
            0, inputs[-1]["elapsed_ms"] - 1000 * cfg["failure_capture"]["history_seconds"]
        ),
        "history_from_tick": max(0, tick - math.ceil(rate * cfg["failure_capture"]["history_seconds"])),
    }


def playtest(
    bridge,
    plan,
    spec,
    *,
    offset=(0, 0, 0),
    scene=None,
    execute=False,
    output=None,
    baseline=None,
    max_extra_ticks=None,
):
    """Preflight or drive one prepared session. Execution never places, resets or teleports actors."""
    from .playtest_review import compatible, read_run, regression, write_review
    from .web_io import publish

    require(type(execute) is bool, "Use an explicit execute boolean")
    if max_extra_ticks is not None:
        require(baseline is not None, "max_extra_ticks requires a baseline")
        integer(max_extra_ticks, 0)
    cfg = rules(spec)
    offset = pos(offset)
    plan, points = route(plan, offset)
    if scene is not None:
        require(
            scene.id == plan["source"]["id"] and scene.project_revision == plan["source"]["revision"],
            "Scene differs from route source",
            "revision",
        )
    require(scene is not None or not cfg["landmarks"], "Provide the source scene for sight checks", "scene")
    sight = Sight(scene, plan, cfg) if cfg["landmarks"] else None
    status = bridge.call("status")
    binding = _binding(status)
    require(plan["dimension"] in (None, binding["dimension"]), "Dimension mismatch", "dimension")
    start = _observation(bridge, binding)
    judge = Judge(cfg, points, offset, binding["observer"])
    if baseline is not None:
        baseline = read_run(baseline)
        compatible(
            baseline,
            {
                "route": plan["id"],
                "source": plan["source"],
                "policy": cfg,
                "binding": binding,
                "endpoints": [plan["nodes"][i]["feet"] for i in (0, -1)],
            },
        )
    near = all(_near(p, points[0], cfg["tolerance"]) for p in (start["worldPos"], status["observerWorld"]))
    ready = (
        near and not start["held"] and not start["passenger"] and not start.get("flying") and start["hp"] > 0
    )
    if not execute:
        return {
            "format": "blockstudio.playtest-preflight/1",
            "binding": binding,
            "executed": False,
            "start": start["worldPos"],
            "target": points[0],
            "ready": ready,
            "policy": cfg,
            "plan": plan["revision"],
            "auto_jump": start.get("autoJump"),
            "jump_counter": start.get("jumpCount") is not None,
        }
    require(
        ready,
        "Prepare an unmounted live player with no held keys at the route start",
        "not_ready",
        start=start["worldPos"],
        target=points[0],
    )

    def execute_once(stage):
        report = _run(bridge, plan, cfg, offset, judge, sight, status, start, scene, stage)
        if baseline is not None:
            _, reasons = regression(baseline, report, max_extra_ticks)
            report["regression"] = {
                "baseline": baseline["revision"],
                "max_extra_ticks": max_extra_ticks,
                "regressed": bool(reasons),
                "reasons": reasons,
            }
        return _signed(report)

    if output is None:
        return execute_once(None)
    with publish(output) as stage:
        result = execute_once(stage)
        write_review(stage, result, plan, scene, baseline, max_extra_ticks)
    return result


def playtest_suite(entries, *, execute=False, output=None):
    """Check multiple starts/directions in distinct prepared sessions without moving actors between trials."""
    from .common import items, keys, load

    require(type(execute) is bool and 1 <= len(items(entries)) <= 64, "Use 1–64 playtests")
    checks = []
    for entry in entries:
        keys(entry, "bridge plan spec scene offset baseline max_extra_ticks", "bridge plan spec")
        checks.append(playtest(**entry))
    sessions = [p["binding"]["session"] for p in checks]
    require(len(set(sessions)) == len(sessions), "Each start needs its own prepared session", "session")
    ready = all(p["ready"] for p in checks)
    if not execute:
        return {"ready": ready, "executed": False, "cases": checks}
    require(ready and output, "Prepare all starts and choose an evidence directory", "not_ready")
    root = Path(output)
    root.mkdir(parents=True, exist_ok=False)
    results = []
    for i, entry in enumerate(entries):
        folder = root / f"case-{i:03d}"
        result = playtest(**entry, execute=True, output=folder)
        regression = load(folder / "comparison.json") if entry.get("baseline") is not None else {}
        results.append(
            {
                "id": result["policy"]["id"],
                "mode": result["policy"]["mode"],
                "outcome": result["outcome"],
                "regressed": regression.get("regressed", False),
                "metrics": result["metrics"],
                "file": folder.name + "/run.json",
            }
        )
    summary = {
        "format": "blockstudio.playtest-suite/1",
        "executed": True,
        "cases": results,
        "passed": all(r["outcome"] == "passed" and not r["regressed"] for r in results),
    }
    save(root / "suite.json", summary)
    return summary
