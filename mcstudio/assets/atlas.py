"""Read a selected, unpacked atlas.lock/1 delivery. No connection to Atlas is needed."""

import re
from collections import defaultdict
from dataclasses import dataclass, field

from studio_common.project import MB, sha

from . import native
from .paths import Problem, document, issue, local, read_bytes, relative

MANIFEST = "atlas.lock.json"
GAME = "1.21.1"
MAX_BATCH = 256 * MB
MAX_ITEMS = 4096


@dataclass
class Item:
    entry: dict
    issues: list = field(default_factory=list)
    content: bytes | None = None
    doc: dict | None = None
    derived: dict | None = None
    facts: dict = field(default_factory=dict)

    @property
    def identity(self):
        return native.identity(self.doc, self.entry["path"]) if self.doc else (None, None)

    def report(self):
        fmt, native_id = self.identity
        return {
            "id": self.entry.get("id"),
            "format": fmt,
            "nativeId": native_id,
            "path": self.entry.get("path"),
            "version": self.entry.get("version"),
            "sourceRelease": self.entry.get("sourceRelease"),
            "requires": self.entry.get("requires"),
            "replacements": self.entry.get("replacements"),
            "sha256": self.entry.get("sha256"),
            "issues": self.issues,
            **self.facts,
            **({"template": self.derived} if self.derived else {}),
        }


def parse_manifest(data):
    lock = document(data)
    if lock.get("format") != "atlas.lock/1":
        raise Problem("unsupported_format", "Expected atlas.lock/1")
    if lock.get("minecraft") != GAME:
        raise Problem("minecraft_version", f"Expected Minecraft {GAME}")
    entries = lock.get("assets")
    if not isinstance(entries, list) or not 1 <= len(entries) <= MAX_ITEMS:
        raise Problem("invalid_manifest", f"Expected 1 to {MAX_ITEMS} assets")
    return lock


def check_entry(entry):
    for key in ("id", "version", "origin", "sourceRelease", "path"):
        if not isinstance(entry.get(key), str) or not entry[key].strip():
            raise Problem("invalid_manifest", f"Expected a non-empty {key}", field=key)
    for key in ("source", "sha256"):
        check_digest(entry.get(key), key)
    for key in ("requires", "replacements"):
        expected = list if key == "requires" else dict
        if not isinstance(entry.get(key), expected) or not all(isinstance(v, str) for v in entry[key]):
            raise Problem("invalid_manifest", f"Invalid {key}", field=key)
    if not all(isinstance(v, str) for v in entry["replacements"].values()):
        raise Problem("invalid_manifest", "Expected replacement block IDs", field="replacements")
    if not relative(entry["path"]).endswith(".json"):
        raise Problem("invalid_path", "A working file must be JSON")


def check_digest(value, field):
    if not isinstance(value, str) or not re.fullmatch("[0-9a-f]{64}", value):
        raise Problem("invalid_manifest", "Expected a SHA-256 digest", field=field)


def component(entry):
    """Template presence and batch options do not change the editable component."""
    result = {k: v for k, v in entry.items() if k != "template"}
    result["requires"] = sorted(result["requires"])
    return result


def collisions(items, key, code):
    groups = defaultdict(list)
    for item in items:
        for value in key(item):
            if isinstance(value, str):
                groups[value.casefold()].append(item)
    for value, group in groups.items():
        if len(group) > 1:
            for item in group:
                other = group[0] if group[0] is not item else group[1]
                item.issues.append(
                    {
                        "code": code,
                        "message": "Duplicate identifier or path within delivery",
                        "value": value,
                        "occupiedBy": other.entry.get("id"),
                        "path": other.entry.get("path"),
                    }
                )


def _paths(item):
    yield item.entry.get("path")
    template = item.entry.get("template")
    if isinstance(template, dict):
        yield template.get("path")


def read_delivery(source):
    raw = read_bytes(local(source, MANIFEST), 8 * MB)
    lock = parse_manifest(raw)
    items = [Item(e if isinstance(e, dict) else {}) for e in lock["assets"]]
    collisions(items, lambda item: [item.entry.get("id")], "duplicate_id")
    collisions(items, _paths, "duplicate_path")
    remaining = MAX_BATCH

    def checked(record):
        nonlocal remaining
        path = record["path"]
        data = read_bytes(local(source, path), min(remaining, 48 * MB))
        remaining -= len(data)
        actual = sha(data)
        if actual != record["sha256"]:
            raise Problem(
                "digest_mismatch",
                "Delivery bytes differ from the manifest",
                path=path,
                expected=record["sha256"],
                actual=actual,
            )
        return data

    for item in items:
        entry = item.entry
        try:
            check_entry(entry)
            data = checked(entry)
            doc = document(data)
            native.identity(doc, entry["path"])
            item.content, item.doc = data, doc
        except (OSError, ValueError, RecursionError) as exc:
            item.issues.append(issue(exc, "source_read"))
        if "template" in entry:
            try:
                t = entry["template"]
                if not isinstance(t, dict) or not relative(t.get("path")).endswith(".nbt"):
                    raise Problem("invalid_template", "Expected a relative .nbt path")
                check_digest(t.get("sha256"), "template.sha256")
                checked(t)
                item.derived = {"path": t["path"], "sha256": t["sha256"], "state": "derived_skipped"}
            except (OSError, ValueError, RecursionError) as exc:
                item.issues.append({**issue(exc, "template_read"), "field": "template"})
    collisions(items, lambda item: ["|".join(item.identity)] if item.doc else [], "duplicate_native_id")
    return raw, items
