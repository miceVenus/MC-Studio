"""Offline planning for gamebridge.take/1. Times are relative to a single cast."""

from __future__ import annotations

import hashlib
import json
import math
import re
from pathlib import Path

from .plans import load_document

DISTANCES = (5, 15, 30, 60)
CASES = ("T1", "T2", "T3", "T4", "T5-before", "T5-after")
MODES = ("material", "combat", "performance")


class TakeError(ValueError):
    def __init__(self, code, path, actual, expected, hint=None):
        self.issue = dict(
            code=code,
            path=path,
            actual=actual,
            expected=expected,
            hint=hint or f"Check {path} and supply {expected}.",
        )
        super().__init__(f"{code} at {path}, expected {expected}, got {actual!r}")


def require(ok, path, actual, expected, code="invalid_field", hint=None):
    if not ok:
        raise TakeError(code, path, actual, expected, hint)


def digest(data):
    return hashlib.sha256(
        json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()


def checksum(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def _fields(value, path, required, optional=""):
    require(isinstance(value, dict), path, value, "object")
    for k in required.split():
        require(k in value, f"{path}/{k}", None, "required field")
    for k in value.keys() - set(required.split()) - set(optional.split()):
        raise TakeError("unknown_field", f"{path}/{k}", k, required + " " + optional)


def _number(obj, key, path, low, high, integer=True):
    v = obj.get(key)
    good = type(v) is int or (not integer and type(v) is float and math.isfinite(v))
    require(
        good and low <= v <= high, f"{path}/{key}", v, f"{'integer ' if integer else ''}in [{low}, {high}]"
    )
    return v


def timeline(plan):
    t = plan["timeline"]
    fire = t["fire"]
    return {
        **t,
        "reset": fire + t["resetOffset"],
        "stop": fire + t["duration"],
        "fade": fire + t["duration"] + t["tail"],
    }


def validate(plan):
    _fields(
        plan,
        "",
        "format skill revision driver subject seed reset timeline camera combat",
        "plugin clips performance",
    )
    for k, expected in (("format", "gamebridge.take/1"), ("reset", "flat")):
        require(plan[k] == expected, "/" + k, plan[k], expected)
    for k in ("skill", "subject"):
        require(re.fullmatch("[a-z0-9_.-]+:[a-z0-9_./-]+", str(plan[k])), "/" + k, plan[k], "namespace:id")
    require(
        isinstance(plan["revision"], str) and 0 < len(plan["revision"]) <= 128,
        "/revision",
        plan["revision"],
        "source revision",
    )
    _number(plan, "seed", "", -(1 << 63), (1 << 63) - 1)
    require(plan["driver"] in ("vanilla", "host"), "/driver", plan["driver"], "vanilla or host")
    if plan["driver"] == "vanilla":
        require(
            plan["subject"] == "minecraft:sheep" and not ({"plugin", "clips"} & plan.keys()),
            "/subject",
            plan["subject"],
            "minecraft:sheep without a host plugin",
        )
    else:
        name = plan.get("plugin")
        require(
            isinstance(name, str) and re.fullmatch("[a-z][a-z0-9_]{0,47}", name),
            "/plugin",
            name,
            "installed host lab.v1 plugin",
        )
        clips = plan.get("clips")
        _fields(clips, "/clips", "first second marker localTick")
        for k in ("first", "second", "marker"):
            require(isinstance(clips[k], str) and bool(clips[k]), "/clips/" + k, clips[k], "non-empty name")
        _number(clips, "localTick", "/clips", 0, 2047)
    t = plan["timeline"]
    _fields(t, "/timeline", "lock warning fire resetOffset duration tail transition last", "volleys")
    for k in t.keys() - {"volleys"}:
        _number(t, k, "/timeline", 0, 2047)
    t = timeline(plan)
    require(
        t["resetOffset"] >= 3,
        "/timeline/resetOffset",
        t["resetOffset"],
        "at least 3 ticks so T5 can leave and return on distinct ticks",
    )
    require(
        t["lock"]
        < t["warning"]
        < t["fire"]
        < t["reset"] - 1
        < t["reset"] + 1
        < t["stop"]
        <= t["fade"]
        <= t["transition"]
        < t["last"],
        "/timeline",
        t,
        "lock < warning < fire < reset ± 1 < stop ≤ fade ≤ transition < last",
    )
    volleys = t.get("volleys", [])
    require(
        t["fade"] - t["warning"] <= 180,
        "/timeline/tail",
        t["fade"] - t["warning"],
        "at most 180 automatic frame captures per cast",
    )
    require(
        isinstance(volleys, list)
        and all(type(i) is int and 0 <= i <= t["last"] for i in volleys)
        and sorted(set(volleys)) == volleys,
        "/timeline/volleys",
        volleys,
        "sorted unique integer ticks",
    )
    if plan["driver"] == "host":
        require(
            t["transition"] + plan["clips"]["localTick"] < t["last"],
            "/timeline/last",
            t["last"],
            "at least one tick after the marker",
        )
    cam = plan["camera"]
    _fields(cam, "/camera", "height fov", "controlTicks arena")
    _number(cam, "height", "/camera", 0.1, 12, False)
    _number(cam, "fov", "/camera", 30, 110)
    if "controlTicks" in cam:
        _number(cam, "controlTicks", "/camera", 2, t["last"] + 1)
    if "arena" in cam:
        from .take_arena import validate_arena

        validate_arena(plan)
    c = plan["combat"]
    _fields(c, "/combat", "distance wallZ wallTick", "samples sidesteps stepSize")
    dist = _number(c, "distance", "/combat", 5, 20)
    _number(c, "wallZ", "/combat", 2, dist - 2)
    _number(c, "wallTick", "/combat", t["warning"], t["fire"] - 1)
    for key in ("samples", "sidesteps"):
        ticks = c.get(key, [])
        require(
            isinstance(ticks, list)
            and len(ticks) <= (32 if key == "sidesteps" else 2048)
            and all(type(i) is int and 0 <= i <= t["last"] for i in ticks)
            and len(set(ticks)) == len(ticks),
            "/combat/" + key,
            ticks,
            "unique integer ticks within the cast",
        )
    if c.get("sidesteps"):
        size = _number(c, "stepSize", "/combat", 0.05, 1, False)
        require(
            all(t["lock"] < i and i + math.ceil(4 / size) - 1 <= t["last"] for i in c["sidesteps"]),
            "/combat/sidesteps",
            c["sidesteps"],
            "enough time after lock to complete a four-block move",
        )
    if "performance" in plan:
        p = plan["performance"]
        _fields(p, "/performance", "warmupMs durationMs")
        _number(p, "warmupMs", "/performance", 100, 60000)
        _number(p, "durationMs", "/performance", 500, 120000)
    return plan


def load(source):
    return validate(load_document(Path(source)) if isinstance(source, (Path, str)) else source)


def material_camera(p, feet, distance):
    camera = p["camera"]
    if "arena" in camera:
        return next(v["camera"] for v in camera["arena"]["placement"]["cameras"] if v["distance"] == distance)
    x, y, z = feet
    return dict(
        mode="free",
        worldPos=[x, y + camera["height"], z + distance],
        yaw=180,
        pitch=0,
        fov=camera["fov"],
        hud=False,
    )


def confirm_material_camera(shot, requested):
    require(
        shot["cameraMode"] == "free"
        and shot["gameMode"] == "spectator"
        and math.dist(shot["worldEye"], requested["worldPos"]) < 0.001
        and abs(shot["pitch"] - requested["pitch"]) < 0.01
        and abs((shot["yaw"] - requested["yaw"] + 180) % 360 - 180) < 0.01
        and shot["fov"] == requested["fov"]
        and abs(shot["worldFov"] - requested["fov"]) < 0.01,
        "camera",
        {k: shot[k] for k in ("worldEye", "yaw", "pitch", "fov", "worldFov")},
        requested,
        "camera_drift",
    )


def scenarios(plan):
    t = timeline(plan)
    c = plan["combat"]
    stand = c["distance"]

    def move(at, x):
        return {"at": at, "pos": [x, 0, stand]}

    side = move(t["lock"] + 1, 4)
    wall = [[x, y, c["wallZ"]] for x in (-1, 0, 1) for y in range(4)]
    configs = {
        "T1": {},
        "T2": {"moves": [side]},
        "T3": {"wallAt": 0, "wall": wall},
        "T4": {"wallAt": c["wallTick"], "wall": wall},
        "T5-before": {"moves": [move(t["fire"] + 1, 4), move(t["reset"] - 1, 0)]},
        "T5-after": {"moves": [move(t["fire"] + 1, 4), move(t["reset"] + 1, 0)]},
    }
    for at in c.get("sidesteps", []):
        speed = c["stepSize"]
        configs[f"side-{at}"] = {
            "moves": [move(at + i, min(4, speed * (i + 1))) for i in range(math.ceil(4 / speed))]
        }
    return configs


def capture_ticks(plan, scene):
    t = timeline(plan)
    if scene.startswith("control"):
        return list(range(plan["camera"].get("controlTicks", min(t["last"] + 1, 6))))
    if scene.startswith("d"):
        return list(range(t["last"] + 1))
    ticks = {0, t["last"], *plan["combat"].get("samples", []), *t.get("volleys", [])}
    for at in (
        t["lock"],
        plan["combat"]["wallTick"],
        t["warning"],
        t["fire"],
        t["reset"],
        t["stop"],
        t["fade"],
        t["transition"],
    ):
        ticks.update((at - 1, at, at + 1))
    if "clips" in plan:
        at = t["transition"] + plan["clips"]["localTick"]
        ticks.update((at - 1, at, at + 1))
    ticks.update(m["at"] for m in scenarios(plan)[scene].get("moves", []))
    return sorted(i for i in ticks if 0 <= i <= t["last"])


def scene_names(p, mode, variant):
    if mode == "combat":
        return list(scenarios(p))
    if mode == "performance":
        return ["profile"]
    return (["control1", "control2"] if variant == "A" else []) + [f"d{n}" for n in DISTANCES]


def describe(source):
    p = load(source)
    return dict(
        ok=True,
        format=p["format"],
        planHash=digest(p),
        skill=p["skill"],
        revision=p["revision"],
        timeline=timeline(p),
        cameraDistances=DISTANCES,
        materialFramesPerDistance=p["timeline"]["last"] + 1,
        combat={k: dict(**v, ticks=capture_ticks(p, k)) for k, v in scenarios(p).items()},
        modes=MODES,
        driver=p["driver"],
        live=False,
    )
