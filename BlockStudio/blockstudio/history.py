"""Per-scene, content-addressed local history. Undo never discards a branch."""

from __future__ import annotations

import hashlib
import time
from pathlib import Path

from .common import dumps, load, mapping, require, save


class History:
    def __init__(self, scene):
        self.file = Path(scene)
        self.dir = self.file.parent / ".blockstudio" / self.file.name
        self.index = self.dir / "history.json"
        self.history = load(self.index) if self.index.exists() else {"entries": [], "cursor": -1, "trail": []}

    @staticmethod
    def digest(doc):
        return hashlib.sha256(dumps(doc).encode("utf-8")).hexdigest()

    def _path(self, rev):
        require(len(rev) == 64 and all(c in "0123456789abcdef" for c in rev), "Invalid revision", "history")
        return self.dir / (rev + ".json")

    def _record(self, doc, note):
        rev = self.digest(doc)
        h = self.history
        path = self._path(rev)
        if not path.exists():
            save(path, doc)
        if h["cursor"] >= 0 and h["trail"][h["cursor"]] == rev:
            return rev
        h["entries"].append({"rev": rev, "time": int(time.time()), "note": note})
        h["trail"] = h["trail"][: h["cursor"] + 1] + [rev]
        h["cursor"] += 1
        return rev

    def snapshot(self, note="snapshot"):
        doc = mapping(load(self.file))
        rev = self._record(doc, note)
        save(self.index, self.history)
        return {"revision": rev, "file": str(self.file)}

    def replace(self, doc, note, expected=None):
        old = mapping(load(self.file))
        if expected is not None:
            require(
                self.digest(old).startswith(expected) and len(expected) >= 8,
                "The file has changed since the last read",
                "stale_revision",
                actual=self.digest(old),
            )
        self._record(old, "before " + note)
        rev = self._record(doc, note)
        save(self.index, self.history)
        save(self.file, doc)
        return {"revision": rev, "file": str(self.file)}

    def read(self, prefix):
        matches = {e["rev"] for e in self.history["entries"] if e["rev"].startswith(prefix)}
        require(len(prefix) >= 6 and len(matches) == 1, "Unknown or ambiguous revision", "history")
        rev = next(iter(matches))
        doc = load(self._path(rev))
        require(rev == self.digest(doc), "Snapshot integrity check failed", "history")
        return doc

    def restore(self, prefix):
        return self.replace(self.read(prefix), "restored " + prefix)

    def step(self, delta):
        h = self.history
        require(h["cursor"] >= 0, "No snapshots for this scene", "history")
        current = mapping(load(self.file))
        if self.digest(current) != h["trail"][h["cursor"]]:
            require(delta < 0, "Unsaved changes, snapshot before redo", "history")
            self._record(current, "before undo")
        cursor = h["cursor"] + delta
        require(0 <= cursor < len(h["trail"]), "End of history", "history")
        rev = h["trail"][cursor]
        doc = self.read(rev)
        h["cursor"] = cursor
        save(self.index, h)
        save(self.file, doc)
        return {"revision": rev, "file": str(self.file)}

    def list(self, limit=20):
        h = self.history
        return {
            "revision": self.digest(load(self.file)),
            "total": len(h["entries"]),
            "entries": h["entries"][-limit:][::-1],
            "cursor": h["cursor"],
        }
