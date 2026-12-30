"""Stage new output and guard incremental exports against overwriting edits or losing saved IDs."""

from __future__ import annotations

import os
import re
import tempfile
import zipfile
from contextlib import contextmanager
from io import BytesIO
from pathlib import Path

from studio_common.atomic import publish_atomic
from studio_common.java_names import valid_package
from studio_common.notice import license_text
from studio_common.project import sha, staged_directory

from .build import gradle, instructions
from .catalog import catalog_document
from .java import sources
from .resources import generate
from .review import local_change, template_info, write_patch
from .validation import DEVICES, VERSION, PropError, choice, dump, inside, mapping, read_json, require

MANIFEST = "propstudio-manifest.json"
FORMAT = "propstudio.export/1"


def _schema(block):
    """The parts of a fixture persisted in the save, independent of visual changes."""
    result = {}
    if "seat" in block.components:
        result["seat"] = True
    if inv := block.components.get("inventory"):
        result["inventory"] = {k: inv[k] for k in ("rows", "mode", "requires") if k in inv}
    if block.rig:
        result["parts"] = {
            key: {
                "length": block.rig["clips"][part["clip"]]["length"],
                "mode": part["mode"],
                "slot": part.get("slot"),
                **({"collision": part["collision"]} if "collision" in part else {}),
            }
            for key, part in block.rig["parts"].items()
        }
    return result


def plan(pack, *, mode="standalone", package=None, lab=False, timeline=False):
    choice(mode, "mode", ("standalone", "embedded", "resources"))
    package = package or f"dev.propstudio.mod_{pack.ns}"
    require(
        valid_package(package)
        and len(package) <= 192
        and not DEVICES.intersection(package.lower().split(".")),
        f"Invalid Java package {package}",
    )
    require(not lab or mode == "standalone", "The game lab requires standalone mode")
    require(not timeline or mode != "resources", "Timeline requires a Java export")
    files = generate(pack)
    if mode != "resources":
        files = {"src/main/resources/" + key: value for key, value in files.items()}
        files.update(sources(pack, package, mode, lab=lab, timeline=timeline))
        files["src/main/resources/META-INF/LICENSE-PropStudio.txt"] = license_text().encode()
        files["README.md"] = instructions(pack, package, mode, lab=lab)
        if timeline or lab:
            files["README.md"] += (
                b"\nDevelopment only. Includes the optional GameBridge position timeline. Do not ship this build.\n"
            )
        if mode == "standalone":
            files.update(gradle(pack, package, lab=lab))
            if timeline and not lab:
                files["build.gradle"] += b"tasks.named('jar') { archiveClassifier.set('timeline') }\n"
    files["catalog.json"] = dump(catalog_document(pack))
    files["report.json"] = dump(pack.report())
    info = {
        "format": FORMAT,
        "propstudio": VERSION,
        "template": template_info(package, files),
        "namespace": pack.ns,
        "mode": mode,
        "package": package,
        "version": pack.version,
        "lab": lab,
        "timeline": lab or timeline,
        "revision": pack.revision,
        "blocks": {b.key: {k: sorted(v) for k, v in b.domains.items()} for b in pack.blocks.values()},
        "savedData": {b.key: schema for b in pack.blocks.values() if (schema := _schema(b))},
        "files": {k: sha(data) for k, data in sorted(files.items())},
    }
    files[MANIFEST] = dump(info)
    return files, info


def _target(root, key):
    path = inside(root, key)
    require(path == root / key, f"Symlink or junction in output path {key}")
    return path


def archive(pack, *, mode="standalone", package=None):
    """Reproducible editor/CLI download. Never builds or executes any generated file."""
    files, _ = plan(pack, mode=mode, package=package)
    files["authoring/project.json"] = dump(pack.document)
    # Re-encode the already validated images. A second read could package an unrelated, changed file.
    for path, rid in pack.textures.paths.items():
        files["authoring/" + path] = pack.textures.files[rid]
    buffer = BytesIO()
    with zipfile.ZipFile(buffer, "w") as zip_file:
        for path, data in sorted(files.items()):
            member = zipfile.ZipInfo(path)
            member.create_system = 3
            member.external_attr = (0o100755 if path == "gradlew" else 0o100644) << 16
            zip_file.writestr(member, data, compress_type=zipfile.ZIP_DEFLATED, compresslevel=6)
    return buffer.getvalue()


