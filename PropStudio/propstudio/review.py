"""Describe a proposed template upgrade without trusting the manifest to authorize writes."""

from __future__ import annotations

from difflib import unified_diff
from pathlib import Path

from studio_common.project import sha

from .project import save_bytes
from .validation import VERSION, require

TIMER_FIX = "l2-retain-deadline-on-chunk-downgrade"
# Reviewed 0.4.0 backports (handoff and host variants). Match the entire normalized source,
# including comments. Additional edits must remain unclassified until a person reviews them.
BACKPORTS = {
    "b2cb56c657f65ec113dfcd4417603c6ee4af3dca4fbbe89b069ee9d22350ffd9",
    "9a7fb9fd2e4964fdd348ad0c2018f34bd7f2d54b36d98d56330798234d6fbfdf",
}


def template_info(package, files):
    timers = "src/main/java/" + package.replace(".", "/") + "/MotionTimers.java"
    fixes = []
    if timers in files:
        fixes.append({"id": TIMER_FIX, "since": "0.4.1", "path": timers})
    return {"version": VERSION, "fixes": fixes}


def local_change(key, data, info, before):
    digest = sha(data) if data is not None else None
    target = info["files"].get(key)
    state = "edited"
    if key not in before:
        state = "unmanaged"
    elif digest is None:
        state = "missing"
    elif digest == target:
        state = "matches_generated"
    elif target is None:
        state = "retired"
    covered = []
    for fix in info["template"]["fixes"]:
        if key != fix["path"] or data is None or key not in before:
            continue
        prefix = ("package " + info["package"] + ";").encode()
        text = data.replace(b"\r\n", b"\n")
        if text.startswith(prefix):
            normalized = b"package @PACKAGE@;" + text[len(prefix) :]
            if digest == target or sha(normalized) in BACKPORTS:
                covered.append(fix["id"])
    return {
        "path": key,
        "status": state,
        "previousSha256": before.get(key),
        "localSha256": digest,
        "generatedSha256": target,
        "coveredFixes": covered,
    }


def _lines(data):
    return data.decode("utf-8").splitlines(keepends=True) if data is not None else []


def write_patch(root, files, delta, output):
    """Textual working-tree changes only. Never include untracked host files or a replacement manifest."""
    from .export import _target

    path = Path(output).absolute()
    require(
        path.suffix.lower() in (".patch", ".diff") and not path.resolve().is_relative_to(root),
        "Choose a new .patch or .diff outside the export tree",
    )
    unmanaged = {d["path"] for d in delta["local"] if d["status"] == "unmanaged"}
    skipped, changed = [], []
    result = bytearray()
    for key in sorted(set(delta["changed"] + delta["removed"] + delta["conflicts"])):
        target = _target(root, key)
        if key in unmanaged or key.endswith((".png", ".jar")) or (target.exists() and not target.is_file()):
            skipped.append(key)
            continue
        old = target.read_bytes() if target.is_file() else None
        new = files.get(key)
        if old == new:
            continue
        if any(data and (b"\0" in data or len(data) > 4 * 1024 * 1024) for data in (old, new)):
            skipped.append(key)
            continue
        try:
            src, dst = _lines(old), _lines(new)
        except UnicodeDecodeError:
            skipped.append(key)
            continue
        changed.append(key)
        for line in unified_diff(
            src,
            dst,
            "a/" + key if old is not None else "/dev/null",
            "b/" + key if new is not None else "/dev/null",
        ):
            result.extend(line.encode("utf-8"))
            if not line.endswith("\n"):
                result.extend(b"\n\\ No newline at end of file\n")
    save_bytes(path, bytes(result))
    return {
        "path": str(path),
        "direction": "disk_to_generated",
        "files": changed,
        "skipped": skipped,
        "bytes": len(result),
        "sha256": sha(result),
    }
