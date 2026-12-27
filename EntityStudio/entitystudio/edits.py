"""Small, atomic authoring operations for an agent. Changes are validated together after the last step."""

from __future__ import annotations

from copy import deepcopy

from . import workspace
from .pose import interpolate
from .schema import number, require, valid_name, validate
from .timeline import COMBAT, normalized


def _fields(op, required, optional=""):
    r = set(required.split())
    allowed = r | set(optional.split())
    require(
        r <= op.keys() <= allowed,
        f"Missing {sorted(r - op.keys())}, unknown {sorted(op.keys() - allowed)}",
    )


def _key(data, row):
    _fields(row, "clip bone tick", "move rotate scale")
    require(row.keys() & {"move", "rotate", "scale"}, "Specify move, rotate or scale")
    clip = data["clips"][row["clip"]]
    tick = row["tick"]
    number(tick, 0, clip["length"], "tick", integer=True)
    bone = row["bone"]
    if bone in clip.get("drivers", {}):
        changed = {
            i for key, i in (("move", 0), ("rotate", 1), ("scale", 2)) if key in row
        }
        clip["drivers"][bone] = [
            d for d in clip["drivers"][bone] if d["axis"] // 3 not in changed
        ]
        if not clip["drivers"][bone]:
            del clip["drivers"][bone]
    track = clip["tracks"].setdefault(bone, [])
    if not track:
        for t in (0, clip["length"]):
            track.append([t, 0, 0, 0, 0, 0, 0])
    if "scale" in row and len(track[0]) == 7:
        for key in track:
            key.extend([1, 1, 1])
    pose = interpolate(track, tick, clip.get("curve"))
    for key, index in (("move", 0), ("rotate", 3), ("scale", 6)):
        if key in row:
            require(
                isinstance(row[key], list) and len(row[key]) == 3, "Expected XYZ values"
            )
            pose[index : index + 3] = row[key]
    ticks = {tick}
    if clip["loop"] and tick in (0, clip["length"]):
        ticks = {0, clip["length"]}
    track[:] = [k for k in track if k[0] not in ticks] + [[t, *pose] for t in ticks]
    track.sort(key=lambda k: k[0])


def compose(data, steps):
    result = deepcopy(data)
    require(
        isinstance(steps, list) and 0 < len(steps) <= 4096,
        "Supply a nonempty list of at most 4096 edits",
    )
    for i, raw in enumerate(steps):
        try:
            row = deepcopy(raw)
            require(isinstance(row, dict) and "op" in row, "Expected an operation")
            op = row.pop("op")
            if op == "clip":
                _fields(row, "name", "copy length loop curve")
                name = row.pop("name")
                valid_name(name, "clip")
                require(
                    name not in result["clips"],
                    "Clip already exists. Edit its keys or choose a new name",
                )
                if "copy" in row:
                    _fields(row, "copy")
                    clip = deepcopy(result["clips"][row["copy"]])
                else:
                    _fields(row, "length", "loop curve")
                    clip = {"loop": False, **row, "tracks": {}}
                result["clips"][name] = clip
            elif op == "key":
                _key(result, row)
            elif op in ("socket", "volume"):
                name = row.pop("name")
                if op == "socket":
                    row = {"offset": [0, 0, 0], "rotate": [0, 0, 0], **row}
                result.setdefault(op + "s", {})[name] = row
            elif op in ("cue", "combat", "uncue"):
                move = row.pop("clip")
                require(move in result["clips"], "Unknown clip")
                if move == result["attack"]["clip"] and move not in result.get(
                    "timelines", {}
                ):
                    result["timelines"] = normalized(result)
                events = result.setdefault("timelines", {}).setdefault(move, [])
                if op == "combat":
                    _fields(row, "ticks", "volume")
                    require(
                        isinstance(row["ticks"], list)
                        and len(row["ticks"]) == len(COMBAT),
                        "Expected six combat ticks",
                    )
                    entries = []
                    for tick, action in zip(row["ticks"], COMBAT, strict=True):
                        entry = {
                            "tick": tick,
                            "track": "combat",
                            "id": action,
                            "action": action,
                        }
                        if "volume" in row and action in ("warning", "damage"):
                            entry["volume"] = row["volume"]
                        entries.append(entry)
                    events[:] = entries + [e for e in events if e["track"] != "combat"]
                    if move == result["attack"]["clip"]:
                        result["attack"]["hit"] = row["ticks"][3]
                else:
                    if op == "uncue":
                        _fields(row, "id")
                        require(
                            any(v["id"] == row["id"] for v in events), "Unknown cue"
                        )
                        events[:] = [e for e in events if e["id"] != row["id"]]
                    else:
                        _fields(row, "id track action tick", "socket volume payload")
                        for j, v in enumerate(events):
                            if v["id"] == row["id"]:
                                events[j] = row
                                break
                        else:
                            events.append(row)
                events.sort(key=lambda item: item["tick"])
            else:
                raise ValueError("Unknown operation " + str(op))
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"Edit {i + 1} failed ({exc})") from exc
    validate(result)
    return result


def apply(key, expected, steps):
    return workspace.update(key, expected, lambda data, _: compose(data, steps))
