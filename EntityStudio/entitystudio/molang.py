"""Bounded expression-only MoLang. Shared postfix instructions, no source execution."""

from __future__ import annotations

import math
import re
from functools import lru_cache

from .schema import number, require

TOKEN = re.compile(
    r"(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?|[a-z_]\w*(?:\.[a-z_]\w*)?|&&|\|\||==|!=|>=|<=|[!()?:,+*/%<>-]",
    re.ASCII,
)
PREC = {
    "||": 1,
    "&&": 2,
    "==": 3,
    "!=": 3,
    "<": 4,
    ">": 4,
    "<=": 4,
    ">=": 4,
    "+": 5,
    "-": 5,
    "*": 6,
    "/": 6,
    "%": 6,
}
UNARY = {
    "neg": lambda x: -x,
    "!": lambda x: not x,
    "sin": lambda x: math.sin(math.radians(x)),
    "cos": lambda x: math.cos(math.radians(x)),
    "abs": abs,
    "sqrt": lambda x: math.sqrt(max(0, x)),
    "floor": math.floor,
    "ceil": math.ceil,
    "round": lambda x: math.floor(x + 0.5),
    "trunc": math.trunc,
    "asin": lambda x: math.degrees(math.asin(max(-1, min(1, x)))),
    "acos": lambda x: math.degrees(math.acos(max(-1, min(1, x)))),
    "atan": lambda x: math.degrees(math.atan(x)),
}
BINARY = {
    "+": lambda a, b: a + b,
    "-": lambda a, b: a - b,
    "*": lambda a, b: a * b,
    "/": lambda a, b: a / b if b else 0,
    "%": lambda a, b: math.fmod(a, b) if b else 0,
    "<": lambda a, b: a < b,
    ">": lambda a, b: a > b,
    "<=": lambda a, b: a <= b,
    ">=": lambda a, b: a >= b,
    "==": lambda a, b: a == b,
    "!=": lambda a, b: a != b,
    "&&": lambda a, b: bool(a and b),
    "||": lambda a, b: bool(a or b),
    "min": min,
    "max": max,
    "pow": math.pow,
    "atan2": lambda a, b: math.degrees(math.atan2(a, b)),
}
TERNARY = {
    "?": lambda a, b, c: b if a else c,
    "lerp": lambda a, b, c: a + (b - a) * c,
    "clamp": lambda a, b, c: min(max(a, b), c),
}
ARITY = {op: n for n, group in enumerate((UNARY, BINARY, TERNARY), 1) for op in group}
DEFAULTS = {
    "anim_time": 0,
    "life_time": 0,
    "ground_speed": 0,
    "vertical_speed": 0,
    "modified_distance_moved": 0,
    "head_y_rotation": 0,
    "head_x_rotation": 0,
    "yaw_speed": 0,
    "limb_swing": 0,
    "limb_swing_amount": 0,
    "is_on_ground": 1,
    "is_moving": 0,
    "is_in_water": 0,
    "is_sprinting": 0,
    "is_sneaking": 0,
    "health": 20,
    "max_health": 20,
    "hurt_time": 0,
    "is_attacking": 0,
}
ALIASES = {
    "distance_moved": "modified_distance_moved",
    "walk_distance": "modified_distance_moved",
    "head_yaw": "head_y_rotation",
    "head_pitch": "head_x_rotation",
    "is_on_land": "is_on_ground",
    "target_y_rotation": "head_y_rotation",
    "target_x_rotation": "head_x_rotation",
    "speed": "ground_speed",
    "limb_swing_speed": "limb_swing_amount",
}


@lru_cache(maxsize=2048)
def compile_expr(text):
    """Parse one scalar. Only known numeric inputs and built-ins are accessible."""
    require(
        isinstance(text, str) and len(text) <= 1024,
        "Expression exceeds 1024 characters",
    )
    text = text.lower().strip().removesuffix(";").strip()
    if text.startswith("return "):
        text = text[7:].strip()
    tokens = []
    offset = 0
    while offset < len(text):
        if text[offset].isspace():
            offset += 1
            continue
        m = TOKEN.match(text, offset)
        require(
            m is not None and len(tokens) < 192,
            f"Invalid or excessive expression at {offset}",
        )
        tokens.append(m[0])
        offset = m.end()
    tokens.append("")
    cursor = 0
    out = []

    def take(expected=None):
        nonlocal cursor
        token = tokens[cursor]
        require(
            token and (expected is None or expected == token),
            f"Expected {expected or 'operand'}",
        )
        cursor += 1
        return token

    def expr(minimum=0, depth=0):
        require(depth < 32, "Expression too deep")
        token = take()
        if token in ("+", "-", "!"):
            expr(7, depth + 1)
            if token != "+":
                out.append("neg" if token == "-" else "!")
        elif token == "(":
            expr(0, depth + 1)
            take(")")
        elif token[0] in "0123456789.":
            value = float(token)
            number(value, -1e12, 1e12, "constant")
            out.append("#" + str(value))
        elif token in ("true", "false", "math.pi", "math.e", "pi"):
            value = {"true": 1, "false": 0, "math.e": math.e}.get(token, math.pi)
            out.append("#" + str(value))
        elif token.startswith("math."):
            op = token[5:]
            if op == "mod":
                op = "%"
            require(op in ARITY and op != "neg", "Unknown math function " + token)
            take("(")
            for i in range(ARITY[op]):
                if i:
                    take(",")
                expr(0, depth + 1)
            take(")")
            out.append(op)
        else:
            prefix, _, name = token.partition(".")
            name = ALIASES.get(name, name)
            require(
                prefix in ("q", "query", "v", "variable") and name in DEFAULTS,
                "Unknown input " + token,
            )
            if tokens[cursor] == "(":
                take("(")
                if (
                    name in ("head_x_rotation", "head_y_rotation")
                    and tokens[cursor] == "0"
                ):
                    take("0")
                take(")")
            out.append("@" + name)
        while PREC.get(tokens[cursor], -1) >= minimum:
            op = take()
            expr(PREC[op] + 1, depth + 1)
            out.append(op)
        if minimum == 0 and tokens[cursor] == "?":
            take("?")
            expr(0, depth + 1)
            take(":")
            expr(0, depth + 1)
            out.append("?")

    expr()
    require(not tokens[cursor], "Unexpected input " + tokens[cursor])
    return tuple(out)


