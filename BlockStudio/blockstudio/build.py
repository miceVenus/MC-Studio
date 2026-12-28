"""Deterministic exports. Output ownership is scoped to one scene per directory."""

from __future__ import annotations

import hashlib
import re
from collections import Counter
from pathlib import Path

from . import worldgen
from .common import GAME, VERSION, dumps, load, mapping, require, save
from .compiler import compile_scene
from .templates import export_template

MANIFEST = "blockstudio.build/1"


def _bytes(value):
    if isinstance(value, bytes):
        return value
    if not isinstance(value, str):
        value = dumps(value, pretty=True) + "\n"
    return value.encode("utf-8")


def _digest(blob):
    return hashlib.sha256(blob).hexdigest()


def _owned(base, path):
    target = base / path
    require(
        not target.is_symlink() and target.resolve().is_relative_to(base.resolve()),
        f"Refusing output outside {base}",
        "output_path",
    )
    return target


def _publish(folder: Path, files, manifest):
    """Preflight first. Remove only obsolete, unmodified outputs from our manifest."""
    report = _owned(folder, "manifest.json")
    old_files = {}
    if report.exists():
        old = mapping(load(report))
        require(
            old.get("format") == MANIFEST and old.get("id") == manifest["id"],
            "Output directory belongs to a different project",
            "output_conflict",
            path=str(folder),
        )
        old_files = mapping(old.get("files", {}))
    # Limit stale cleanup to known resource paths for this ID. Never trust filenames in an input manifest.
    namespace, key = manifest["id"].split(":")
    safe = {"preview.html", "review/index.html", f"resources/data/{namespace}/blockstudio/markers/{key}.json"}
    safe.update(k for k in old_files if re.fullmatch(r"review/[\w.\[\]-]+\.(?:png|camera\.json|bspick)", k))
    safe.update(
        f"resources/data/{namespace}/worldgen/{k}/{key}.json"
        for k in ("structure", "structure_set", "template_pool")
    )
    stale = safe.intersection(old_files) - files.keys()
    for path in sorted(files.keys() | stale):
        target = _owned(folder, path)
        if target.exists():
            require(
                target.is_file() and _digest(target.read_bytes()) == old_files.get(path),
                "Output already exists or was edited. Choose another --out directory.",
                "output_conflict",
                path=str(target),
            )
    manifest["files"] = {key: _digest(blob) for key, blob in sorted(files.items())}
    for path, blob in files.items():
        target = _owned(folder, path)
        if not target.exists() or old_files.get(path) != manifest["files"][path]:
            save(target, blob)
    for path in stale:
        _owned(folder, path).unlink(missing_ok=True)
    save(report, manifest)


def build(
    source,
    output=None,
    *,
    catalog=None,
    strict=False,
    preview=True,
    assets=(),
    review=False,
    base_dir=None,
    cache=None,
):
    scene = compile_scene(source, catalog=catalog, strict=strict, base_dir=base_dir, cache=cache)
    return _build_compiled(scene, output, preview=preview, assets=assets, review=review)


def _build_compiled(scene, output, *, preview=False, assets=(), review=False):
    """Use the same immutable compilation for the single NBT, manifest and optional exchange data."""
    source = scene.source
    namespace, key = scene.id.split(":")
    folder = Path(output) if output is not None else Path("out") / namespace / key
    nbt_path = f"resources/data/{namespace}/structure/{key}.nbt"
    files = {nbt_path: export_template(scene)}
    for path, obj in worldgen.files(scene).items():
        files["resources/" + path] = _bytes(obj)
    if scene.markers:
        path = f"resources/data/{namespace}/blockstudio/markers/{key}.json"
        from .markers import export_markers

        files[path] = _bytes(export_markers(scene))
    render_info = {}
    if preview or review:
        from .preview import html

        page = html(scene, assets=assets, report=render_info)
        if preview:
            files["preview.html"] = _bytes(page)
    shots = {}
    if review:
        from .render import STANDARD, shot_files

        views = [*STANDARD, *list(scene.source.get("cameras", {}))[:10]]
        for view, stem, artifacts in shot_files(scene, page, {"shots": ",".join(views), "w": 1280, "h": 896}):
            for suffix, blob in artifacts.items():
                files["review/" + stem + suffix] = blob
            shots[view] = str(folder / "review" / (stem + ".png"))
        from .review import gallery

        files["review/index.html"] = _bytes(gallery(scene, shots, preview))
    summary = scene.summary()
    versions = scene.catalog.meta.get("mods", {})
    manifest = {
        "format": MANIFEST,
        "game": GAME,
        "data_version": source.get("data_version", VERSION),
        **summary,
        "worldgen": "worldgen" in source,
        "project_revision": scene.project_revision,
        "versions": {ns: versions[ns] for ns in summary["namespaces"] if ns in versions},
        "verified_states": not scene.unverified,
        "unverified_ids": sorted(scene.unverified),
        "materials": dict(sorted(Counter(str(c.state) for c in scene.grid.values()).items())),
        "objects": scene.group_stats(),
        "dependencies": scene.dependencies,
        "points": scene.markers,
        "render": render_info,
    }
    _publish(folder, files, manifest)
    return {
        **summary,
        "output": str(folder),
        "template": str(folder / nbt_path),
        "manifest": str(folder / "manifest.json"),
        "sha256": manifest["files"][nbt_path],
        "worldgen": manifest["worldgen"],
        "verified_states": manifest["verified_states"],
        **({"shots": shots, "gallery": str(folder / "review/index.html")} if review else {}),
        **({"preview": str(folder / "preview.html")} if preview else {}),
        **(
            {
                "render": {k: v for k, v in render_info.items() if k != "fallback"},
                "approximate_states": render_info["approximate_states"],
            }
            if render_info
            else {}
        ),
    }
