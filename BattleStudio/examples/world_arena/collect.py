"""Acquire the 05 cover fixture in a new, disposable, offline 1.21.1 lab."""

import argparse
import base64
import hashlib
import json
import shutil
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SCENES = {"T1": "flat", "T2": "flat", "T3": "wall", "T4": "dynamic", "T5-before": "flat", "T5-after": "flat"}
CENTER = [128.5, 105, -128.5]
PROBE = "worldprobe-1.1.0.jar"
PROBE_SHA = "bb0f04011248d6a9d7231ad60c9d9dd7c8cb38a75c97de94d60cacbab4d6e8b4"


def read(p):
    return json.loads(p.read_text("utf-8-sig"))


def save(p, v):
    p.write_text(json.dumps(v, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def check_fixture(root):
    index = read(root / "checksums.json")
    if index["probe/" + PROBE] != PROBE_SHA:
        raise ValueError("Expected the WorldStudio 05 probe")
    for key, sha in index.items():
        if key.startswith(("cover/0/", "block-assets/")):
            path = (root / key).resolve()
            if not path.is_relative_to(root.resolve()) or digest(path) != sha:
                raise ValueError(f"Fixture hash mismatch: {key}")


def check(root):
    check_fixture(root)
    for probe in (root / "probe" / PROBE, ROOT / "WorldStudio/lab/build/libs" / PROBE):
        if probe.is_file() and digest(probe) == PROBE_SHA:
            return probe
    raise ValueError("Use the matching worldprobe-1.1.0.jar from the 05 package")


def measure(b, root, scene, out):
    from WorldStudio.arena_review import capture

    cover = root / "cover/0"
    variant = SCENES[scene]
    case = cover / variant
    placement = read(case / "placement.json")
    report = read(case / "report.json")
    cast = "bs03_" + scene.lower().replace("-", "_") + "_" + uuid.uuid4().hex[:8]
    out.mkdir()
    print(scene, cast, "placing", variant, flush=True)
    b.call("control", action="mode", mode="spectator")
    b.call("teleport", pos=CENTER, anchor=False)
    b.step(18)
    for x, z in placement["chunks"]:
        b.call("teleport", pos=[16 * x + 8.5, 110, 16 * z + 8.5], anchor=False)
    b.call("teleport", pos=CENTER, anchor=False)
    b.step(12)
    b.call("time", value=6000)
    b.call("weather", rain=False, thunder=False)
    receipt = b.place_layout(
        case / "layout",
        seed=771,
        dimension="minecraft:overworld",
        policy="loaded",
        revision=report["layout"]["revision"],
    )
    try:
        save(out / "placement.json", receipt)
        if receipt.get("state") != "complete":
            raise RuntimeError(receipt.get("error", receipt["state"]))
        b.call("teleport", **placement["playerView"]["teleport"])
        b.call("control", action="mode", mode="survival")
        b.call("modify", id="observer", hp=20)
        b.step(25)
        trace = b.call("trace", name=cast, every=0)
        try:

            def plugin(action, **kw):
                return b.call("plugin", plugin="battlerange", action=action, cast=cast, **kw)

            patch = base64.b64encode((root / "block-assets/patches/insert.nbt").read_bytes()).decode("ascii")
            arm = plugin("arm", scene=scene, insert=patch)
            try:
                save(out / "cast.json", arm)
                ident = {k: arm[k] for k in ("actor", "cast", "dimension", "startGameTime")}
                previous = 0
                for t in [84, 85, 86, 96, 151] if scene == "T4" else [96, 151]:
                    b.step(t - previous)
                    previous = t
                    status = plugin("status")
                    if status.get("error") or status["samples"] != t + 1:
                        raise RuntimeError(status)
                    if t != 151:
                        path = capture(
                            b,
                            cover / "arena.json",
                            out / str(t),
                            case=variant,
                            cover=cover / "cover.json",
                            instance=ident,
                        )
                        actual = read(path)["arena"]["skillTick"]
                        if actual != t:
                            raise RuntimeError(f"Expected skill tick {t}, got {actual}")
                        print(scene, "readback", actual, flush=True)
            finally:
                save(out / "end.json", plugin("stop"))
        finally:
            closed = b.call("trace", stop=True)
            p = Path(closed.get("file") or trace["file"])
            if not p.resolve().is_relative_to(b.io.resolve()):
                raise ValueError("Trace outside this session")
            shutil.copyfile(p, out / "events.jsonl")
    finally:
        try:
            b.call("control", action="mode", mode="spectator")
            b.call("teleport", pos=CENTER, anchor=False)
        finally:
            restored = b.reset_layout(receipt)
            save(out / "reset.json", restored)
        if restored["state"] != "restored":
            raise RuntimeError("Layout restore failed. See reset.json")
        print(scene, "restored", flush=True)


def main():
    from gamebridge import launcher

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", type=Path, default=ROOT / "work/world-arena-05")
    parser.add_argument("--out", type=Path, required=True)
    opts = parser.parse_args()
    root = opts.fixture.resolve()
    probe = check(root)
    test = launcher.jar(HERE)
    out = opts.out.resolve()
    out.mkdir(parents=True)
    name = "arena03-" + uuid.uuid4().hex[:10]
    print("Launching", name, flush=True)
    launcher.create(
        name=name,
        profile="minimal",
        mods=[probe, test],
        seed=771,
        size=(960, 540),
        extended=True,
        preset="benchmark",
        wait=False,
        visible=False,
        audio="muted",
    )
    b = launcher.Bridge(name, timeout=100)
    try:
        b.wait_ready(320)
        status = b.call("status")
        save(
            out / "environment.json",
            dict(
                game=launcher.GAME,
                neo=launcher.NEO,
                profile=b.meta["profile"],
                checksums=digest(root / "checksums.json"),
                mods=b.meta["mods"],
                settings=status.get("worldSettings"),
                session=b.meta["session"],
            ),
        )
        for scene in SCENES:
            measure(b, root, scene, out / scene)
    finally:
        guest = launcher.Bridge(name)
        if launcher.alive(guest.meta["pid"]):
            guest.stop()
        print(name, "closed", flush=True)


if __name__ == "__main__":
    main()