def bundle(pack, output, **options):
    from .project import save_bytes

    require(Path(output).suffix.lower() == ".zip", "Use a .zip file path")
    data = archive(pack, **options)
    path = save_bytes(output, data)
    return {"ok": True, "path": str(path), "bytes": len(data), "sha256": sha(data), "revision": pack.revision}


def _removable(key, info, ids):
    # A manifest may only retire files in the generated layout, never unrelated host code.
    if key in ("README.md", "catalog.json", "report.json"):
        return True
    if info["mode"] != "resources":
        package = "src/main/java/" + info["package"].replace(".", "/") + "/"
        if key.startswith(package):
            name = key[len(package) :]
            if name.startswith("Custom_"):
                return name.endswith(".java") and name[7:-5] in ids
            return (
                re.fullmatch(
                    r"(?:Definitions[0-9]+|Studio(?:Seat|Plant|Block|Fixture|Mod|Props)|FixtureData|PropActions|"
                    r"SeatClient|Motion(?:Client|Pages|Ray|Click|Timers)?|Rig|LabView|PropLab|PropTimeline)\.java",
                    name,
                )
                is not None
            )
        if not key.startswith("src/main/resources/"):
            return False
        key = key[len("src/main/resources/") :]
    ns = info["namespace"]
    resource = r"[a-z0-9_./-]+"
    return any(
        re.fullmatch(pattern, key)
        for pattern in (
            rf"assets/{ns}/(?:blockstates|lang|models/block|models/item)/{resource}\.json",
            rf"assets/{ns}/textures/block/{resource}\.png",
            rf"data/{ns}/(?:loot_table/blocks|recipe)/{resource}\.json",
            rf"data/[a-z0-9_.-]+/tags/(?:block|item)/{resource}\.json",
        )
    )


def _diff(root, info):
    previous = {}
    if os.path.lexists(root):
        require(root.is_dir() and not root.is_symlink(), f"Expected an export directory: {root}")
        old = _target(root, MANIFEST)
        require(old.is_file(), f"Refusing to overwrite an unmanaged directory: {root}")
        previous = mapping(read_json(old), MANIFEST)
        require(
            previous.get("timeline", previous.get("lab", False)) == info["timeline"],
            "Cannot change timeline instrumentation in place. Choose a separate output directory",
        )
        for key in ("format", "mode", "package", "namespace", "lab"):
            require(
                previous.get(key) == info[key], f"Cannot change export {key} in place. Choose a new directory"
            )
    before = mapping(previous.get("files", {}), "existing files")
    require(MANIFEST not in before, "Invalid manifest")
    after = info["files"]
    previous_ids = mapping(previous.get("blocks", {}), "existing block IDs")
    ids = info["blocks"]
    old_schema = mapping(previous.get("savedData", {}), "existing saved data")
    changed_schema = [
        key
        for key in previous_ids.keys() & ids.keys()
        if "savedData" in previous and old_schema.get(key) != info["savedData"].get(key)
    ]
    changed = []
    conflicts = []
    local = []
    for key in sorted(set(before) | set(after)):
        path = _target(root, key)
        if key not in after:
            require(_removable(key, info, previous_ids), f"Unexpected entry in the old manifest: {key}")
        if key in before:
            data = path.read_bytes() if path.is_file() else None
            if data is None or sha(data) != before[key]:
                conflicts.append(key)
                local.append(local_change(key, data, info, before))
        elif os.path.lexists(path):
            conflicts.append(key)
            local.append(local_change(key, None, info, before))
        if key in after and before.get(key) != after[key]:
            changed.append(key)
    return {
        "addedIds": sorted(ids.keys() - previous_ids.keys()),
        "removedIds": sorted(previous_ids.keys() - ids.keys()),
        "changedProperties": sorted(k for k in previous_ids.keys() & ids.keys() if previous_ids[k] != ids[k]),
        "changedSavedData": sorted(changed_schema),
        "changed": changed,
        "removed": sorted(before.keys() - after.keys()),
        "conflicts": conflicts,
        "local": local,
        "previousTemplateVersion": previous.get("propstudio"),
        "template": info["template"],
    }


