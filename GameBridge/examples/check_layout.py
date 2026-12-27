"""GB-E acceptance. Only corrupt a disposable staged copy, never any source or existing save."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "BlockStudio"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from blockstudio.nbt import decode
from gamebridge.client import Bridge, BridgeError, read, write
from gamebridge.layout import read_layout, step
from gamebridge.placements import add

BASE = Path(__file__).resolve().parents[1]


def capture(b, origin, size):
    info = b.call(
        "grid",
        action="capture",
        dimension="minecraft:overworld",
        origin=origin,
        size=size,
    )
    data = decode((b.io / info["file"]).read_bytes())
    return {
        tuple(add(origin, v["pos"])): (data["palette"][v["state"]], v.get("nbt"))
        for v in data["blocks"]
    }


def region(b, doc, origin):
    blocks = {}
    for part in doc["chunks"]:
        blocks.update(capture(b, add(origin, part["offset"]), part["size"]))
    return blocks


def verify_parts(root, doc, origin, initial, after):
    changed = set()
    for part in doc["chunks"]:
        pos = add(origin, part["offset"])
        src = decode((root / part["path"]).read_bytes())
        for v in src["blocks"]:
            at = tuple(add(pos, v["pos"]))
            changed.add(at)
            state = src["palette"][v["state"]]
            result, be = after[at]
            assert result["Name"] == state["Name"], (at, state, result)
            for key, val in state.get("Properties", {}).items():
                assert result["Properties"][key] == val, (at, key, val, result)
            if "nbt" in v:
                assert v["nbt"]["id"] == be["id"], (at, be)
    for at in set(initial) - changed:
        assert initial[at] == after[at], ("unwritten cell changed", at)
    return {"written": len(changed), "untouched": len(initial) - len(changed)}


def verify(b, out, fixtures):
    status = b.call("status")
    assert (
        status["profile"] == "minimal" and status["capabilities"]["layout"]["installed"]
    )
    assert b.call("layout", action="status")["state"] == "idle"
    out.mkdir(parents=True, exist_ok=False)
    proof = {
        "mods": b.meta["mods"],
        "dimension": status["dimension"],
        "world": status["level"],
    }
    try:
        b.paste(fixtures / "core/structure.nbt", [-1, -1, -1])
    except BridgeError as e:
        assert "outside arena" in str(e)
        proof["smallArenaRejection"] = str(e)
    else:
        raise AssertionError("Default arena accepted an oversized structure")
    for key, sub, override in (
        ("initial", "core", None),
        ("north", "core", [-80, 56, -94]),
        ("seams", "seams", None),
    ):
        root = fixtures / sub
        plan = read_layout(root, override)
        doc = plan["doc"]
        origin = plan["origin"]
        before = region(b, doc, origin)

        def fault(r, key=key):
            if key == "seams" and r["state"] == "placing" and r["placed"] == 1:
                # Job-specific staging file in our own scratch instance.
                staged = (b.io / r["instanceId"] / "part-1.nbt").resolve()
                assert staged.is_relative_to(b.io.resolve()) and staged.is_file()
                staged.write_bytes(b"invalid staged copy")

        r = b.place_layout(root, origin=override, batch=1, progress=fault)
        if key == "seams":
            assert (
                r["state"] == "failed"
                and r["placed"] == 1
                and len(r["remaining"]) == 7
                and "sha256" in r["error"]
            )
            write(out / "retry-failure.json", r)
            for field in ("revision", "session"):
                try:
                    step(b, {**r, field: "other"}, "retry")
                except (ValueError, BridgeError) as e:
                    proof["rejected-" + field] = str(e)
                else:
                    raise AssertionError("stale retry accepted")
            retry = b.place_layout(root, retry=r)
            assert r["instanceId"] == retry["instanceId"]
            r = retry
        assert (
            r["state"] == "complete"
            and not r["remaining"]
            and r["placed"] == len(doc["chunks"])
        ), r
        write(out / (key + ".json"), r)
        after = region(b, doc, origin)
        summary = verify_parts(root, doc, origin, before, after)
        if key == "seams":
            summary["chest"] = step(b, r, "inspect", pos=[-1, 16, 0])
            summary["stair"] = step(b, r, "inspect", pos=[0, 16, -1])
            summary["air"] = step(b, r, "inspect", pos=[-1, 15, -1])
            assert (
                summary["air"]["type"] == "minecraft:air"
                and "facing=east" in summary["stair"]["state"]
            )
            summary["unknownChestTagRetained"] = "probe" in summary["chest"].get(
                "blockEntity", ""
            )
        else:
            center = r["resolved"]["boss_center"]
            assert center["at"] == add(origin, [80, 26, 40])
            assert center["feet"] == add(center["at"], [0.5, 0, 0.5])
            summary["center"] = center
        restore = b.reset_layout(r)
        assert restore["state"] == "restored"
        assert region(b, doc, origin) == before, "World state recovery failed"
        summary.update(
            restored=restore["restored"], id=r["instanceId"], matchedAfterReset=True
        )
        proof[key] = summary
    a = read(out / "initial.json")["resolved"]
    c = read(out / "north.json")["resolved"]
    assert set(a) == set(c)
    for name, m in a.items():
        other = c[name]
        for field in ("uid", "kind", "facing"):
            assert m.get(field) == other.get(field)
        for field in ("at", "feet", "to"):
            if field in m:
                assert add(m[field], [0, 0, -30]) == other[field]
        if "path" in m:
            assert [add(p, [0, 0, -30]) for p in m["path"]] == other["path"]
    proof["markers"] = len(a)
    assert b.call("layout", action="status")["state"] == "idle"
    proof["ok"] = True
    write(out / "checks.json", proof)
    print(json.dumps(proof, ensure_ascii=False))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--name", default="lab")
    p.add_argument("--out", type=Path, default=BASE / "out" / "layout")
    p.add_argument(
        "--fixtures",
        type=Path,
        required=True,
        help="Local BlockStudio validation fixtures",
    )
    args = p.parse_args()
    verify(Bridge(args.name), args.out, args.fixtures.resolve())
