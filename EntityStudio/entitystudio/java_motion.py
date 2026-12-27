"""Recognize common numeric Java helper calls as editable suggestions. Never load a mod."""

from __future__ import annotations

import math
import re
from pathlib import Path

from .molang import compile_expr, evaluate
from .motion import Motion, compile_graph
from .schema import number, require

TASK = re.compile(r"\b(walk|swing|flap|bob|chainSwing|chainFlap|chainWave)\s*\(")
KEY = re.compile(r"(?:this\.)?([a-zA-Z_$][\w$]*)$")


def translate(rig, source, *, mapping=None, clip="idle", strict=False):
    require(
        isinstance(source, str) and len(source) <= 2_000_000,
        "Expected Java source under 2 MB",
    )
    require(clip in rig["clips"], "Unknown base clip")
    lookup = {b["name"]: b["name"] for b in rig["bones"]}
    lookup.update({v: k for k, v in rig.get("imported", {}).get("bones", {}).items()})
    require(
        set((mapping or {}).values()) <= set(lookup.values()), "Unknown target bone"
    )
    lookup.update(mapping or {})
    text = re.sub(
        r'//[^\r\n]*|/\*.*?\*/|"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'',
        lambda m: "\n" * m[0].count("\n") + " ",
        source,
        flags=re.DOTALL,
    )
    constants = {}

    def scalar(v):
        v = re.sub(r"(?<=\d)[fFdD]\b", "", v.strip()).replace("Math.PI", "math.pi")
        v = re.sub(r"\((?:float|double)\)", "", v)
        v = re.sub(r"\b[a-zA-Z_]\w*\b", lambda m: str(constants.get(m[0], m[0])), v)
        code = compile_expr(v)
        require(not any(x.startswith("@") for x in code), "Expected numeric constant")
        return evaluate(code, {})

    for m in re.finditer(
        r"\b(?:float|double|int)\s+(\w+)\s*=\s*([^;\n]{1,160});", text
    ):
        try:
            constants[m[1]] = scalar(m[2])
        except ValueError:
            pass
    arrays = {}
    for m in re.finditer(
        r"\b(\w+)\s*=\s*(?:new\s+\w+\s*\[\s*\]\s*)?\{([^{};]{1,4096})\}", text
    ):
        arrays[m[1]] = [x.strip() for x in m[2].split(",") if x.strip()]

    def bone(item):
        match = KEY.fullmatch(item)
        require(match and match[1] in lookup, "Unmapped bone " + item)
        return lookup[match[1]]

    graph = Motion(clip)
    diagnostics = []
    converted = []
    for match in TASK.finditer(text):
        name = match[1]
        line = text.count("\n", 0, match.start()) + 1
        try:
            start = match.end()
            depth = 1
            args = []
            for i in range(start, min(len(text), start + 2048)):
                c = text[i]
                if c == "(":
                    depth += 1
                elif c == ")":
                    depth -= 1
                if (c == "," and depth == 1) or not depth:
                    args.append(text[start:i].strip())
                    start = i + 1
                if not depth:
                    break
            chain = name.startswith("chain")
            require(
                depth == 0 and len(args) == (6 if chain or name == "bob" else 8),
                "Unsupported call signature",
            )
            if chain:
                key = args[0].removeprefix("this.")
                require(key in arrays, "Expected named bone array")
                bones = [bone(x) for x in arrays[key]]
            else:
                bones = [bone(args[0])]
            speed, degree = map(scalar, args[1:3])
            require(speed > 0, "Expected positive speed")
            time, weight = args[-2:]
            walking = time in (
                "limbSwing",
                "walkTime",
                "walkAnimationPosition",
                "limbSwingPosition",
            )
            require(
                walking or time in ("ageInTicks", "ticksExisted", "tickCount", "age"),
                "Unknown animation clock " + time,
            )
            if walking:
                require(
                    weight in ("limbSwingAmount", "walkSpeed", "walkAnimationSpeed"),
                    "Unknown stride input " + weight,
                )
            else:
                degree *= scalar(weight)
            axis = {
                "walk": "pitch",
                "flap": "roll",
                "swing": "yaw",
                "bob": "y",
                "chainSwing": "yaw",
                "chainFlap": "roll",
                "chainWave": "pitch",
            }[name]
            bias = delay = 0
            bounce = False
            phase = 90
            if not chain:
                require(
                    args[3] in ("true", "false"), "Expected constant invert or bounce"
                )
            if name == "bob":
                bounce = args[3] == "true"
                phase = 0
                if not bounce:
                    bias = degree
                degree = -degree
            else:
                sign = 1 if axis == "pitch" else -1
                if chain:
                    delay = -scalar(args[3]) * math.pi / (2 * len(bones) * speed)
                    phase = 0
                else:
                    if args[3] == "true":
                        sign *= -1
                    phase += math.degrees(scalar(args[4]))
                    bias = (
                        sign
                        * math.degrees(scalar(args[5]))
                        * (1 if walking else scalar(weight))
                    )
                degree *= sign * 180 / math.pi
            graph.wave(
                bones,
                axis=axis,
                amplitude=degree,
                period=math.tau / speed,
                phase=phase,
                bias=bias,
                delay=delay,
                clock="walk" if walking else "time",
                bounce=bounce,
            )
            try:
                compile_graph(rig, graph.data)
            except ValueError:
                graph.nodes.pop()
                raise
            converted.append({"line": line, "helper": name, "bones": bones})
        except (ValueError, ArithmeticError) as error:
            diagnostics.append({"line": line, "helper": name, "reason": str(error)})
        require(len(converted) + len(diagnostics) <= 512, "Too many helper calls")
    if strict:
        require(not diagnostics, "Unresolved Java helpers: " + str(diagnostics[:4]))
    require(converted or diagnostics, "No supported Java animation helpers found")
    if any(n["clock"] == "walk" for n in graph.nodes):
        graph.sample(0, ground_speed=3)
    return graph.document(), {
        "converted": converted,
        "unresolved": diagnostics,
        "scope": "helper calls only, no Java control flow",
    }


