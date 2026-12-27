"""Check the Git index before committing. Only paths and line numbers are reported."""

from __future__ import annotations

import hashlib
import io
import posixpath
import re
import subprocess
import tomllib
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
BINARY = {
    "BattleStudio/scenarios/altar.nbt": "7f24cc044581f34067ead2dc2c50d46a8490afd7ae9262792828a1b07412e6d2",
    "BlockStudio/bridge/gradle/wrapper/gradle-wrapper.jar": "423cb469ccc0ecc31f0e4e1c309976198ccb734cdcbb7029d4bda0f18f57e8d9",
    "BlockStudio/bridge/src/probe/resources/data/blockstudio/structure/probe.nbt": "ee4fbf32702c68920c53de554d7dec9e232db8bbb0a7e800f2ac103ca76eab17",
    "EntityStudio/runtime/gradle/wrapper/gradle-wrapper.jar": "423cb469ccc0ecc31f0e4e1c309976198ccb734cdcbb7029d4bda0f18f57e8d9",
    "GameBridge/gradle/wrapper/gradle-wrapper.jar": "423cb469ccc0ecc31f0e4e1c309976198ccb734cdcbb7029d4bda0f18f57e8d9",
    "GameBridge/src/main/resources/assets/gamebridge/sounds/probe.ogg": "a12b16dbb54c4113470659753551f975ead4f2d498e7abdc9667208849db01a3",
}
SENSITIVE = re.compile(
    r"(?i)(?:[a-z]:[\\/]+(?:users|code|workspace)[\\/]|/(?:home|Users)/[^/\s]+/|"
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----|(?:gh[pousr]_|github_pat_|sk-)[\w-]{24,}|"
    r"https?://[^/\s:@]+:[^/\s@]+@)"
)
LINK = re.compile(r"\[[^\]\n]*\]\(([^)\s]+)\)")


def git(*args, data=None):
    return subprocess.run(["git", *args], cwd=ROOT, input=data, stdout=subprocess.PIPE, check=True).stdout


def staged_files():
    files = {}
    for record in git("ls-files", "--stage", "-z").split(b"\0"):
        if not record:
            continue
        meta, path = record.split(b"\t", 1)
        mode, oid, stage = meta.split()
        if stage != b"0" or mode not in (b"100644", b"100755"):
            raise SystemExit(f"Unmerged or non-regular file: {path!r}")
        files[path.decode()] = mode, oid
    batch = b"".join(oid + b"\n" for _, oid in files.values())
    blobs = io.BytesIO(git("cat-file", "--batch", data=batch))
    for name, (mode, oid) in files.items():
        key, kind, size = blobs.readline().split()
        if key != oid or kind != b"blob":
            raise SystemExit(f"Invalid Git object for {name}")
        yield name, mode, blobs.read(int(size))
        if blobs.read(1) != b"\n":
            raise SystemExit("Invalid Git batch output")


def check():
    errors = []
    paths, sources = set(), {}
    ignored = git("ls-files", "-ci", "-z", "--exclude-per-directory=.gitignore")
    for path in ignored.decode().split("\0"):
        if path:
            errors.append(f"{path}: tracked despite .gitignore")
    for name, mode, content in staged_files():
        paths.add(name)
        if name in BINARY:
            if hashlib.sha256(content).hexdigest() != BINARY[name]:
                errors.append(f"{name}: review changed binary and update checksum")
            continue
        if posixpath.basename(name) == "gradlew" and mode != b"100755":
            errors.append(f"{name}: missing executable bit")
        try:
            source = content.decode("utf-8-sig")
        except UnicodeError:
            source = None
        if source is None or b"\0" in content:
            errors.append(f"{name}: unreviewed binary or invalid UTF-8")
            continue
        sources[name] = source
        for match in SENSITIVE.finditer(source):
            line = source.count("\n", 0, match.start()) + 1
            errors.append(f"{name}:{line}: check local path or credential")

    required = set(BINARY)
    for prefix in ("", "BlockStudio/", "BattleStudio/", "EntityStudio/", "GameBridge/"):
        config = prefix + "pyproject.toml"
        project = tomllib.loads(sources.get(config, "")).get("project", {})
        required.update(prefix + name for name in ("LICENSE", "README.md", "pyproject.toml"))
        required.update(prefix + name for name in project.get("license-files", []))
        if project.get("license") != "MIT" or not sources.get(prefix + "LICENSE", "").startswith(
            "MIT License"
        ):
            errors.append(f"{config}: check MIT license metadata")
    for name in sorted(required - paths):
        errors.append(f"{name}: missing from Git")

    for name, content in sources.items():
        if not name.endswith(".md"):
            continue
        for match in LINK.finditer(content):
            url = urlsplit(match.group(1))
            if url.scheme or url.netloc or not url.path:
                continue
            target = posixpath.normpath(posixpath.join(posixpath.dirname(name), unquote(url.path)))
            if target not in paths and not any(p.startswith(target + "/") for p in paths):
                line = content.count("\n", 0, match.start()) + 1
                errors.append(f"{name}:{line}: missing local link target")
    if errors:
        raise SystemExit("\n".join(errors))
    print(f"Checked {len(paths)} indexed files, including {len(BINARY)} reviewed binaries.")


if __name__ == "__main__":
    check()
