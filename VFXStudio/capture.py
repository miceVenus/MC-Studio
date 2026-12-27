"""Capture first-person warning controls in a running, disposable GameBridge arena."""

import argparse
import shutil
import uuid
from pathlib import Path

from studio_common.exchange import digest
from studio_common.project import save

CASES = ("day", "minimal", "night", "water", "fog", "bright", "reverse", "double", "forward", "sky")


def check(condition, msg):
    if not condition:
        raise ValueError(msg)


def scene(b, out, env, clip, entity):
    path = out / env
    path.mkdir()
    key = "qa" + uuid.uuid4().hex[:11]

    def client(action="status", **args):
        return b.call("plugin", plugin="visibility", action=action, client=True, **args)

    def actor(name="caster", action="observe", **args):
        return b.call("plugin", plugin="entitystudio", action=action, id=name, **args)

    b.call("reset")
    b.call("freeze")
    b.call("control", action="mode", mode="survival")
    pitch = {"forward": 0, "sky": -12}.get(env, 27)
    distance = 2.95 if env == "double" else 3.65
    b.call("move", id="observer", pos=[0, 0, distance], yaw=180, pitch=pitch)
    b.call("plugin", plugin="visibility", action="prepare", env=env)
    b.call("time", value=18000 if env == "night" else 6000)
    particles = "ALL" if env == "day" else "MINIMAL"
    client("scene", env=env, particles=particles)
    b.call("camera", mode="first", hud=True, fov=75, boxes=False, frames=5)
    b.call("step", ticks=65)
    if env == "water":
        # Client underwater vision continues to adapt while the integrated server is frozen.
        # Let it stabilize before casting. Refill air between steps, never during the attack.
        last = None
        for _ in range(12):
            b.call("step", ticks=105)
            b.call("plugin", plugin="visibility", action="prepare", env=env)
            b.call("camera", mode="first", hud=True, fov=75, frames=8)
            v = client()
            if v["liquid"] == "WATER" and last == v["fog"]:
                break
            last = v["fog"]
        else:
            raise ValueError("Underwater adaptation did not stabilize")
    targets = {"caster": 0}
    if env == "double":
        targets = {"caster": -1.48, "second": 1.48}
    for name, x in targets.items():
        b.call("spawn", type=entity, id=name, ai=False, pos=[x, 0, 0], yaw=0)
    b.call("step", ticks=3)
    b.call("move", id="observer", pos=[0, 0, distance], yaw=180, pitch=pitch)
    b.call("step", ticks=2)
    hp = b.call("inspect", id="observer")["hp"]
    start = b.call("trace", name=key, every=0)
    for name in targets:
        actor(name, "cast", target="observer", clip=clip)
    timing = actor()
    warn, hit = timing["warningFrom"], timing["hit"]
    check(0 < warn < hit - 2, "Expected a damaging attack with a cue")
    frames = {}

    def snap(t, suffix):
        file = f"{t}-{suffix}.png"
        shot = b.call(
            "photo", name=key + str(t) + suffix, frames=5, timeoutFrames=380, sync=dict.fromkeys(targets, t)
        )
        state = client(id="caster")
        check(state["first"] and state["hud"] and state["particles"] == particles, str(state))
        check(
            state["pose"] == t and state["clip"] == clip and state["warning"] == warn and state["hit"] == hit,
            str(state),
        )
        if env == "water":
            check(state["liquid"] == "WATER", str(state))
        if env == "reverse":
            check(state["roll"] == 180, "Camera not inverted")
        if env == "fog":
            check(state["fog"] == 5, "Fog not applied")
        check(state["muted"] == (suffix == "off"), "Wrong control")
        shutil.copyfile(shot["file"], path / file)
        poses = {k: shot["entities"][k]["visual"] for k in targets}
        check(all(p["renderedFrame"] == t for p in poses.values()), "Animation not synchronized")
        return {"file": file, "sha256": digest(path / file), "camera": state, "poses": poses}

    prev = 0
    for t in sorted({warn - 1, warn, (warn + hit) // 2, hit - 1, hit}):
        now = b.call("step", ticks=t - prev)
        prev = t
        check(now["tick"] - start["zero"] == t, "Server clock drift")
        row = frames[t] = {"on": snap(t, "on"), "hp": b.call("inspect", id="observer")["hp"]}
        if warn <= t < hit:
            client("mute", id="caster", off=True)
            row["off"] = snap(t, "off")
            client("mute", id="caster", off=False)
            row["repeat"] = snap(t, "repeat")
            check(row["off"]["camera"]["skipped"] > row["on"]["camera"]["skipped"], "No control rendering")
            for k in ("eye", "pitch", "yaw", "roll", "pose", "particles", "dayTime", "fog", "liquid"):
                check(
                    all(f["camera"][k] == row["on"]["camera"][k] for f in (row["off"], row["repeat"])),
                    "Camera drift " + k,
                )
    result = {
        "scene": env,
        "clip": clip,
        "warning": warn,
        "hit": hit,
        "beforeHp": hp,
        "targets": list(targets),
        "frames": frames,
    }
    save(path / "frames.json", result)
    b.call("step", ticks=30)
    return result


def capture(bridge, output, entity, clip, cases):
    check(bridge.call("status")["profile"] == "minimal", "Requires a disposable minimal arena")
    check(cases and set(cases) <= set(CASES) and len(set(cases)) == len(cases), "Invalid or repeated scenes")
    output = Path(output)
    output.mkdir(parents=True, exist_ok=False)
    report = {
        "format": "vfx-sight/1",
        "seed": str(bridge.meta["seed"]),
        "entity": entity,
        "fov": 75,
        "scenes": [],
    }
    original = bridge.call("plugin", plugin="visibility", action="status", client=True)
    try:
        for env in cases:
            report["scenes"].append(scene(bridge, output, env, clip, entity))
        save(output / "capture.json", report)
    finally:
        bridge.call(
            "plugin",
            plugin="visibility",
            action="scene",
            client=True,
            env="",
            particles=original["particles"],
        )
    return output / "capture.json"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--instance", required=True, help="Disposable minimal instance. Each trial resets the arena."
    )
    parser.add_argument("--entity", required=True)
    parser.add_argument("--clip", required=True)
    parser.add_argument("--cases", choices=CASES, nargs="+", default=CASES)
    parser.add_argument("-o", "--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        from gamebridge.client import Bridge
    except ImportError:
        parser.error("Live capture requires the GameBridge Python client")
    print(capture(Bridge(args.instance, timeout=85), args.output, args.entity, args.clip, args.cases))
