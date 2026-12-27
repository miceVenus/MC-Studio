"""Small authoring helpers. Only the saved JSON is read by the compiler and game."""

from __future__ import annotations

import json
import re
from pathlib import Path

from .schema import validate


def document(data):
    """Keep numeric triples, cuboid dimensions and animation keys on one line."""
    validate(data)
    text = json.dumps(data, indent=2, allow_nan=False, ensure_ascii=False)
    result = (
        re.sub(
            r"\[\s*[-\d.]+(?:e[+-]?\d+)?(?:,\s*[-\d.]+(?:e[+-]?\d+)?)+\s*\]",
            lambda m: "[" + ", ".join(n.strip() for n in m[0][1:-1].split(",")) + "]",
            text,
        )
        + "\n"
    ).encode("utf8")
    if len(result) > 32 * 1024 * 1024:
        raise ValueError("Source exceeds 32 MiB")
    return result


def material(color, pattern="solid", glow=0):
    return {"color": color, "pattern": pattern, "glow": glow}


def frame(t, move=(0, 0, 0), rotate=(0, 0, 0)):
    return [t, *move, *rotate]


def arc(t, pitch=0, yaw=0, roll=0):
    return frame(t, rotate=(pitch, yaw, roll))


class Bone:
    def __init__(self, data):
        self.data = data

    def box(self, material, center, size):
        self.data["boxes"].append({"center": list(center), "size": list(size), "material": material})
        return self


class Rig:
    def __init__(self, entity_id, names, body, behavior, attack, spawn, loot, palette, boss=None):
        self.source = {
            "format": "entitystudio/1",
            "id": entity_id,
            "name": names,
            "body": body,
            "behavior": behavior,
            "attack": attack,
            "spawn": spawn,
            "loot": loot,
            "palette": palette,
            "bones": [],
            "clips": {},
        }
        if boss is not None:
            self.source["boss"] = boss

    def bone(self, name, parent=None, pivot=(0, 0, 0), rotate=(0, 0, 0)):
        bone = {"name": name, "parent": parent, "pivot": list(pivot), "rotate": list(rotate), "boxes": []}
        self.source["bones"].append(bone)
        return Bone(bone)

    def clip(self, name, length, loop=False):
        tracks = {}
        self.source["clips"][name] = {"length": length, "loop": loop, "tracks": tracks}
        return tracks

    def socket(self, name, bone, offset=(0, 0, 0), rotate=(0, 0, 0)):
        items = self.source.setdefault("sockets", {})
        if name in items:
            raise ValueError("Duplicate socket " + name)
        items[name] = {"bone": bone, "offset": list(offset), "rotate": list(rotate)}
        return self

    def volume(self, name, role, kind, socket, **parameters):
        items = self.source.setdefault("volumes", {})
        if name in items:
            raise ValueError("Duplicate volume " + name)
        items[name] = {"role": role, "kind": kind, "socket": socket, **parameters}
        return self

    def cue(self, clip, tick, track, action, *, name=None, **bindings):
        entries = self.source.setdefault("timelines", {}).setdefault(clip, [])
        entries.append({"tick": tick, "id": name or action, "track": track, "action": action, **bindings})
        return self

    def save(self, file):
        data = self.source
        validate(data)
        dest = Path(file)
        dest.parent.mkdir(parents=True, exist_ok=True)
        from .compiler import save_atomic

        save_atomic(dest, document(data))
        return dest
