"""Agent edits against a validated snapshot. Reuse the same dotted paths and history as World/VFX."""

from __future__ import annotations

import re
from copy import deepcopy
from pathlib import Path

from studio_common.project import Project as VersionStore
from studio_common.project import StudioError, revision, update

from .project import Project
from .validation import FORMAT, MAX_SOURCE, array, dump, mapping, require


def _source(source):
    require(
        isinstance(source.document, dict) and source.document.get("format") == FORMAT,
        "Expected a propstudio/1 document",
    )
    if source.path:
        require(not source.path.is_symlink(), "Cannot edit a symbolic link")


def segments(path):
    require(
        isinstance(path, str) and re.fullmatch(r"[a-zA-Z0-9_./~-]{1,256}", path),
        f"Expected a dotted path or JSON pointer: {path}",
    )
    parts = path[1:].split("/") if path.startswith("/") else path.split(".")
    require(
        all(p and p not in ("__proto__", "constructor", "prototype") for p in parts),
        f"Invalid field path {path}",
    )
    return parts


def select(parent, part, path):
    if isinstance(parent, list):
        if part.isdecimal():
            key = int(part)
            require(key < len(parent), f"{path}: index {key} out of bounds")
            return key
        found = [i for i, row in enumerate(parent) if isinstance(row, dict) and row.get("id") == part]
        require(len(found) == 1, f"{path}: expected exactly one list member with id={part!r}")
        return found[0]
    require(isinstance(parent, dict) and part in parent, f"{path}: no such field {part}")
    return part


def field(doc, path):
    node = doc
    for part in segments(path):
        node = node[select(node, part, path)]
    return node


def _brief(value):
    if len(dump(value, compact=True)) <= 512:
        return value
    return {"omitted": True, "length": len(value), "revision": revision(value)}


def _accept(source, doc, *, expect=None, dry_run=True, output=None, strict=False, **metadata):
    current = source.revision
    if expect is not None:
        require(
            isinstance(expect, str) and len(expect) >= 8 and current.startswith(expect),
            f"Revision conflict: observed {current}. Read the source again",
        )
    target = Path(output).absolute() if output is not None else source.path
    if output is not None:
        require(target.suffix.lower() == ".json", "Use a new JSON output")
        require(not target.exists() and not target.is_symlink(), "Patch output must be a new file")
    if not dry_run and output is None:
        require(
            target is not None and expect, "For an in-place edit supply expect from prop_inspect or prop_read"
        )
    project = Project.from_dict(doc, base=target.parent if target else source.base)
    require(len(dump(doc)) <= MAX_SOURCE, "Formatted source exceeds 16 MiB. Extract embedded textures")
    pack = project.compile(strict=strict)
    if output is not None and target.parent.resolve() != source.base and pack.textures.paths:
        require(
            Project.from_dict(doc, base=source.base).compile().revision == pack.revision,
            "Output would resolve a relative PNG to different pixels",
        )
    if not dry_run:
        project.save(target, expected=None if output is not None else current)
    return {
        "ok": True,
        "dry_run": dry_run,
        "written": not dry_run and (output is not None or current != project.revision),
        "path": str(target) if target else None,
        "previous": current,
        "revision": project.revision,
        "packRevision": pack.revision,
        "blocks": len(pack.blocks),
        "states": sum(b.states for b in pack.blocks.values()),
        "warnings": pack.warnings,
        **metadata,
    }


def patch(
    source, changes=None, *, append=None, remove=None, dry_run=True, expect=None, output=None, strict=False
):
    """Set fields, append one item per list, then remove fields or list members in order."""
    _source(source)
    changes = mapping({} if changes is None else changes, "changes")
    append = mapping({} if append is None else append, "append")
    remove = array([] if remove is None else remove, "remove")
    require(1 <= len(changes) + len(append) + len(remove) <= 256, "Provide 1..256 edits")
    doc = deepcopy(source.document)
    edits = []
    for path, value in changes.items():
        segments(path)
        try:
            change = update(doc, path, value)
        except StudioError as exc:
            raise ValueError(f"{path}: {exc} ({exc.field})") from exc
        edits.append({"op": "set", "path": path, "before": _brief(change["before"]), "after": _brief(value)})
    for path, value in append.items():
        items = field(doc, path)
        require(isinstance(items, list), f"{path}: append expects a list")
        items.append(deepcopy(value))
        edits.append({"op": "append", "path": path, "index": len(items) - 1, "after": _brief(value)})
    for path in remove:
        *parents, last = segments(path)
        node = doc
        for part in parents:
            node = node[select(node, part, path)]
        old = node.pop(select(node, last, path))
        edits.append({"op": "remove", "path": path, "before": _brief(old)})
    return _accept(source, doc, expect=expect, dry_run=dry_run, output=output, strict=strict, edits=edits)


class _History(VersionStore):
    def __init__(self, source):
        _source(source)
        require(source.path, "Use an on-disk source for revision history")
        super().__init__(source.document)
        self.path = source.path

    def _accept(self, doc, expect, output, dry_run, **metadata):
        return doc, metadata["restored"]


def history(source):
    return {"ok": True, **_History(source).history()}


def restore(source, revision, *, dry_run=True, expect=None, output=None, strict=False):
    doc, rev = _History(source).restore(revision, dry_run=True)
    return _accept(source, doc, expect=expect, dry_run=dry_run, output=output, strict=strict, restored=rev)
