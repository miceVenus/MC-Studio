"""Three-way comparison: recorded delivery, current workspace bytes, incoming component."""

from collections import Counter
from dataclasses import dataclass

from studio_common.project import revision, sha

from . import atlas, native, store
from .paths import Problem, issue, local, read_bytes

READY = {"new", "unchanged"}


@dataclass
class Plan:
    report: dict
    manifest: bytes
    additions: list


def _digest(root, path):
    file = local(root, path)
    try:
        return sha(read_bytes(file))
    except FileNotFoundError:
        return None


def _local_state(saved, current):
    if current is None:
        return "missing"
    return "unchanged" if current == saved["sha256"] else "local_modified"


def _classify(row, item, root, history, occupants):
    if item.issues:
        return "invalid"
    key = row["id"].casefold()
    path = row["path"]
    native_keys = list(native.keys(row))
    saved = history.by_id.get(key)
    for owner in (history.by_path.get(path.casefold()), *(history.by_native.get(k) for k in native_keys)):
        if owner and owner is not saved:
            item.issues.append(
                {
                    "code": "owned",
                    "message": "Another component owns this path or id",
                    "occupiedBy": owner["id"],
                    "path": owner["path"],
                }
            )
            return "conflict"
    for ref, other in ((k[1], p) for k in native_keys for p in occupants.get(k, [])):
        if other != path and (not saved or other != saved["path"]):
            item.issues.append(
                {
                    "code": "native_id_taken",
                    "message": "Native id is already in use",
                    "occupiedBy": other,
                    "value": ref,
                }
            )
            return "conflict"
    current = _digest(root, path)
    if current is not None and (not saved or saved["path"] != path):
        row["currentSha256"] = current
        item.issues.append(
            {
                "code": "unregistered",
                "message": "Existing file has no matching import receipt",
                "occupiedBy": path,
            }
        )
        return "conflict"
    if not saved:
        return "new"
    if path != saved["path"]:
        current = _digest(root, saved["path"])
    before, after = atlas.component(saved["entry"]), atlas.component(item.entry)
    changes = sorted(
        k for k in before.keys() | after.keys() if k not in before or k not in after or before[k] != after[k]
    )
    row.update(
        importedSha256=saved["sha256"], currentSha256=current, changes=changes, batchId=saved["batchId"]
    )
    if changes:
        row["differences"] = {k: {"imported": before.get(k), "incoming": after.get(k)} for k in changes}
    state = _local_state(saved, current)
    if state == "missing" or not changes:
        return state
    return "both_changed" if state == "local_modified" else "incoming_changed"


def _result(rows):
    counts = Counter(r["state"] for r in rows)
    counts["derived_skipped"] = sum("template" in row for row in rows)
    return {"items": rows, "summary": dict(counts)}


def check_roots(root, source):
    if root.is_relative_to(source) or (
        source.is_relative_to(root)
        and source.relative_to(root).parts[0].casefold()
        in {".mcstudio", "scenes", "entitystudio", "vfxstudio", "propstudio"}
    ):
        raise Problem("overlapping_roots", "Keep the source separate from import destinations and history")


def preflight(root, source, catalog_path=None):
    raw, items = atlas.read_delivery(source)
    history = store.history(root)
    catalog = native.validate(source, items, root, catalog_path)
    atlas.collisions(items, lambda item: item.facts.get("blockIds", []), "duplicate_block_id")
    formats = {i.identity[0] for i in items if not i.issues}
    occupants = native.occupants(root, formats)
    rows, additions = [], []
    for item in items:
        row = item.report()
        try:
            state = _classify(row, item, root, history, occupants)
        except (OSError, ValueError) as exc:
            item.issues.append(issue(exc, "target_read"))
            state = "conflict"
        if state == "new":
            additions.append(item)
        elif state in ("local_modified", "missing", "incoming_changed", "both_changed"):
            item.issues.append(
                {"code": state, "message": "Import only adds files. The recorded copy is preserved."}
            )
        row["state"] = state
        rows.append(row)
    ready = all(row["state"] in READY for row in rows)
    plan_id = revision(
        {
            "format": "mcstudio.import-plan/1",
            "root": str(root),
            "source": str(source),
            "manifest": sha(raw),
            "catalog": catalog,
            "history": history.fingerprints,
            "items": rows,
        }
    )
    return Plan(
        {"ok": ready, "canApply": ready, "planId": plan_id, "applied": False, **_result(rows)}, raw, additions
    )


def status(root):
    rows = []
    history = store.history(root)
    for saved in sorted(history.by_id.values(), key=lambda r: r["path"]):
        entry = saved["entry"]
        row = {
            **atlas.component(entry),
            "batchId": saved["batchId"],
            "status": saved["status"],
            "nativeId": saved["nativeId"],
            **({"blockIds": saved["blockIds"]} if "blockIds" in saved else {}),
            "format": saved["format"],
            "issues": [],
        }
        try:
            current = _digest(root, saved["path"])
            row.update(currentSha256=current, state=_local_state(saved, current))
        except (ValueError, OSError) as exc:
            row.update(state="invalid", issues=[issue(exc, "target_read")])
        rows.append(row)
    return {"ok": all(row["state"] != "invalid" for row in rows), **_result(rows)}