def read_java(path):
    f = Path(path)
    require(
        f.suffix == ".java" and f.stat().st_size <= 2_000_000,
        "Expected Java source under 2 MB",
    )
    return f.read_text("utf-8-sig")


def captured_clip(rig, doc, *, loop=False):
    """Read a bounded series of Minecraft local poses, and convert radians and axes to Studio deltas."""
    require(doc.get("format") == "entitystudio.capture/1", "Unknown capture format")
    rest = doc["rest"]
    require(
        rest and set(rest) <= {b["name"] for b in rig["bones"]}, "Unknown captured bone"
    )
    frames = doc["frames"]
    require(2 <= len(frames) <= 1201 and frames[0]["tick"] == 0, "Start capture at 0")
    tracks = {k: [] for k in rest}

    def check(v):
        require(isinstance(v, list) and len(v) == 9, "Expected XYZ + rotations + scale")
        for n in v:
            number(n, -36000, 36000, "pose")
        require(min(v[6:]) > 0, "Expected positive scales")

    previous = -1
    for row in frames:
        tick = row["tick"]
        number(tick, previous + 1, 1200, "capture tick", integer=True)
        previous = tick
        require(row["parts"].keys() == rest.keys(), "Missing captured part")
        for k, a in rest.items():
            b = row["parts"][k]
            check(a)
            check(b)
            out = [
                (b[i] - a[i])
                * (1 if i in (0, 3) else -1)
                * (1 if i < 3 else 180 / math.pi)
                for i in range(6)
            ]
            tracks[k].append([tick, *out, *[b[i] / a[i] for i in range(6, 9)]])
    require(previous >= 2, "Capture must span two ticks")
    if loop:
        for frames in tracks.values():
            frames[-1][1:] = frames[0][1:]
    return {"length": previous, "loop": loop, "curve": "linear", "tracks": tracks}