def _write(root, key, data):
    target = root / key
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    if key == "gradlew":
        target.chmod(0o755)


@contextmanager
def _guard(root):
    lock = root.parent / ("." + root.name + ".prop-export-lock")
    try:
        writer = lock.open("xb")
    except FileExistsError as exc:
        raise PropError(f"Another export holds {lock}") from exc
    try:
        with writer:
            yield
    finally:
        lock.unlink(missing_ok=True)


def _update(root, files, delta):
    # Preserve unrelated source files, Gradle caches and build outputs. Publish manifest last.
    with tempfile.TemporaryDirectory(dir=root.parent) as scratch:
        new, old = Path(scratch) / "new", Path(scratch) / "old"
        for key in [*delta["changed"], MANIFEST]:
            _write(new, key, files[key])
        moved, placed = [], []
        try:
            for key in [*delta["removed"], *delta["changed"], MANIFEST]:
                path = _target(root, key)
                if path.exists():
                    (old / key).parent.mkdir(parents=True, exist_ok=True)
                    publish_atomic(path, old / key, replace=False)
                    moved.append(key)
                if key in files:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    publish_atomic(new / key, path, replace=False)
                    placed.append(key)
        except BaseException:
            for key in reversed(placed):
                (root / key).unlink(missing_ok=True)
            for key in reversed(moved):
                publish_atomic(old / key, root / key, replace=False)
            raise


def export(
    pack,
    directory,
    *,
    mode="standalone",
    package=None,
    update=False,
    dry_run=False,
    allow_breaking=False,
    lab=False,
    timeline=False,
    patch_out=None,
):
    require(patch_out is None or update and dry_run, "Use --patch-out with --update --dry-run")
    files, info = plan(pack, mode=mode, package=package, lab=lab, timeline=timeline)
    directory = Path(directory).absolute()
    require(
        not directory.is_symlink() and not getattr(directory, "is_junction", lambda: False)(),
        "Cannot export into a symlink or junction",
    )
    root = directory.resolve()
    require(root.parent != root, "Choose a dedicated output directory")
    result = {
        "ok": True,
        "path": str(root),
        "mode": mode,
        "package": info["package"],
        "revision": pack.revision,
        "blocks": len(pack.blocks),
        "files": len(files),
        "warnings": pack.warnings,
        "lab": lab,
        "timeline": info["timeline"],
    }
    if dry_run:
        delta = _diff(root, info)
        if patch_out is not None:
            require(root.is_dir(), "Patch export requires an existing managed directory")
            result["patch"] = write_patch(root, files, delta, patch_out)
        return {**result, "ok": not delta["conflicts"], "dryRun": True, "delta": delta}
    root.parent.mkdir(parents=True, exist_ok=True)
    with _guard(root):
        if root.exists():
            require(
                update, "Export already exists. Use --dry-run before --update or choose another directory"
            )
            delta = _diff(root, info)
            require(not delta["conflicts"], f"Local edits or missing files: {delta['conflicts'][:8]}")
            breaking = sorted(
                set(delta["removedIds"] + delta["changedProperties"] + delta["changedSavedData"])
            )
            require(
                allow_breaking or not breaking,
                f"Saved block IDs, states or fixture data would change: {breaking}. Review migration before --allow-breaking",
            )
            if delta["changed"] or delta["removed"] or (root / MANIFEST).read_bytes() != files[MANIFEST]:
                _update(root, files, delta)
            result["delta"] = {**delta, "changed": len(delta["changed"]), "removed": len(delta["removed"])}
        else:
            with staged_directory(root) as stage:
                for key, data in files.items():
                    _write(stage, key, data)
    return result
