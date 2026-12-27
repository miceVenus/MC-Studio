"""Small, explicit dependency records for local WEB exchange directories."""

from __future__ import annotations

import hashlib
import re
import tempfile
from contextlib import contextmanager
from pathlib import Path

from .common import StudioError, load, require, resource

HEX = re.compile("[a-f0-9]{64}")
REBUILD = "Export a fresh directory from the same source revision and keep all relative paths together."


def sha256(path):
    with Path(path).open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def fail(file, field, expected, actual, hint=REBUILD, code="web_mismatch"):
    raise StudioError(
        code,
        f"Check {file} at {field}",
        file=str(file),
        at=field,
        expected=expected,
        actual=actual,
        hint=hint,
    )


def check(file, field, expected, actual, hint=REBUILD, code="web_mismatch"):
    if actual != expected or isinstance(actual, bool) != isinstance(expected, bool):
        fail(file, field, expected, actual, hint, code)


@contextmanager
def context(file, field="$", hint=REBUILD):
    try:
        yield
    except StudioError as exc:
        exc.at = exc.at or field
        exc.details.setdefault("file", str(file))
        if exc.code == "out_of_bounds" and "pos" in exc.details:
            exc.details.setdefault("expected", {"localCellInside": exc.details.get("size")})
            exc.details.setdefault("actual", exc.details["pos"])
        exc.details.setdefault("expected", exc.message)
        exc.details.setdefault("actual", None)
        exc.details.setdefault("hint", hint)
        raise
    except (KeyError, TypeError, IndexError, ValueError, AttributeError, OverflowError, OSError) as exc:
        if isinstance(exc, KeyError):
            field = f"{field}.{exc.args[0]}"
        fail(file, field, "Valid required data", str(exc), hint, "web_input")


def read_doc(path, fmt=None, *, label=None):
    p = Path(path)
    name = label or p.name
    if not p.is_file():
        fail(name, "$", "existing JSON file", None, code="missing_dependency")
    with context(name):
        doc = load(p)
        if not isinstance(doc, dict):
            fail(name, "$", "object", type(doc).__name__)
        if fmt:
            check(
                name,
                "format",
                fmt,
                doc.get("format"),
                "Use the supported format version for this file.",
                "version",
            )
        return doc


def dependency(root, relative, rid, revision=None):
    content = sha256(Path(root) / relative)
    return {
        "id": resource(rid),
        "revision": revision or content,
        "path": str(relative).replace("\\", "/"),
        "sha256": content,
    }


def checked_path(root, relative, file, field):
    if (
        not isinstance(relative, str)
        or not relative
        or ":" in relative
        or "\\" in relative
        or any(part in ("", ".", "..") for part in relative.split("/"))
        or any(ord(t) < 32 for t in relative)
    ):
        fail(file, field, "relative POSIX path inside this delivery", relative, code="web_path")
    base = Path(root).resolve()
    dest = base / relative
    if not dest.resolve().is_relative_to(base) or dest.resolve() != dest:
        fail(file, field, "path without external links", relative, code="web_path")
    if not dest.is_file():
        fail(
            file,
            field,
            relative,
            None,
            "Restore the missing file from the same delivery.",
            "missing_dependency",
        )
    return dest


def verify_hash(root, relative, expected, file, field):
    path = checked_path(root, relative, file, field + ".path")
    actual = sha256(path)
    if actual != expected:
        fail(
            file,
            field + ".sha256",
            expected,
            actual,
            f"Restore {relative} from this revision or export all related files again.",
            "dependency_hash",
        )
    return path


def verify_dependencies(root, doc, file, *, required=()):
    deps = doc.get("dependencies")
    if not isinstance(deps, list):
        fail(file, "dependencies", "array", type(deps).__name__)
    by_path = {}
    for i, entry in enumerate(deps):
        field = f"dependencies[{i}]"
        with context(file, field):
            if not isinstance(entry, dict):
                fail(file, field, "dependency object", entry)
            with context(file, field + ".id"):
                resource(entry["id"])
            rev = entry.get("revision")
            if not isinstance(rev, str) or not rev.strip():
                fail(file, field + ".revision", "nonempty revision", rev)
            relative = entry.get("path")
            if not isinstance(relative, str) or relative in by_path:
                fail(file, field + ".path", "unique relative path", relative)
            verify_hash(root, relative, entry.get("sha256"), file, field)
            by_path[relative] = entry
    for relative in required:
        if relative not in by_path:
            fail(file, "dependencies", relative, None, code="missing_dependency")
    return by_path


@contextmanager
def publish(destination):
    """Only publish a complete, validated new directory. Keep previous successful releases untouched."""
    target = Path(destination).absolute()
    require(
        not target.exists() and not target.is_symlink(),
        "Choose a new, unused output directory.",
        "output_conflict",
        path=str(target),
    )
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent, prefix=".blockstudio-web-") as tmp:
        root = Path(tmp) / "release"
        root.mkdir()
        yield root
        require(
            not target.exists() and not target.is_symlink(),
            "Destination was created during export.",
            "output_conflict",
            path=str(target),
        )
        root.rename(target)
