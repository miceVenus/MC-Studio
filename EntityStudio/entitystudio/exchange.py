"""Read-only validation before publishing or consuming an EntityStudio interface."""

from __future__ import annotations

import hashlib
import json
import math
import re
import zipfile
from pathlib import PurePosixPath

from .schema import unique


def check(
    condition,
    field,
    expected,
    actual,
    remedy="Re-export the same revision with 'python EntityStudio handoff <id>'.",
):
    if not condition:
        raise ValueError(
            f"{field}: expected {str(expected)[:240]}, got {str(actual)[:240]}. {remedy}"
        )


def read_json(raw, file):
    try:
        return json.loads(
            raw.decode("utf-8"),
            object_pairs_hook=unique,
            parse_constant=lambda s: (_ for _ in ()).throw(ValueError(s)),
        )
    except (UnicodeDecodeError, ValueError) as exc:
        raise ValueError(
            f"{file}: expected valid UTF-8 JSON, got {exc}. Re-export the package."
        ) from exc


def inspect_package(path, *, expected=None, entity=None, require_baked=False):
    try:
        with zipfile.ZipFile(path) as archive:
            members = archive.infolist()
            names = set(archive.namelist())
            check(
                len(members) == len(names) <= 8192,
                "interface.zip members",
                "unique file names, at most 8192",
                len(members),
            )
            check(
                sum(x.file_size for x in members) <= 512 * 1024**2,
                "interface.zip size",
                "at most 512 MiB",
                "oversized",
            )
            for name in names:
                p = PurePosixPath(name)
                check(
                    p.parts
                    and p.as_posix() == name
                    and not p.is_absolute()
                    and ".." not in p.parts
                    and "\\" not in name
                    and ":" not in name,
                    "interface.zip path",
                    "relative POSIX member",
                    name,
                )
            required = {
                "hashes.json",
                "examples.json",
                "signals.json",
                "timeline.json",
                "rig.json",
                "README.md",
            }
            check(
                required <= names,
                "interface.zip members",
                "all required files",
                f"missing {sorted(required - names)}",
            )
            raw = {name: archive.read(name) for name in names}
    except (zipfile.BadZipFile, RuntimeError, OSError) as exc:
        raise ValueError(
            f"interface.zip: expected readable ZIP, got {exc}. Obtain an intact export."
        ) from exc
    digests = read_json(raw["hashes.json"], "hashes.json")
    check(
        isinstance(digests, dict) and set(digests) == names - {"hashes.json"},
        "hashes.json",
        "exact member set except hashes.json",
        sorted(set(digests) ^ (names - {"hashes.json"}))
        if isinstance(digests, dict)
        else type(digests).__name__,
    )
    for name, expected_hash in digests.items():
        digest = hashlib.sha256(raw[name]).hexdigest()
        check(digest == expected_hash, f"hashes.json[{name}]", expected_hash, digest)
    try:
        return _verify(raw, expected, entity, require_baked)
    except (TypeError, KeyError, AttributeError, IndexError) as exc:
        raise ValueError(
            f"interface.zip: missing or invalid v1 field {exc}. Re-export the same revision."
        ) from exc


