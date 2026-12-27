"""Reproduce a cross-dimension interruption with an End portal in an isolated world."""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import uuid
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "BlockStudio"))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "GameBridge"))

from blockstudio.nbt import decode
from gamebridge.client import Bridge, write


def entities(root):
    for region in root.glob("r.*.mca"):
        raw = region.read_bytes()
        for i in range(0, 4096, 4):
            loc = int.from_bytes(raw[i : i + 3], "big") * 4096
            if not loc:
                continue
            length = int.from_bytes(raw[loc : loc + 4], "big")
            kind = raw[loc + 4]
            stream = raw[loc + 5 : loc + 4 + length]
            doc = decode(zlib.decompress(stream) if kind == 2 else stream)
            es = doc.get("Entities")
            for e in es if isinstance(es, list) else []:
                if e.get("id") == "entitystudio:crystal_crab":
                    ident = str(
                        uuid.UUID(
                            bytes=b"".join(
                                c.to_bytes(4, "big", signed=True)
                                for c in e["UUID"]["value"]
                            )
                        )
                    )
                    yield ident, e


def verify(b, out):
    call = b.call
    status = call("status")
    if (
        status["profile"] != "minimal"
        or status["dimension"] != "minecraft:overworld"
        or not status["capabilities"]["vfxstudio"]["installed"]
    ):
        raise ValueError(
            "Use a new minimal GameBridge instance with EntityStudio and VFXStudio."
        )
    out.mkdir(exist_ok=False, parents=True)
    tag = "d" + uuid.uuid4().hex[:10]
    call("reset", style="flat")
    call("player", id="Diver", pos=[0, 0, 3.65])
    b.step(62)
    crab = call(
        "spawn", id="crab", type="entitystudio:crystal_crab", ai=False, pos=[0, 0, 0]
    )
    b.step(3)
    call("camera", pos=[-8, 4.6, 8.1], look=[0, 1.65, 1.9], fov=37)
    trace = call("trace", name=tag, every=0)

    def capture(name):
        f = call("photo", name=tag + name, frames=10)
        shutil.copyfile(f["file"], out / (name + ".png"))

    try:
        call(
            "plugin",
            plugin="entitystudio",
            id="crab",
            action="cast",
            target="Diver",
            force=True,
            clip="tidal_crush",
        )
        b.step(16)
        capture("warning")
        call("modify", id="crab", ai=True)
        call("block", pos=[0, 0, 0], type="minecraft:end_portal")
        b.step(3)
        capture("after")
        call("save")
        world = b.run / "saves" / status["level"]
        if not world.resolve().is_relative_to((b.run / "saves").resolve()):
            raise ValueError("Expected the current lab save")
        dest = dict(entities(world / "DIM1/entities")).get(crab["uuid"])
        b.step(38)
        capture("end")
        hp = call("inspect", id="Diver")["hp"]
        active = call("plugin", plugin="vfxstudio", action="status", client=True)[
            "active"
        ]
    finally:
        call("trace", stop=True)
        shutil.copyfile(trace["file"], out / "events.jsonl")
        call("reset", style="flat")
    events = [
        json.loads(line) for line in (out / "events.jsonl").read_bytes().splitlines()
    ]

    def rows(key):
        return [
            e["data"]
            for e in events
            if e["event"] == key and e["data"].get("entityUUID") == crab["uuid"]
        ]

    interrupts = rows("skill.cancel")
    draws = rows("vfx.rendered")
    stops = rows("vfx.stopped")
    checks = {
        "sameEntityInEnd": dest is not None,
        "noActiveCastInEnd": dest is not None and "StudioAction" not in dest,
        "interrupted": len(interrupts) == 1
        and interrupts[0]["reason"] == "dimension_change"
        and interrupts[0]["frame"] == 17,
        "noDamage": hp == 20
        and not any(e["event"] == "damage" and e["actor"] == "Diver" for e in events),
        "noResiduals": active == 0
        and sorted(v["cueId"] for v in draws)
        == sorted(v["cueId"] for v in stops)
        == ["fx_charge", "fx_gather", "fx_warn"],
    }
    result = {
        "ok": all(checks.values()),
        "checks": checks,
        "session": status["session"],
        "mods": b.meta["mods"],
        "revision": crab["state"]["revision"],
        "entityUUID": crab["uuid"],
        "server": interrupts,
        "clientStops": [[e["cueId"], e.get("reason")] for e in stops],
        "hp": hp,
        "active": active,
        "destination": {
            "dimension": "minecraft:the_end",
            "sampleTick": 19,
            "position": dest.get("Pos") if dest else None,
            "StudioAction": dest.get("StudioAction") if dest else None,
        },
    }
    write(out / "result.json", result)
    return result


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--name", default="lab")
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    result = verify(Bridge(args.name, timeout=120), args.out)
    print(json.dumps(result))
    sys.exit(0 if result["ok"] else 1)
