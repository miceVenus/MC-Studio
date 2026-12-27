"""Portable handoff files. A failed read never mutates the last accepted project."""

from __future__ import annotations

import json
import re
from pathlib import Path, PurePosixPath

from .project import StudioError, read, revision


class ExchangeError(StudioError):
    def __init__(self, file, field, expected, actual, hint="请使用同一修订重新导出交换文件"):
        def short(value):
            return json.dumps(value, ensure_ascii=False, default=str)[:220]

        self.details = {
            "file": str(file),
            "field": field,
            "expected": expected,
            "actual": actual,
            "hint": hint,
        }
        super().__init__(f"{file} · {field} 期望 {short(expected)}，实际 {short(actual)}。{hint}", field)


def expect(file, field, actual, expected, hint=None):
    if actual != expected or (isinstance(expected, (int, bool)) and type(actual) is not type(expected)):
        raise ExchangeError(file, field, expected, actual, *([hint] if hint else []))


def local(root, path):
    name = PurePosixPath(path) if isinstance(path, str) else None
    if not name or not name.parts or name.is_absolute() or ".." in name.parts or "\\" in path or ":" in path:
        raise ExchangeError(root, "path", "交付目录内的相对路径", path)
    directory = Path(root).resolve()
    file = (directory / Path(*name.parts)).resolve()
    if directory not in file.parents or not file.is_file():
        raise ExchangeError(root, path, "目录中的依赖文件", None, "请复制完整目录并保留目录结构")
    return file


def digest(file):
    import hashlib

    with Path(file).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def record(file, identifier, rev=None, path=None):
    h = digest(file)
    return {"id": identifier, "revision": rev or h, "path": path or Path(file).name, "sha256": h}


def checked_document(file, fmt):
    data = read(file)
    if not isinstance(data, dict):
        raise ExchangeError(file, "$", "JSON object", type(data).__name__)
    expect(file, "format", data.get("format"), fmt, "请导出支持的主版本")
    return data


def verify_inputs(file, data, *, same_revision=False):
    entries = data.get("dependencies")
    if not isinstance(entries, list):
        raise ExchangeError(file, "dependencies", "依赖列表", type(entries).__name__)
    index = {}
    for i, d in enumerate(entries):
        key = f"dependencies[{i}]"
        if not isinstance(d, dict):
            raise ExchangeError(file, key, "依赖对象", d)
        for k in ("id", "revision", "path", "sha256"):
            if not isinstance(d.get(k), str) or not d[k]:
                raise ExchangeError(file, key + "." + k, "非空字符串", d.get(k))
        if d["path"] in index:
            raise ExchangeError(file, key + ".path", "不重复", d["path"])
        if same_revision:
            expect(file, key + ".revision", d["revision"], data["revision"])
        target = local(Path(file).parent, d["path"])
        expect(
            file,
            key + ".sha256",
            digest(target),
            d["sha256"],
            "依赖摘要有变，请确认 " + d["path"] + " 并重新导出",
        )
        index[d["path"]] = target
    return index


def signed_seed(seed):
    ident = str(seed)
    if not re.fullmatch(r"-?(0|[1-9]\d{0,18})", ident) or not -(1 << 63) <= int(ident) < (1 << 63):
        raise StudioError("种子超出 64 位十进制整数范围", "seed")
    return ident


def document(fmt, identifier, dependencies, **body):
    doc = {"format": fmt, "id": identifier, "dependencies": dependencies, **body}
    doc["revision"] = revision(doc)
    return doc