def _verify(raw, expected, entity, require_baked):
    formats = {
        "timeline.json": "entitystudio.timeline/1",
        "rig.json": "entitystudio.rig/1",
        "examples.json": "entitystudio.cues/1",
        "signals.json": "entitystudio.signals/1",
    }
    if "contacts.json" in raw:
        formats["contacts.json"] = "entitystudio.contacts/1"
    docs = {k: read_json(raw[k], k) for k in formats}
    timeline = docs["timeline.json"]
    rev = timeline.get("revision")
    ident = timeline.get("entity")
    check(
        isinstance(rev, str) and re.fullmatch("[0-9a-f]{64}", rev),
        "timeline.json.revision",
        "SHA-256",
        rev,
    )
    check(
        isinstance(ident, str) and re.fullmatch(r"[a-z0-9_.-]+:[a-z0-9_./-]+", ident),
        "timeline.json.entity",
        "namespace:path",
        ident,
    )
    for file, fmt in formats.items():
        doc = docs[file]
        key = "id" if file == "contacts.json" else "entity"
        check(doc.get("format") == fmt, file + ".format", fmt, doc.get("format"))
        check(
            doc.get(key) == (entity or ident),
            file + "." + key,
            entity or ident,
            doc.get(key),
        )
        check(
            doc.get("revision") == (expected or rev),
            file + ".revision",
            expected or rev,
            doc.get("revision"),
        )
    for field, value in (
        ("ticksPerSecond", 20),
        ("pixelsPerBlock", 16),
        ("forward", "+Z"),
        ("anchor", "feet"),
    ):
        check(
            timeline["units"].get(field) == value,
            "timeline.json.units." + field,
            value,
            timeline["units"].get(field),
        )
    rig = docs["rig.json"]
    bones = set()
    for i, bone in enumerate(rig["bones"]):
        check(
            bone["name"] not in bones
            and (bone["parent"] is None or bone["parent"] in bones),
            f"rig.json.bones[{i}]",
            "unique bone after parent",
            bone,
        )
        bones.add(bone["name"])
    sockets = {"$root", "$aim", *timeline["sockets"]}
    for key, s in timeline["sockets"].items():
        check(
            s["bone"] in bones,
            f"timeline.json.sockets.{key}.bone",
            "existing bone",
            s["bone"],
        )
    for key, v in timeline["volumes"].items():
        check(
            v["socket"] in sockets,
            f"timeline.json.volumes.{key}.socket",
            "existing socket",
            v["socket"],
        )
    plans = [(f"clips.{k}", k, 1, v) for k, v in timeline["clips"].items()]
    if "stage2" in timeline:
        plans.append(("stage2", timeline["attack"]["clip"], 2, timeline["stage2"]))
    baked = any(f.startswith("poses/") for f in raw)
    check(
        baked or not require_baked,
        "interface.zip poses/",
        "baked poses",
        "absent",
        "Use rig.json or re-export without --no-bake.",
    )
    stages = []
    expected_files = set()
    signals = []
    example_keys = []
    total = 0
    for label, clip, stage, plan in plans:
        base = "timeline.json." + label
        check(
            (plan["clip"], plan["stage"]) == (clip, stage) and clip in rig["clips"],
            base,
            (clip, stage),
            (plan["clip"], plan["stage"]),
        )
        length = plan["length"]
        check(
            type(length) is int and 0 < length <= 2400,
            base + ".length",
            "1..2400",
            length,
        )
        keys = set()
        previous = -1
        sequence = []
        for i, cue in enumerate(plan["events"]):
            field = f"{base}.events[{i}]"
            check(cue["id"] not in keys, field + ".id", "unique cue", cue["id"])
            keys.add(cue["id"])
            tick = cue["tick"]
            check(
                type(tick) is int and previous <= tick <= length and tick >= 0,
                field + ".tick",
                f"{max(0, previous)}..{length}",
                tick,
            )
            previous = tick
            socket = cue.get("socket", "$root")
            check(socket in sockets, field + ".socket", "existing socket", socket)
            if "volume" in cue:
                check(
                    cue["volume"] in timeline["volumes"],
                    field + ".volume",
                    "existing volume",
                    cue["volume"],
                )
            if stage == 2:
                original = timeline["clips"][clip]["events"][i]
                check(
                    {**cue, "tick": cue.get("sourceTick")}
                    == {**original, "sourceTick": original["tick"]},
                    field,
                    "original cue and sourceTick",
                    cue,
                )
            elif cue["track"] != "combat":
                signals.append({"clip": clip, **cue})
            example_keys.append(
                (clip, stage, tick, cue["id"], socket, cue["track"], cue["action"])
            )
            sequence.append([tick, cue["id"]])
        if stage == 2:
            check(
                len(keys) == len(timeline["clips"][clip]["events"]),
                base + ".events",
                "all original cues",
                len(keys),
            )
        frames = "poses/" + clip + "." + str(stage) + ".jsonl"
        if baked:
            expected_files.add(frames)
            check(frames in raw, frames, "file", "missing")
            rows = raw[frames].splitlines()
            check(len(rows) == length + 1, frames + ".rows", length + 1, len(rows))
            for index, row in enumerate(rows):
                loc = f"{frames}:{index + 1}"
                obj = read_json(row, loc)
                check(obj["tick"] == index, loc + ".tick", index, obj["tick"])
                check(
                    isinstance(obj["poseTick"], (int, float))
                    and 0 <= obj["poseTick"] <= plan["poseLength"],
                    loc + ".poseTick",
                    "authored tick",
                    obj["poseTick"],
                )
                check(
                    sockets == set(obj["sockets"]),
                    loc + ".sockets",
                    "all declared sockets",
                    sockets ^ set(obj["sockets"]),
                )
                for key, s in obj["sockets"].items():
                    check(
                        len(s["axes"]) == 3
                        and all(
                            len(v) == 3 and all(math.isfinite(x) for x in v)
                            for v in [s["pos"], *s["axes"]]
                        ),
                        f"{loc}.sockets.{key}",
                        "finite position and three basis vectors",
                        "invalid transform",
                    )
            total += len(rows)
        stages.append(
            {
                "clip": clip,
                "stage": stage,
                "hit": plan["hit"],
                "length": length,
                "cues": len(sequence),
            }
        )
    check(
        {n for n in raw if n.startswith("poses/")} == expected_files,
        "poses/",
        "only supported actions and stages",
        "unexpected pose files",
    )
    check(
        signals == docs["signals.json"]["signals"],
        "signals.json.signals",
        "original non-combat events in order",
        "different signal list",
    )
    examples = docs["examples.json"]["events"]
    actual = [
        tuple(
            e[k] for k in ("clip", "stage", "tick", "id", "socket", "track", "action")
        )
        for e in examples
    ]
    check(
        example_keys == actual,
        "examples.json.events",
        "one example for each scheduled cue",
        "mismatched examples",
    )
    if "contacts.json" in docs:
        contacts = docs["contacts.json"]
        check(
            contacts["baked"] == baked, "contacts.json.baked", baked, contacts["baked"]
        )
        check(
            [dep["path"] for dep in contacts["dependencies"]]
            == ["timeline.json", "rig.json"],
            "contacts.json.dependencies",
            "timeline.json and rig.json",
            "unexpected dependencies",
        )
        for i, dep in enumerate(contacts["dependencies"]):
            name = dep["path"]
            value = {
                "id": ident,
                "revision": rev,
                "path": name,
                "sha256": hashlib.sha256(raw[name]).hexdigest(),
            }
            check(dep == value, f"contacts.json.dependencies[{i}]", value, dep)
        check(
            [(c["clip"], c["stage"], c["tick"]) for c in contacts["contacts"]]
            == [
                (s["clip"], s["stage"], s["hit"])
                for s in stages
                if s["hit"] is not None
            ],
            "contacts.json.contacts",
            "all scheduled hits once",
            "inconsistent hits",
        )
    return {
        "entity": ident,
        "revision": rev,
        "members": len(raw),
        "baked": baked,
        "poses": total,
        "stages": stages,
        "signals": len(signals),
        "contacts": "contacts.json" in raw,
        "warnings": []
        if baked
        else ["No baked poses. Evaluate rig.json or re-export without --no-bake."],
    }
