"""Small, path-aware validators shared by the compiler, editor and MCP."""

from __future__ import annotations

import json
import math
import re
from pathlib import Path

FORMAT = "propstudio/1"
VERSION = "0.4.2"
NAME = re.compile("[a-z][a-z0-9_]{0,95}")
NS = re.compile("[a-z][a-z0-9_]{1,63}")
RID = re.compile(r"[a-z0-9_.-]+:[a-z0-9_.-]+(?:/[a-z0-9_.-]+)*")
COLOR = re.compile("#[0-9a-fA-F]{6}")
DEVICES = frozenset(["con", "nul", "aux", "prn", *[f"{t}{i}" for t in ("com", "lpt") for i in range(10)]])
MAX_SOURCE = 16 * 1024 * 1024


class PropError(ValueError):
    """An actionable source or output error."""


def require(condition, message):
    if not condition:
        raise PropError(message)


def mapping(value, at, allowed=None):
    require(isinstance(value, dict) and all(isinstance(k, str) for k in value), f"{at} must be an object")
    if allowed is not None:
        unknown = value.keys() - set(allowed)
        require(not unknown, f"{at}: unknown field(s) {', '.join(sorted(unknown))}")
    return value


def array(value, at, lo=0, hi=256):
    require(isinstance(value, list) and lo <= len(value) <= hi, f"{at} must be a list of {lo}..{hi} entries")
    return value


def string(value, at, limit=256):
    require(
        isinstance(value, str) and 0 < len(value) <= limit and value.strip(),
        f"{at} must be nonempty text (max {limit})",
    )
    require(
        all(32 <= ord(c) and not 0xD800 <= ord(c) <= 0xDFFF for c in value),
        f"{at}: invalid control character or surrogate",
    )
    return value


def choice(value, at, choices):
    require(
        isinstance(value, str) and value in choices, f"{at}: expected one of {', '.join(sorted(choices))}"
    )
    return value


def identifier(value, at):
    require(
        NAME.fullmatch(string(value, at)) and value not in DEVICES,
        f"{at}: invalid name {value!r}, use [a-z][a-z0-9_]*",
    )
    return value


def namespace(value):
    require(
        NS.fullmatch(string(value, "namespace"))
        and value not in DEVICES | {"minecraft", "neoforge", "forge", "java", "fml"},
        f"Invalid or reserved mod namespace {value!r}",
    )
    return value


def resource(value, at):
    require(RID.fullmatch(string(value, at)), f"{at}: expected namespace:path")
    for part in re.split("[:/]", value):
        require(
            part not in (".", "..") and not part.endswith(".") and part.split(".")[0] not in DEVICES,
            f"{at}: invalid resource path {value!r}",
        )
    return value


def color(value, at):
    require(COLOR.fullmatch(string(value, at)), f"{at}: expected #rrggbb")
    return value.lower()


def boolean(value, at):
    require(isinstance(value, bool), f"{at} must be a boolean")
    return value


def number(value, at, lo, hi, *, integer=False):
    types = (int,) if integer else (int, float)
    require(
        type(value) in types and lo <= value <= hi and math.isfinite(value),
        f"{at}: expected {'integer' if integer else 'number'} in [{lo}, {hi}]",
    )
    return value


def vector(value, at, lo=-32, hi=48, length=3):
    return [number(v, at, lo, hi) for v in array(value, at, length, length)]


def box(value, at, lo=-16, hi=32):
    b = vector(value, at, lo, hi, 6)
    require(all(b[k + 3] - b[k] >= 0.001 for k in range(3)), f"{at}: expected x1 < x2, y1 < y2 and z1 < z2")
    return b


def boxes(values, at):
    return [box(b, f"{at}[{i}]") for i, b in enumerate(array(values, at, hi=64))]


def unique(rows):
    result = {}
    for key, value in rows:
        require(key not in result, f"Duplicate JSON field {key}")
        result[key] = value
    return result


def decode(data):
    def invalid(value):
        raise PropError(f"Invalid JSON value {value}")

    require(len(data) <= MAX_SOURCE, "PropStudio source exceeds 16 MiB")
    try:
        if isinstance(data, bytes):
            data = data.decode("utf-8-sig")
        return json.loads(data, object_pairs_hook=unique, parse_constant=invalid)
    except (RecursionError, UnicodeError, json.JSONDecodeError) as exc:
        raise PropError(f"Invalid JSON: {exc}") from exc


def read_json(filename):
    path = Path(filename)
    require(path.is_file() and path.stat().st_size <= MAX_SOURCE, f"Missing or oversized source {path}")
    return decode(path.read_bytes())


def dump(value, *, compact=False):
    return (
        json.dumps(
            value,
            ensure_ascii=False,
            allow_nan=False,
            indent=None if compact else 2,
            separators=(",", ":") if compact else None,
        )
        + "\n"
    ).encode("utf-8")


def inside(root, relative):
    """Resolve a portable input under its source root. Reject drive names, ADS and symlink escapes."""
    string(relative, "path", 512)
    parts = relative.split("/")
    require(
        "\\" not in relative
        and ":" not in relative
        and all(
            p
            and p not in (".", "..")
            and not p.endswith((" ", "."))
            and p.split(".")[0].lower() not in DEVICES
            for p in parts
        ),
        f"Expected a relative path without parent segments: {relative}",
    )
    base = Path(root).resolve()
    path = base.joinpath(*parts).resolve()
    require(path.is_relative_to(base), f"Path leaves the project: {relative}")
    return path
