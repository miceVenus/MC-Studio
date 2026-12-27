"""Shared diagnostics and file handling. No log output from library calls."""

from __future__ import annotations

import json
import math
import os
import re
import tempfile
from pathlib import Path
from typing import Any

FORMAT = "blockstudio.scene/1"
VERSION = 3955
GAME = "1.21.1"
MAX_VOLUME = 4_194_304
RESOURCE = re.compile(r"[a-z0-9_.-]+:[a-z0-9_./-]+")
BAD_PATHS = {"", ".", "..", "con", "prn", "aux", "nul"} | {
    f"{base}{n}" for base in ("com", "lpt") for n in range(1, 10)
}


class StudioError(ValueError):
    def __init__(self, code: str, message: str, *, at: str = "", **details: Any):
        self.code = code
        self.at = at
        self.message = message
        self.details = details
        super().__init__(message)

    def as_dict(self) -> dict:
        d = {"code": self.code, "message": self.message}
        if self.at:
            d["at"] = self.at
        return {**d, **self.details}


def require(condition, message: str, code: str = "invalid_input", **details):
    if not condition:
        raise StudioError(code, message, **details)


def resource(value: str) -> str:
    require(
        isinstance(value, str) and RESOURCE.fullmatch(value),
        f"Expected a lowercase namespace:path, got {value!r}",
        "invalid_id",
    )
    for part in value.replace(":", "/").split("/"):
        require(
            part not in BAD_PATHS and not part.endswith(".") and part.split(".")[0] not in BAD_PATHS - {""},
            f"Unsafe resource segment {part!r} in {value}",
            "invalid_id",
        )
    return value


def integer(n, lo=-(2**31), hi=2**31 - 1) -> int:
    require(type(n) is int and lo <= n <= hi, f"Expected an integer in [{lo}, {hi}], got {n!r}")
    return n


def number(n):
    require(type(n) in (int, float) and math.isfinite(n), f"Expected a finite number, got {n!r}")
    return n


def mapping(d, label="object") -> dict:
    require(isinstance(d, dict), f"Expected a JSON object for {label}")
    return d


def items(seq, label="items") -> list:
    require(isinstance(seq, (list, tuple)), f"Expected an array for {label}")
    return seq


def keys(obj, allowed: str, mandatory: str = ""):
    mapping(obj)
    missing = set(mandatory.split()) - obj.keys()
    extra = obj.keys() - set(allowed.split())
    require(not missing, f"Missing {', '.join(sorted(missing))}", "missing_field")
    require(
        not extra, f"Unknown field(s) {', '.join(sorted(extra))}", "unknown_field", allowed=allowed.split()
    )


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, f"Duplicate JSON key {key!r}", "duplicate_key")
        result[key] = value
    return result


def loads(data):
    try:
        return json.loads(data, object_pairs_hook=_pairs, parse_constant=number)
    except json.JSONDecodeError as exc:
        raise StudioError("json", exc.msg, line=exc.lineno, column=exc.colno) from exc


def load(path: Path | str):
    return loads(Path(path).read_text(encoding="utf-8-sig"))


def dumps(obj, *, pretty=False) -> str:
    return json.dumps(
        obj,
        ensure_ascii=False,
        allow_nan=False,
        indent=2 if pretty else None,
        separators=None if pretty else (",", ":"),
    )


def save(path: Path | str, data: bytes | str | dict | list) -> Path:
    """One atomic file at a time. Never remove unrelated output files."""
    dest = Path(path)
    if not isinstance(data, (bytes, str)):
        data = dumps(data, pretty=True) + "\n"
    if isinstance(data, str):
        data = data.encode("utf-8")
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(dir=dest.parent, prefix=f".{dest.name}-")
    try:
        with os.fdopen(fd, "wb") as sink:
            sink.write(data)
        os.replace(temp, dest)
    finally:
        Path(temp).unlink(missing_ok=True)
    return dest
