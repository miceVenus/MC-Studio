"""Portable record of raw outputs and semantic comparison across independent runs."""

from __future__ import annotations

import hashlib
from collections import Counter
from pathlib import Path

from . import replay, spec


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def sources(root, data):
    yield "environment.json"
    yield "results.json"
    yield "replay/manifest.json"
    for case in data["cases"]:
        name = spec.label(case["folder"])
        for f in sorted((root / name).iterdir()):
            if f.is_file() and f.suffix in (".json", ".jsonl", ".png", ".mp4", ".log"):
                spec.local(root, f.relative_to(root).as_posix())
                yield f.relative_to(root).as_posix()


def seal(root):
    root = Path(root).resolve()
    results = spec.load(root / "results.json")
    outputs = {name: digest(root / name) for name in sources(root, results)}
    doc = {
        "format": "battlestudio.evidence/1",
        "id": "battlestudio:" + results["id"].lower(),
        "run": results["run"],
        "replayRevision": results["replayRevision"],
        "files": outputs,
    }
    doc["revision"] = replay.sha(replay.canonical(doc))
    dest = root / "artifacts.json"
    with dest.open("xb") as output:
        output.write(replay.canonical(doc))
    return doc


def meaning(c, doc):
    # Exclude run/session IDs, render frame numbers and elapsed times. Keep independent observations per cast.
    result = {
        "verdict": c["verdict"],
        "assertions": [k["ok"] for k in c["checks"]],
        "hpLost": c["metrics"]["hpLost"],
        "impacts": c["metrics"]["impacts"],
        "hits": c["metrics"]["hits"],
        "ticks": c["ticks"],
    }
    if doc:
        result["active"] = doc["summary"]["active"]
        result["presentation"] = doc["summary"]["state"]
        result["casts"] = []
        for cast in doc["casts"]:
            info = {
                k: cast.get(k)
                for k in ("actor", "cast", "clip", "stage", "start", "end", "cueOrder")
            }
            if cast.get("interruption"):
                info["interruption"] = {
                    k: cast["interruption"][k] for k in ("caseTick", "tick", "reason")
                }
            info["damage"] = [
                {k: hit.get(k) for k in ("victim", "hpBefore", "hp", "lost")}
                for hit in cast["damage"]
            ]
            info["events"] = []
            for row in doc["entries"]:
                if any(row[k] != cast[k] for k in ("entityUUID", "clip", "cast")):
                    continue
                cue = {
                    k: row.get(k)
                    for k in (
                        "cueId",
                        "track",
                        "signal",
                        "caseTick",
                        "tick",
                        "sourceTick",
                        "socket",
                        "revision",
                        "volume",
                    )
                }
                if row.get("position"):
                    cue["world"] = [round(p, 5) for p in row["position"]]
                if row.get("client"):
                    cue["phases"] = {
                        k: row["client"].get(k)
                        for k in (
                            "sent",
                            "received",
                            "created",
                            "rendered",
                            "stopped",
                            "duplicates",
                            "effectRevision",
                            "culled",
                            "state",
                        )
                    }
                    cue["screenshot"] = bool(row.get("screenshot"))
                info["events"].append(cue)
            result["casts"].append(info)
        result["casts"].sort(
            key=lambda item: (item["actor"], item["cast"], item["clip"])
        )
    return result


def verify_manifest(root):
    root = Path(root).resolve()
    manifest = spec.load(root / "artifacts.json")
    spec.require(
        manifest.get("format") == "battlestudio.evidence/1", "Unknown evidence format"
    )
    revision = replay.sha(
        replay.canonical({k: v for k, v in manifest.items() if k != "revision"})
    )
    errors = []

    def problem(name, expect, got):
        if expect != got:
            errors.append({"path": name, "expected": expect, "actual": got})

    problem("artifacts.json.revision", manifest["revision"], revision)
    for name, expected in manifest["files"].items():
        f = replay.local_path(root, name)
        problem(name, expected, digest(f) if f.is_file() else None)
    proof = {
        "ok": False,
        "errors": errors,
        "files": len(manifest["files"]),
        "run": manifest["run"],
        "revision": revision,
        "replayRevision": manifest["replayRevision"],
    }
    return proof, manifest, problem


