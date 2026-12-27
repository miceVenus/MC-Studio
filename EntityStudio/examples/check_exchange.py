"""Verify the pinned I-01 package, including re-export and damage to a private source copy."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from entitystudio.exchange import inspect_package
from entitystudio.geometry import sample
from entitystudio.handoff import export
from entitystudio.schema import read

ES = Path(__file__).resolve().parents[1]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify(folder):
    manifest = json.loads((folder / "index.json").read_bytes())
    for dep in manifest["dependencies"]:
        path = (folder / dep["path"]).resolve()
        if not path.is_relative_to(folder.resolve()) or digest(path) != dep["sha256"]:
            raise ValueError(
                f"index.json {dep['path']} expected SHA-256 {dep['sha256']}. Restore the pinned release."
            )
    bundle = folder / "interface.zip"
    overview = inspect_package(
        bundle, require_baked=True, expected=manifest["revision"], entity=manifest["id"]
    )
    source = read(ES / "entities/crystal_crab.json")
    with zipfile.ZipFile(bundle) as z:
        plan = json.loads(z.read("timeline.json"))
        frames = [
            json.loads(r) for r in z.read("poses/tidal_crush.1.jsonl").splitlines()
        ]
        events = plan["clips"]["tidal_crush"]["events"]
        order = [r["id"] for r in events if r["tick"] == 24]
        fx = [
            (r["tick"], r["action"], r["socket"])
            for r in events
            if r["track"] == "fx" and r["socket"] in frames[r["tick"]]["sockets"]
        ]
        assert [r["tick"] for r in frames] == list(range(41))
        assert [r[0] for r in fx] == [0, 8, 16, 24, 28, 40]
        assert order == ["damage", "fx_impact", "sound_strike"]
        stages = [
            {
                "stage": s["stage"],
                "end": s["length"],
                "impacts": [
                    (r.get("sourceTick", r["tick"]), r["tick"])
                    for r in s["events"]
                    if r["id"] == "fx_impact"
                ],
            }
            for s in (plan["clips"]["slam"], plan["stage2"])
        ]
        assert [s["impacts"] for s in stages] == [[(16, 16)], [(16, 12)]]
        assert [s["end"] for s in stages] == [36, 30]
    root = sample(source, "tidal_crush", 24, origin=(10, 64, 20), yaw=90)["sockets"][
        "$root"
    ]
    world = [a + 2 * b for a, b in zip(root["pos"], root["forward"], strict=True)]
    assert world == [8, 64, 20]
    with TemporaryDirectory() as tmp:
        output = Path(export(source, tmp)["zip"])
        before = digest(output)
        assert before == digest(bundle)
        del source["sockets"]["right_claw_tip"]
        try:
            export(source, tmp)
        except ValueError as exc:
            message = str(exc)
            assert (
                "right_claw_tip" in message and "volumes.claw_sweep.socket" in message
            )
        else:
            raise AssertionError("missing socket accepted")
        after = digest(output)
        assert after == before
    return {
        "ok": True,
        "revision": overview["revision"],
        "poses": overview["poses"],
        "dependenciesChecked": len(manifest["dependencies"]),
        "I-01a": {"frames": len(frames), "signals": fx, "tick24": order},
        "I-01b": stages,
        "I-01c": {
            "feet": root["pos"],
            "yaw": 90,
            "forward": root["forward"],
            "offset": [0, 0, 2],
            "world": world,
        },
        "I-01d": {
            "error": message,
            "zipBefore": before,
            "zipAfter": after,
            "preserved": True,
        },
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--folder",
        type=Path,
        required=True,
        help="Local folder containing a verified interface bundle and index",
    )
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    doc = verify(args.folder)
    if args.out:
        args.out.write_text(
            json.dumps(doc, ensure_ascii=False, indent=2) + "\n", "utf8"
        )
    print(json.dumps(doc, ensure_ascii=False))
