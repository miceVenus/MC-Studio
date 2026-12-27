"""Small JSON substitution language. No attribute access, Python eval, loops or I/O."""

from __future__ import annotations

import ast
import math
import operator
import re

from .common import StudioError, mapping, number, require

BINARY = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
}
CALLS = {
    "min": min,
    "max": max,
    "abs": abs,
    "round": round,
    "floor": math.floor,
    "ceil": math.ceil,
    "sqrt": math.sqrt,
    "sin": math.sin,
    "cos": math.cos,
    "rad": math.radians,
    "int": int,
}


def expression(text, params):
    require(
        isinstance(text, str) and len(text) <= 256,
        "Expected an arithmetic expression of at most 256 characters",
        "parameter",
    )

    def bounded(v):
        require(abs(number(v)) <= 1e12, "Expression result out of range", "parameter")
        return v

    def run(node):
        if isinstance(node, ast.Constant):
            return bounded(node.value)
        if isinstance(node, ast.Name):
            if node.id == "pi":
                return math.pi
            require(node.id in params, f"Unknown parameter {node.id}", "parameter")
            return bounded(params[node.id])
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            return run(node.operand) * (-1 if isinstance(node.op, ast.USub) else 1)
        if isinstance(node, ast.BinOp) and type(node.op) in BINARY:
            return bounded(BINARY[type(node.op)](run(node.left), run(node.right)))
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id in CALLS
            and not node.keywords
            and len(node.args) <= 16
        ):
            return bounded(CALLS[node.func.id](*(run(arg) for arg in node.args)))
        raise StudioError("parameter", f"Unsupported expression {text!r}")

    try:
        return run(ast.parse(text, mode="eval").body)
    except StudioError:
        raise
    except (SyntaxError, ValueError, TypeError, ArithmeticError) as exc:
        raise StudioError("parameter", f"Invalid expression {text!r}: {exc}") from exc


def expand(value, params):
    if isinstance(value, dict):
        if set(value) == {"$param"}:
            key = value["$param"]
            require(isinstance(key, str) and key in params, f"Missing parameter {key!r}", "parameter")
            return params[key]
        if set(value) == {"$expr"}:
            return expression(value["$expr"], params)
        return {k: expand(v, params) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [expand(v, params) for v in value]
    return value


def scope(parent, changes):
    result = dict(parent)
    for key, val in mapping(changes, "params").items():
        require(
            isinstance(key, str) and re.fullmatch(r"[^\W\d]\w{0,79}", key) and key != "pi",
            f"Invalid parameter name {key!r}",
            "parameter",
        )
        result[key] = expand(val, parent)
    return result


def node_values(node, params):
    # Group children must be resolved in their own scope. Don't touch arbitrary NBT.
    skip = {
        "nodes",
        "left",
        "right",
        "blocks",
        "nbt",
        "params",
        "overrides",
        "path_nodes",
        "elements",
        "patches",
        "value",
    }
    return {k: v if k in skip else expand(v, params) for k, v in node.items()}
