"""Verify the three owned, portable handoffs. Only --write refreshes their indexes."""

from __future__ import annotations

import argparse
import json
import re
import sys
from hashlib import sha256
from html.parser import HTMLParser
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import unquote, urlsplit

OWNERS = ("GameBridge", "EntityStudio", "BattleStudio")
LOCAL = re.compile(rb"(?i)(?:[a-z]:(?:[\\/]+)(?:users|code)[\\/]+|file:///[a-z]:)")
LINK = re.compile(r"!?\[[^\]]*]\(([^)\s]+)\)")


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []

    def handle_starttag(self, tag, attrs):
        self.links.extend(
            value for key, value in attrs if key in ("src", "href", "poster") and value
        )


def references(path):
    text = path.read_text("utf-8-sig")
    if path.suffix == ".md":
        return LINK.findall(text)
    parser = Links()
    parser.feed(text)
    parser.close()
    return parser.links


def indexed(folder):
    files = {}
    problems = []
    checked = 0
    for p in sorted(folder.rglob("*")):
        if p.is_symlink() or not p.resolve().is_relative_to(folder):
            problems.append(
                f"{p}: detached file or link. Copy the real file inside the handoff."
            )
            continue
        if not p.is_file() or p == folder / "index.json":
            continue
        name = p.relative_to(folder).as_posix()
        blob = p.read_bytes()
        digest = sha256(blob).hexdigest()
        files[name] = {
            "id": f"{folder.name.lower()}:file/{digest[:20]}",
            "revision": digest,
            "path": name,
            "sha256": digest,
            "bytes": len(blob),
        }
        if p.suffix.lower() in {".html", ".md", ".json", ".jsonl"} and LOCAL.search(
            blob
        ):
            problems.append(f"{p}: local machine path. Replace with a portable path.")
    for name in files:
        p = folder / name
        if p.suffix != ".json":
            continue
        obj = json.loads(p.read_bytes())
        refs = obj.get("dependencies") if isinstance(obj, dict) else None
        if not isinstance(refs, list):
            continue
        for n, dep in enumerate(refs):
            prefix = f"{p} dependencies[{n}]"
            if not isinstance(dep, dict) or any(
                not isinstance(dep.get(k), str) or not dep[k]
                for k in ("path", "id", "revision", "sha256")
            ):
                problems.append(
                    f"{prefix}: expected id, revision, path and sha256. Regenerate the source."
                )
                continue
            rel = dep["path"]
            target = (p.parent / rel).resolve()
            if Path(rel).anchor or "\\" in rel or not target.is_relative_to(folder):
                problems.append(
                    f"{prefix}.path: expected a local relative path, got {rel!r}."
                )
                continue
            found = files.get(target.relative_to(folder).as_posix(), {}).get("sha256")
            if dep["sha256"] != found:
                problems.append(
                    f"{prefix}.sha256 ({rel}): expected {dep['sha256']}, got {found}. Restore the pinned resource."
                )
            checked += 1
    doc = {
        "format": "studio-handoff/1",
        "id": f"{folder.name.lower()}:handoff",
        "dependencies": list(files.values()),
    }
    doc["revision"] = sha256(
        json.dumps(doc, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    return doc, checked, problems


def compare(path, expected):
    if not path.is_file():
        return [
            f"{path}: missing index. Review all sources before generating an index with --write."
        ]
    current = json.loads(path.read_bytes())
    if current == expected:
        return []
    problems = []
    before = {entry["path"]: entry for entry in current["dependencies"]}
    after = {entry["path"]: entry for entry in expected["dependencies"]}
    for name in sorted(before.keys() | after.keys()):
        if before.get(name) != after.get(name):
            want = before.get(name, {}).get("sha256")
            got = after.get(name, {}).get("sha256")
            problems.append(
                f"{path.parent / name}: expected {want}, got {got}. Check the original file."
            )
    return problems or [
        f"{path}: index metadata, order or revision changed. Restore the matching index."
    ]


def verify(base, write=False):
    problems, indexes, results = [], {}, {}
    links = 0
    docs = []
    for owner in OWNERS:
        folder = base / owner
        if (
            not folder.is_dir()
            or folder.is_symlink()
            or folder.resolve().parent != base
        ):
            raise ValueError(f"{folder}: missing or detached delivery root")
        doc, count, errors = indexed(folder)
        problems.extend(errors)
        path = folder / "index.json"
        indexes[path] = doc
        if not write:
            problems.extend(compare(path, doc))
        files = doc["dependencies"]
        results[owner] = {
            "files": len(files),
            "bytes": sum(e["bytes"] for e in files),
            "references": count,
            "revision": doc["revision"],
        }
        docs.extend(
            folder / e["path"]
            for e in files
            if Path(e["path"]).suffix in {".md", ".html"}
        )
        guide = base.parent / owner / "README.md"
        if guide.is_file():
            docs.append(guide)
        if not (folder / "README.md").is_file():
            problems.append(f"{folder}: missing README.md. Restore the delivery.")
    for path in docs:
        for link in references(path):
            ref = urlsplit(link)
            if not ref.path or ref.scheme in {"https", "http", "mailto", "data"}:
                continue
            links += 1
            rel = unquote(ref.path)
            target = (path.parent / rel).resolve()
            if (
                ref.scheme
                or ref.netloc
                or Path(rel).anchor
                or not target.is_relative_to(base.parent)
                or not (target.exists() or (write and target in indexes))
            ):
                problems.append(
                    f"{path}: broken local link {link!r}. Restore the target or fix the link."
                )
    if not problems and write:
        for path, doc in indexes.items():
            payload = (json.dumps(doc, ensure_ascii=False, indent=2) + "\n").encode()
            if path.exists() and path.read_bytes() == payload:
                continue
            with NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
                tmp.write(payload)
            stage = Path(tmp.name)
            try:
                stage.replace(path)
            finally:
                stage.unlink(missing_ok=True)
    return {
        "ok": not problems,
        "owners": results,
        "localLinks": links,
        "errors": problems,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--write",
        action="store_true",
        help="rebuild three delivery indexes after reviewing changes",
    )
    parser.add_argument(
        "--folder",
        type=Path,
        required=True,
        help="Directory containing the three handoff folders",
    )
    args = parser.parse_args()
    try:
        result = verify(args.folder.resolve(), args.write)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        result = {"ok": False, "errors": [str(exc)]}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    sys.exit(0 if result["ok"] else 1)