def evaluate(code, inputs):
    stack = []
    for tok in code:
        if tok[0] == "#":
            stack.append(float(tok[1:]))
        elif tok[0] == "@":
            stack.append(inputs.get(tok[1:], DEFAULTS[tok[1:]]))
        else:
            n = ARITY[tok]
            try:
                v = float((UNARY, BINARY, TERNARY)[n - 1][tok](*stack[-n:]))
            except (ValueError, OverflowError, ZeroDivisionError):
                v = 0
            del stack[-n:]
            stack.append(v if math.isfinite(v) else 0)
    return stack[0]


def context(tick, life=None, yaw=0, pitch=0, inputs=None):
    return {
        "life_time": (tick if life is None else life) / 20,
        "head_y_rotation": yaw,
        "head_x_rotation": pitch,
        **(inputs or {}),
        "anim_time": tick / 20,
    }


def apply(drivers, values, t, queries):
    if not drivers:
        return values
    if len(values) < 9:
        values = list(values) + [1] * 3
    else:
        values = list(values)
    for d in drivers:
        axis = d["axis"]
        weights = d["weights"]

        def at(i, weights=weights, d=d):
            row = weights[min(i, len(weights) - 1)]
            return sum(
                evaluate(d["programs"][row[k]], queries) * row[k + 1]
                for k in range(0, len(row), 2)
            )

        i = max(0, math.floor(t))
        a = at(i)
        v = a if t == i or len(weights) == 1 else a + (at(i + 1) - a) * (t - i)
        if not math.isfinite(v):
            v = 1 if axis >= 6 else 0
        values[axis] = (
            min(32, max(0.0001, v))
            if axis >= 6
            else min(36000, max(-36000, v)) * (-1 if axis in (2, 4, 5) else 1)
        )
    return values


def validate_drivers(clip):
    require(isinstance(clip["drivers"], dict), "Expected a driver map")
    for name, entries in clip["drivers"].items():
        require(
            name in clip["tracks"]
            and isinstance(entries, list)
            and 1 <= len(entries) <= 9,
            "Invalid driver bone " + name,
        )
        axes = set()
        for d in entries:
            require(
                isinstance(d, dict) and set(d) == {"axis", "programs", "weights"},
                "Invalid driver",
            )
            axis = d["axis"]
            number(axis, 0, 8, "axis", integer=True)
            require(axis not in axes, "Duplicate axis")
            axes.add(axis)
            require(
                isinstance(d["programs"], list) and 1 <= len(d["programs"]) <= 4804,
                "Invalid program count",
            )
            for code in d["programs"]:
                require(
                    isinstance(code, list) and 1 <= len(code) <= 192, "Invalid program"
                )
                size = 0
                for tok in code:
                    require(
                        isinstance(tok, str) and 1 <= len(tok) <= 64,
                        "Invalid instruction",
                    )
                    if tok.startswith("#"):
                        number(float(tok[1:]), -1e12, 1e12, "literal")
                    elif tok.startswith("@"):
                        require(tok[1:] in DEFAULTS, "Unknown query")
                    else:
                        require(
                            tok in ARITY and size >= ARITY[tok],
                            "Unknown or unbalanced instruction",
                        )
                        size -= ARITY[tok]
                    size += 1
                require(size == 1, "Invalid program result")
            require(
                isinstance(d["weights"], list)
                and len(d["weights"]) in (1, clip["length"] + 1),
                "Wrong driver duration",
            )
            for row in d["weights"]:
                require(
                    isinstance(row, list) and len(row) in (2, 4, 6, 8),
                    "Invalid blend weights",
                )
                for i in range(0, len(row), 2):
                    number(
                        row[i], 0, len(d["programs"]) - 1, "program index", integer=True
                    )
                    number(row[i + 1], -4, 4, "weight")
