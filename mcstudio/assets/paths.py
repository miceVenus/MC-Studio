"""Path and byte checks shared by preflight, history and publication."""

import json
import os
import re
import stat
from pathlib import Path

from studio_common.project import MB, loads


class Problem(ValueError):
    def __init__(self, code, message, **details):
        self.issue = {"code": code, "message": message, **details}
        super().__init__(message)


def issue(exc, fallback="invalid_input"):
    if isinstance(exc, Problem):
        return exc.issue
    if hasattr(exc, "as_dict"):
        return exc.as_dict()
    if isinstance(exc, json.JSONDecodeError):
        return {"code": "json", "message": exc.msg, "line": exc.lineno, "column": exc.colno}
    data = {"code": fallback, "message": str(exc)}
    if getattr(exc, "field", None):
        data["field"] = exc.field
    return data


def document(data):
    obj = loads(data.decode("utf-8-sig"))
    if not isinstance(obj, dict):
        raise Problem("invalid_document", "Expected a JSON object")
    return obj


def directory(path):
    root = Path(path).resolve(strict=True)
    if not root.is_dir():
        raise Problem("directory_required", "Expected an existing directory", path=str(path))
    return root


def relative(name):
    # Accept the same portable spelling on Windows and POSIX, including device names with extensions.
    if not isinstance(name, str) or len(name) > 1024:
        raise Problem("unsafe_path", "Expected a relative path")
    for part in name.split("/"):
        if (
            not part
            or part.endswith((".", " "))
            or re.search(r'[\\:*?"<>|\x00-\x1f]', part)
            or re.fullmatch(r"con|prn|aux|nul|com[1-9¹²³]|lpt[1-9¹²³]", part.split(".")[0], re.I)
        ):
            raise Problem("unsafe_path", "Expected a portable relative path", path=name)
    return name


def linked(info):
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def local(root, name):
    """Inspect each existing component without following links, including Windows junctions."""
    current = root
    parts = relative(name).split("/")
    for i, part in enumerate(parts):
        with os.scandir(current) as listing:
            for entry in listing:
                if entry.name != part and entry.name.casefold() == part.casefold():
                    raise Problem(
                        "case_conflict", "Path differs only by case", path=name, occupiedBy=entry.name
                    )
        current = current / part
        try:
            info = current.lstat()
        except FileNotFoundError:
            return current.joinpath(*parts[i + 1 :])
        if linked(info):
            raise Problem("unsafe_path", "Links and junctions are not allowed", path=name)
        if i < len(parts) - 1 and not stat.S_ISDIR(info.st_mode):
            raise Problem("occupied_path", "A parent directory is occupied by a file", path=name)
    return current


def read_bytes(path, limit=48 * MB):
    info = path.lstat()
    if linked(info) or not stat.S_ISREG(info.st_mode):
        raise Problem("unsafe_path", "Expected a regular file", path=str(path))
    if info.st_size > limit:
        raise Problem("size_limit", "File exceeds the import size limit", path=str(path))
    with path.open("rb") as stream:
        if not os.path.samestat(info, os.fstat(stream.fileno())):
            raise Problem("changed_file", "File changed during read", path=str(path))
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise Problem("size_limit", "File exceeds the import size limit", path=str(path))
    return data
