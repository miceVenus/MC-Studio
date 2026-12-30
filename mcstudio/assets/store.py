"""Append-only import receipts and create-only publication into an existing workspace."""

import os
import re
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

from studio_common.project import MB, encode, revision, sha

from . import atlas, native
from .paths import Problem, document, linked, local, read_bytes

IMPORTS = ".mcstudio/imports"
LOCK = ".mcstudio/import.lock"
RECEIPT = "mcstudio.import/1"


@dataclass
class History:
    by_id: dict = field(default_factory=dict)
    by_path: dict = field(default_factory=dict)
    by_native: dict = field(default_factory=dict)
    fingerprints: dict = field(default_factory=dict)

    def register(self, saved):
        for index, key in (
            (self.by_id, saved["id"].casefold()),
            (self.by_path, saved["path"].casefold()),
            *((self.by_native, k) for k in native.keys(saved)),
        ):
            if key in index:
                raise Problem("invalid_history", "Conflicting import receipts", path=saved["path"])
            index[key] = saved


def _load_batch(root, batch, history):
    prefix = f"{IMPORTS}/{batch}"
    raw = read_bytes(local(root, f"{prefix}/receipt.json"), 16 * MB)
    receipt = document(raw)
    if receipt.get("format") != RECEIPT or revision(receipt) != batch:
        raise Problem("invalid_history", "Receipt contents do not match batch", batchId=batch)
    manifest = read_bytes(local(root, f"{prefix}/{atlas.MANIFEST}"), 8 * MB)
    if sha(manifest) != receipt["manifestSha256"]:
        raise Problem("invalid_history", "Stored manifest has changed", batchId=batch)
    lock = atlas.parse_manifest(manifest)
    entries = {e["id"]: e for e in lock["assets"]}
    if len(entries) != len(lock["assets"]) or not receipt["items"]:
        raise Problem("invalid_history", "Invalid component list", batchId=batch)
    for row in receipt["items"]:
        entry = entries[row["id"]]
        atlas.check_entry(entry)
        if row["path"] != native.target(row["format"], row["nativeId"]) or any(
            row[key] != entry[key] for key in ("path", "sha256")
        ):
            raise Problem("invalid_history", "Receipt disagrees with its manifest", batchId=batch)
        history.register({**row, "batchId": batch, "entry": entry, "status": lock.get("status")})
    history.fingerprints[batch] = sha(raw)


def history(root):
    result = History()
    folder = local(root, IMPORTS)
    if folder.exists():
        for child in sorted(folder.iterdir()):
            if not re.fullmatch("[0-9a-f]{64}", child.name):
                continue
            try:
                _load_batch(root, child.name, result)
            except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError) as exc:
                raise Problem(
                    "invalid_history", f"Cannot verify import receipt: {exc}", batchId=child.name
                ) from exc
    return result


def _mkdir(root, relative, created):
    path = local(root, relative)
    try:
        path.mkdir()
    except FileExistsError:
        if not path.is_dir() or linked(path.lstat()):
            raise Problem("occupied_path", "Expected a workspace directory", path=relative) from None
    else:
        created.append(path)


def _prune(directories):
    for path in reversed(directories):
        try:
            path.rmdir()
        except OSError:
            # Never remove another writer's contents or an existing parent.
            pass


@contextmanager
def writer(root):
    created = []
    try:
        _mkdir(root, ".mcstudio", created)
        lock = local(root, LOCK)
        try:
            lock.mkdir()
        except FileExistsError:
            raise Problem("import_busy", "Another import is active or needs recovery") from None
        try:
            yield lock
        finally:
            lock.rmdir()
    finally:
        _prune(created)


def _publish(staged, dest):
    # Windows rename never overwrites. On POSIX rename can overwrite even after an existence check.
    if os.name == "nt":
        staged.rename(dest)
    else:
        os.link(staged, dest)


def _rollback(root, published):
    preserved = []
    for name, info, digest in reversed(published):
        try:
            path = local(root, name)
            if os.path.samestat(info, path.lstat()) and sha(read_bytes(path)) == digest:
                path.unlink()
            else:
                preserved.append(name)
        except FileNotFoundError:
            pass
        except (OSError, ValueError):
            preserved.append(name)
    return preserved


def publish(root, lock, manifest, additions, plan_id):
    rows = [
        {
            "id": i.entry["id"],
            "path": i.entry["path"],
            "format": i.identity[0],
            "nativeId": i.identity[1],
            **({"blockIds": i.facts["blockIds"]} if i.identity[0] == native.PROP else {}),
            "sha256": i.entry["sha256"],
        }
        for i in additions
    ]
    receipt = {"format": RECEIPT, "manifestSha256": sha(manifest), "planId": plan_id, "items": rows}
    batch = revision(receipt)
    prefix = f"{IMPORTS}/{batch}"
    files = [(i.entry["path"], i.content) for i in additions]
    files.extend(
        [
            (f"{prefix}/{atlas.MANIFEST}", manifest),
            (f"{prefix}/receipt.json", (encode(receipt) + "\n").encode("utf-8")),
        ]
    )
    created, published = [], []
    with tempfile.TemporaryDirectory(dir=lock) as tmp:
        staged = []
        for index, (name, data) in enumerate(files):
            file = Path(tmp) / str(index)
            file.write_bytes(data)
            staged.append((name, file, file.stat(), sha(data)))
        try:
            for name, file, info, digest in staged:
                parts = name.split("/")
                for i in range(1, len(parts)):
                    _mkdir(root, "/".join(parts[:i]), created)
                dest = local(root, name)
                _publish(file, dest)
                published.append((name, info, digest))
        except BaseException as exc:
            preserved = _rollback(root, published)
            _prune(created)
            if preserved:
                raise Problem(
                    "rollback_incomplete", "Concurrent changes preserved during rollback", paths=preserved
                ) from exc
            if isinstance(exc, FileExistsError):
                raise Problem("stale_plan", "A destination was claimed during import", path=name) from exc
            if isinstance(exc, Exception):
                raise Problem("write_failed", str(exc), path=name) from exc
            raise
    return batch