def _review(root):
    root = Path(root).resolve()
    proof, manifest, problem = verify_manifest(root)
    errors = proof["errors"]
    if errors:
        return proof, {}
    deps = replay.check(root)
    errors.extend(deps["changes"])
    problem(
        "replay/manifest.json.revision", manifest["replayRevision"], deps["revision"]
    )
    proof["dependencies"] = deps["dependencies"]
    if errors:
        return proof, {}
    data = spec.load(root / "results.json")
    problem("results.json.replayRevision", deps["revision"], data.get("replayRevision"))
    result = {}
    counters = Counter()
    for c in data["cases"]:
        name = spec.label(c["folder"])
        path = root / name
        detail = (
            spec.load(path / "evidence.json")
            if (path / "evidence.json").exists()
            else None
        )
        problem(
            name + "/result.json",
            {k: v for k, v in c.items() if k != "folder"},
            spec.load(path / "result.json"),
        )
        for f in c["frames"]:
            problem(
                name + "/" + f["file"],
                True,
                name + "/" + f["file"] in manifest["files"],
            )
        counters.update(
            {
                "assertions": len(c["checks"]),
                "frames": len(c["frames"]),
                "videos": int(bool(c.get("video"))),
            }
        )
        if detail:
            problem(
                name + "/evidence.json.summary",
                c.get("presentation"),
                detail["summary"],
            )
            counters.update(
                {
                    k: detail["summary"][k]
                    for k in (
                        "events",
                        "received",
                        "drawn",
                        "screenshots",
                        "stopped",
                        "faults",
                        "missing",
                    )
                }
            )
            for entry in detail["entries"]:
                if entry.get("screenshot"):
                    f = name + "/" + entry["screenshot"]
                    problem(f, True, f in manifest["files"])
        result[name] = meaning(c, detail)
    problem("cases", data["expected"], len(result))
    proof.update(
        ok=not errors,
        verdict=data["verdict"],
        combatPassed=data["combatPassed"],
        allVerified=data["allVerified"],
        cases=len(result),
        counts=dict(counters),
        semanticRevision=replay.sha(replay.canonical(result)),
    )
    return proof, result


def first_change(a, b, prefix):
    if type(a) is type(b):
        if isinstance(a, dict):
            for k in sorted(a.keys() | b.keys()):
                if k not in a or k not in b or a[k] != b[k]:
                    return first_change(a.get(k), b.get(k), prefix + "." + k)
        if isinstance(a, list):
            for i, (x, y) in enumerate(zip(a, b, strict=False)):
                if x != y:
                    return first_change(x, y, prefix + "." + str(i))
            if len(a) != len(b):
                return first_change(len(a), len(b), prefix + ".length")
    return {"path": prefix, "expected": a, "actual": b}


def review(root, compare=None):
    from .barrage_run import is_run, verify

    if is_run(Path(root)):
        return verify(Path(root), other=Path(compare) if compare else None)
    proof, left = _review(root)
    if compare and proof["ok"]:
        other, right = _review(compare)
        proof["comparison"] = {
            k: v
            for k, v in other.items()
            if k in ("run", "ok", "revision", "replayRevision", "semanticRevision")
        }
        if not other["ok"]:
            proof["errors"].extend(other["errors"])
        else:
            # A replay seals the expanded script as its new original. Compare actual inputs separately.
            def inputs(root):
                doc = spec.load(Path(root) / "replay/manifest.json")
                return {
                    "environment": doc["environment"],
                    "selection": doc["selection"],
                    "repeat": doc["repeat"],
                    "record": doc["record"],
                    "files": {
                        d["path"]: d["sha256"]
                        for d in doc["dependencies"]
                        if d["path"] != "original.json"
                    },
                }

            a, b = inputs(root), inputs(compare)
            if a != b:
                proof["errors"].append(first_change(a, b, "inputs"))
            for key in sorted(left.keys() | right.keys()):
                if left.get(key) != right.get(key):
                    proof["errors"].append(
                        first_change(left.get(key), right.get(key), key)
                    )
            proof["comparison"]["matchingCases"] = sum(
                left.get(k) == right.get(k) for k in left
            )
        proof["ok"] = not proof["errors"]
    return proof
