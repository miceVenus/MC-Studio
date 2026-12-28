"""Read a passive WorldStudio world-review/1 with its original sparse layout."""

from __future__ import annotations

import math
import re
import tempfile
import zipfile
from contextlib import contextmanager
from pathlib import Path, PurePosixPath

from .client import read
from .layout import read_layout
from .placements import digest, point

MAX_CELLS = 2048
MAX_PARTS = 64


def require(ok, message):
    if not ok:
        raise ValueError(message)


def vector(value):
    require(
        isinstance(value, (list, tuple))
        and len(value) == 3
        and all(type(n) in (int, float) and math.isfinite(n) and abs(n) <= 30_000_000 for n in value),
        "Expected three finite world coordinates",
    )
    return list(value)


def load_zip(source, folder):
    # Only copy the review and passive layout members. Never extract an entire handoff.
    with zipfile.ZipFile(source) as archive:
        seen = set()
        remaining = 64 * 1024 * 1024
        for info in archive.infolist():
            name = info.filename
            if name not in {"review.json", "layout/layout.json"} and not (
                name.startswith("layout/") and name.endswith(".nbt")
            ):
                continue
            path = PurePosixPath(name)
            require(
                not path.is_absolute()
                and ".." not in path.parts
                and name == str(path)
                and "\\" not in name
                and ":" not in name
                and name.lower() not in seen
                and all(
                    not p.endswith((" ", "."))
                    and not re.fullmatch(r"(?i)(con|aux|nul|prn|com[0-9]|lpt[0-9])(\..*)?", p)
                    for p in path.parts
                ),
                "Invalid or duplicate review archive path",
            )
            remaining -= info.file_size
            require(
                len(seen) < MAX_PARTS + 2 and info.file_size <= 8 * 1024 * 1024 and remaining >= 0,
                "Review archive exceeds intake limits",
            )
            seen.add(name.lower())
            dest = folder.joinpath(*path.parts)
            dest.parent.mkdir(parents=True, exist_ok=True)
            with dest.open("xb") as out:
                out.write(archive.read(info))


def inspect_plan(path, checks=(), watch=()):
    require(path.resolve().parent == path.parent.resolve(), "Review file outside input folder")
    doc = read(path)
    require(
        doc["format"] == "world-review/1" and not doc.get("dryRun"), "Expected an exported world-review/1"
    )
    require(re.fullmatch("[a-z0-9_.-]+:[a-z0-9_./-]+", doc["dimension"]), "Invalid review dimension")
    layout = doc["layout"]
    require(
        layout["format"] == "blockstudio.chunks/1" and layout["folder"] == "layout",
        "Expected adjacent layout/",
    )
    for rev in (doc["base"], doc["revision"], layout["revision"]):
        require(isinstance(rev, str) and re.fullmatch("[a-f0-9]{64}", rev), "Invalid revision digest")
    folder = path.parent / "layout"
    require(
        folder.resolve().parent == path.parent.resolve()
        and (folder / "layout.json").resolve().parent == folder.resolve(),
        "Layout outside review folder",
    )
    plan = read_layout(folder, revision=layout["revision"])
    spec = plan["doc"]
    require(plan["layoutSha256"] == layout["revision"], "Review requires the original layout content hash")
    changes = doc["changes"]
    require(
        1 <= len(changes) <= MAX_CELLS
        and len(changes) == spec["records"] == layout["records"] == doc["cells"],
        "Review cell count mismatch or too many cells",
    )
    require(
        len(spec["chunks"]) == layout["chunks"] <= MAX_PARTS
        and sum(chunk.get("air", 0) for chunk in spec["chunks"]) == layout["air"],
        "Review part/air count mismatch",
    )
    require(
        not spec.get("entity_count") and not any(x.get("entities") for x in spec["chunks"]),
        "Review does not permit entity records",
    )
    seen = set()
    for row in changes:
        p = tuple(point(row["at"], "change.at"))
        require(
            p not in seen and all(a <= b < a + d for a, b, d in zip(spec["origin"], p, spec["size"])),
            f"Duplicate or out-of-bounds change {p}",
        )
        seen.add(p)
        for name in ("before", "after"):
            require(isinstance(row[name], str) and 0 < len(row[name]) <= 512, "Invalid block state")
    sentinels = []
    for item in watch:
        pos = tuple(point(item, "watch"))
        require(pos not in seen, "Watch cells must be distinct from the patch")
        seen.add(pos)
        sentinels.append({"at": list(pos)})
    require(len(seen) <= MAX_CELLS, "Too many cells including watches")
    candidates = {}
    for check in doc["checks"]:
        if check.get("kind") not in ("camera", "sight"):
            continue
        key = check["id"]
        require(isinstance(key, str) and key and key not in candidates, "Duplicate or invalid camera ID")
        candidates[key] = check
    requested = list(checks) or [i for i, c in candidates.items() if c.get("mode") == "first_person"]
    require(
        1 <= len(requested) <= 64 and len(set(requested)) == len(requested),
        "Select 1..64 distinct camera or sight IDs using --check",
    )
    selected = []
    for key in requested:
        require(key in candidates, f"Missing camera or sight check {key}")
        camera = candidates[key]
        require(camera["mode"] in ("free", "first_person"), "Unrecognized camera mode")
        require(math.dist(vector(camera["eye"]), vector(camera["target"])) > 1e-6, "Camera eye equals target")
        fov = camera.get("fov", 70)
        require(
            type(fov) in (int, float) and 30 <= fov <= 110 and int(fov) == fov,
            "FOV must be whole degrees in 30..110",
        )
        selected.append(camera)
    summary = {
        "dimension": doc["dimension"],
        "base": doc["base"],
        "revision": doc["revision"],
        "reviewSha256": digest(path.read_bytes()),
        "layoutSha256": layout["revision"],
        "origin": spec["origin"],
        "size": spec["size"],
        "cells": len(changes),
        "parts": len(spec["chunks"]),
        "checks": requested,
        "watch": sentinels,
    }
    return summary, changes, selected, folder


@contextmanager
def plan_source(source, checks=(), watch=()):
    source = Path(source).resolve()
    if source.suffix.lower() == ".zip":
        with tempfile.TemporaryDirectory(prefix="gb-review-") as tmp:
            try:
                load_zip(source, Path(tmp))
            except zipfile.BadZipFile as exc:
                raise ValueError("Invalid review ZIP") from exc
            yield inspect_plan(Path(tmp) / "review.json", checks, watch)
    else:
        yield inspect_plan(source / "review.json" if source.is_dir() else source, checks, watch)
