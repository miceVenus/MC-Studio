"""Bounded client actions. Inspect the authoritative player at explicit simulation boundaries."""

import math
import time

from .plans import check_action as validate


def matches(c, p):
    def test(k, v):
        if k == "any":
            return any(matches(x, p) for x in v)
        if k == "all":
            return all(matches(x, p) for x in v)
        if k == "not":
            return not matches(v, p)
        if k == "region":
            return all(a <= x <= b for a, b, x in zip(*v, p["worldPos"]))
        if k == "y_lte":
            return p["worldPos"][1] <= v
        if k == "y_gte":
            return p["worldPos"][1] >= v
        if k == "grounded":
            return p["onGround"] == v
        if k == "target_dead":
            return p["target"]["dead"] == v
        return p.get(k) == v

    return all(test(k, v) for k, v in c.items())


def perform(b, spec):
    validate(spec)
    keys = spec.get("keys", [])
    target = spec.get("target")
    limit = spec.get("ticks", 400)
    interval = spec.get("interval", 1)
    start = time.monotonic()
    result = {"ok": False, "trajectory": [], "ticks": 0, "reason": "tick_timeout"}
    bound = None
    last_move = 0
    stationary = None
    next_attack = 0
    aimed_dimension = None
    stable = None
    try:
        b.call("freeze")
        while True:
            p = b.call("probe", **({"target": target} if target else {}))
            n = result["ticks"]
            result["trajectory"].append(dict(p, elapsed=n))
            if not p["alive"]:
                result["reason"] = "player_dead"
                break
            if target:
                entity = p.get("target")
                if not entity or not (entity["loaded"] or entity["dead"]):
                    result["reason"] = "target_unloaded"
                    break
                if bound and entity["uuid"] != bound:
                    result["reason"] = "target_replaced"
                    break
                bound = entity["uuid"]
            if time.monotonic() - start >= spec.get("seconds", max(60, limit)):
                result["reason"] = "wall_timeout"
                break
            if matches(spec["until"], p):
                if stable is None:
                    stable = n
                if n - stable + 1 >= spec.get("stable", 1):
                    result.update(ok=True, reason="matched")
                    break
            else:
                stable = None
            if n >= limit:
                break
            if (
                stationary is None
                or stationary["dimension"] != p["dimension"]
                or math.dist(stationary["worldPos"], p["worldPos"]) > 0.05
            ):
                last_move = n
                stationary = p
            if "stuck" in spec and n - last_move >= spec["stuck"]:
                result["reason"] = "no_movement"
                break
            if p["ready"]:
                if spec.get("aim") and not p["target"]["dead"]:
                    b.call("input", action="aim", target=target)
                if aimed_dimension != p["dimension"] and (
                    "yaw" in spec or "pitch" in spec
                ):
                    aimed_dimension = p["dimension"]
                    b.call(
                        "input",
                        action="aim",
                        **{k: spec[k] for k in ("yaw", "pitch") if k in spec},
                    )
                for key in keys:
                    mapping = "key." + key.removeprefix("key.")
                    repeat = (
                        mapping == "key.attack"
                        and n >= next_attack
                        and ("attackEvery" in spec or spec.get("aim"))
                    )
                    if mapping not in p.get("held", []) or repeat:
                        b.call("input", action="press", key=key)
                        if mapping == "key.attack":
                            next_attack = n + spec.get("attackEvery", 12)
            step = min(interval, limit - n)
            done = b.step(step, continuous=True)["ticks"]
            if not 0 < done <= step:
                raise ValueError("World did not advance")
            result["ticks"] += done
    except (RuntimeError, OSError, ValueError) as exc:
        result.update(reason="bridge_error", error=str(exc))
    finally:
        if keys:
            try:
                b.call("input", action="clear")
                result["released"] = True
            except (RuntimeError, OSError, ValueError) as exc:
                result.update(ok=False, released=False, releaseError=str(exc))
        result["seconds"] = round(time.monotonic() - start, 3)
    return result
