"""Read-only structure discovery and version-aware conversion of local JARs and NBT."""

from __future__ import annotations

import fnmatch
import hashlib
import re
import zipfile
from collections import Counter
from pathlib import Path

from . import nbt
from .common import StudioError, require, resource, save
from .compiler import compile_scene
from .templates import export_template, import_template

ENTRY = re.compile(r"data/([a-z0-9_.-]+)/structures?/(.+)\.nbt$")


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def _read(jar, info):
    require(info.file_size <= nbt.MAX_BYTES, f"Entry too large: {info.filename}", "limit")
    return jar.read(info)


def read_template(path):
    """A relative JAR entry may be addressed directly as 'file.jar!data/ns/structure/name.nbt'."""
    filename, bang, key = str(path).partition("!")
    if bang:
        with zipfile.ZipFile(filename) as jar:
            entry = key.lstrip("/")
            require(
                entry.endswith(".nbt") and entry in jar.namelist(),
                "Template not found",
                "missing_entry",
                path=str(path),
            )
            return _read(jar, jar.getinfo(entry))
    p = Path(filename)
    require(p.suffix.lower() == ".nbt", "Import expects .nbt or archive.jar!entry.nbt")
    return p.read_bytes()


def entries(paths, match="*"):
    for i, filename in enumerate(paths):
        path = Path(filename)
        if path.suffix.lower() in (".jar", ".zip") and "!" not in str(path):
            with zipfile.ZipFile(path) as jar:
                seen = set()
                for info in sorted(jar.infolist(), key=lambda f: f.filename):
                    result = ENTRY.fullmatch(info.filename)
                    if not result:
                        continue
                    rid = resource(":".join(result.groups()))
                    if not (fnmatch.fnmatchcase(rid, match) or fnmatch.fnmatchcase(info.filename, match)):
                        continue
                    require(info.filename not in seen, f"Duplicate archive entry {info.filename}", "overlap")
                    seen.add(info.filename)
                    yield i, path.name, info.filename, rid, _read(jar, info)
        elif path.is_dir():
            for file in sorted(path.rglob("*.nbt")):
                label = file.relative_to(path).as_posix()
                require(file.resolve().is_relative_to(path.resolve()), "File escapes library", "invalid_id")
                result = ENTRY.fullmatch(label)
                rid = resource(":".join(result.groups()) if result else "imported:" + label[:-4].lower())
                if fnmatch.fnmatchcase(rid, match) or fnmatch.fnmatchcase(label, match):
                    yield i, path.name, label, rid, file.read_bytes()
        else:
            _, _, label = str(path).partition("!")
            result = ENTRY.fullmatch(label.lstrip("/"))
            rid = resource(
                ":".join(result.groups())
                if result
                else "imported:" + re.sub("[^a-z0-9_-]", "_", path.stem.lower())
            )
            if fnmatch.fnmatchcase(rid, match) or fnmatch.fnmatchcase(path.name, match):
                yield i, path.name, label or path.name, rid, read_template(path)


def _convert(blob, rid, split, *, catalog, strict, palette_index, assume_version):
    options = dict(palette_index=palette_index, assume_version=assume_version)
    baseline = compile_scene(import_template(blob, rid, **options))
    scene = import_template(blob, rid, split=split, **options)
    compiled = compile_scene(scene, catalog=catalog, strict=strict)
    normalized = export_template(compiled)
    again = compile_scene(import_template(normalized, rid))
    require(
        export_template(baseline) == normalized == export_template(again),
        "Structure changed in import / export / reimport",
        "roundtrip",
        id=rid,
    )
    stats = compiled.summary()
    return (
        scene,
        normalized,
        {
            **{k: stats[k] for k in ("blocks", "air", "untouched", "groups", "entities", "block_entities")},
            "roundtrip": True,
            "verified_states": not compiled.unverified,
            "normalized_sha256": _digest(normalized),
        },
    )


def library(
    paths,
    *,
    match="*",
    output=None,
    split="component",
    upgrade=False,
    catalog=None,
    strict=False,
    palette_index=None,
    assume_version=None,
    runtime=None,
    limit=50,
    offset=0,
):
    """List an archive without unpacking it, or disassemble selected templates into distinct scenes."""
    records, blobs = [], []
    total = 0
    for number, source, label, rid, blob in entries(paths, match):
        doc = nbt.decode(blob)
        entry = {
            "source": source,
            "entry": label,
            "id": rid,
            "index": number,
            "size": doc.get("size"),
            "data_version": doc.get("DataVersion"),
            "sha256": _digest(blob),
            "palettes": len(doc["palettes"]) if "palettes" in doc else 1,
        }
        records.append(entry)
        if output:
            total += len(blob)
            require(total <= 512 << 20, "Selected templates exceed 512 MiB, narrow --match", "limit")
            blobs.append(blob)
    versions = Counter(str(r["data_version"]) for r in records)
    summary = {
        "total": len(records),
        "unique_ids": len({r["id"] for r in records}),
        "versions": dict(versions),
        "distinct_inputs": len({r["sha256"] for r in records}),
    }
    if output:
        require(records, "No templates matched", "missing_entry", match=match)
        dest = Path(output)
        require(
            not dest.exists() or (dest.is_dir() and not any(dest.iterdir())),
            "Select an empty output directory",
            "output_conflict",
            path=str(dest),
        )
        if upgrade:
            from .runtime import migrate

            fixed = migrate(blobs, assume_version=assume_version, **(runtime or {}))
        results = {}
        for i, (record, blob) in enumerate(zip(records, blobs)):
            rid = record["id"]
            options = dict(
                catalog=catalog, strict=strict, palette_index=palette_index, assume_version=assume_version
            )
            try:
                if upgrade:
                    *_, record["original"] = _convert(
                        blob, rid, split, **{**options, "catalog": None, "strict": False}
                    )
                    blob = fixed[i]
                src, data, info = _convert(blob, rid, split, **options)
            except StudioError as exc:
                exc.details.update(entry=record["entry"], source=record["source"])
                raise
            stem = f"{record['index']:02d}/" + rid.replace(":", "/")
            require(
                stem + ".json" not in results, "Duplicate template ID in a single archive", "overlap", id=rid
            )
            record.update(info, scene=stem + ".json", nbt=stem + ".nbt", output_version=src["data_version"])
            results[stem + ".json"] = src
            results[stem + ".nbt"] = data
        summary.update(
            split=split,
            upgraded=upgrade,
            roundtrips=sum(r["roundtrip"] for r in records),
            distinct_structures=len({r["normalized_sha256"] for r in records}),
            verified_states=sum(r["verified_states"] for r in records),
            total_groups=sum(r["groups"] for r in records),
        )
        for name, content in results.items():
            save(dest / name, content)
        save(dest / "index.json", {"format": "blockstudio.library/1", **summary, "templates": records})
        summary["index"] = str(dest / "index.json")
    return {**summary, "templates": records[offset : offset + limit]}
