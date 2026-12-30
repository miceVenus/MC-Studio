"""Native document identity, validation and workspace occupancy."""

import copy
import stat
import subprocess
from pathlib import Path

from studio_common.project import MB, sha

from .paths import Problem, document, issue, linked, local, read_bytes, relative

SCENE = "blockstudio.scene/1"
ENTITY = "entitystudio/1"
VFX = "vfx/1"
PROP = "propstudio/1"
FOLDERS = {SCENE: "scenes", ENTITY: "EntityStudio/entities", VFX: "VFXStudio", PROP: "PropStudio"}


def identity(doc, path):
    fmt = doc.get("format")
    if fmt == PROP:
        namespace = doc.get("namespace")
        if not isinstance(namespace, str) or not namespace:
            raise Problem("invalid_document", "Expected a Prop namespace")
        # One work file can own a whole family. Its filename is the Atlas document key.
        return fmt, f"{namespace}:{Path(relative(path)).stem}"
    if not all(isinstance(doc.get(k), str) and doc[k] for k in ("id", "format")):
        raise Problem("invalid_document", "Expected native format and id")
    return fmt, doc["id"]


def keys(row):
    yield row["format"], row["nativeId"].casefold()
    if row["format"] == PROP:
        for block in row.get("blockIds", []):
            yield "prop:block", block.casefold()


def _prop(doc):
    from propstudio.compiler import compile_project

    # The receipt only covers declared bytes, never an unlisted adjacent PNG.
    pack = compile_project(doc, base=None, strict=True)
    return dict(
        blockIds=sorted(b.id for b in pack.blocks.values()),
        blocks=len(pack.blocks),
        states=sum(b.states for b in pack.blocks.values()),
        externalTextures=sorted(pack.textures.external),
    )


def target(fmt, native_id):
    if fmt not in FOLDERS:
        raise Problem("unsupported_format", "Expected an editable scene, entity, Prop or VFX document")
    namespace, sep, key = native_id.partition(":")
    if not namespace or not sep or not key:
        raise Problem("invalid_id", "Expected a namespaced native id")
    if fmt == ENTITY:
        if namespace != "entitystudio" or "/" in key:
            raise Problem("invalid_id", "Expected entitystudio:<name>")
        return relative(f"{FOLDERS[fmt]}/{key}.json")
    return relative(f"{FOLDERS[fmt]}/{namespace}/{key}.json")


def catalog_snapshot(root, filename):
    from blockstudio.catalog import Catalog
    from blockstudio.common import StudioError

    class Registry(Catalog):
        diagnostics = None

        def check(self, state):
            try:
                return super().check(state)
            except StudioError as exc:
                exc.details.update(block=state.id, state=str(state))
                if self.diagnostics is None:
                    raise
                self.diagnostics.setdefault(str(state), exc.as_dict())
                return True

    path = Path(filename).absolute() if filename else local(root, ".mcstudio/catalog.json")
    if not path.is_file():
        raise Problem("catalog_required", "Provide --catalog or a workspace .mcstudio/catalog.json")
    raw = read_bytes(path, 256 * MB)
    catalog = Registry(document(raw))
    if not catalog.blocks:
        raise Problem("catalog_required", "A non-empty registry is required for strict scene checks")
    return catalog, {"path": str(path), "sha256": sha(raw)}


def _scene(source, item, docs, catalog):
    from blockstudio import Document, compile_scene
    from blockstudio.common import StudioError

    class Snapshot(Document):
        def open_reference(self, filename):
            child = self.folder / relative(filename)
            key = child.relative_to(source).as_posix()
            if key not in docs:
                raise StudioError("reference", "Referenced scene is not in this delivery", file=key)
            if child in self.chain or len(self.chain) >= 24:
                raise StudioError("reference_cycle", "Cyclic or deeply nested reference", file=key)
            return Snapshot(docs[key], child.parent, root=self.root, chain=(*self.chain, child))

    path = source / item.entry["path"]
    scene = Snapshot(item.doc, path.parent, chain=(path,))
    try:
        result = compile_scene(scene, catalog=catalog, strict=True)
    except StudioError as exc:
        if "state" not in exc.details or "block" not in exc.details:
            raise
        # The strict result is final. Collect additional distinct states on a separate diagnostic pass.
        item.issues.append(exc.as_dict())
        extra = copy.copy(catalog)
        extra.diagnostics = {}
        try:
            compile_scene(scene, catalog=extra, strict=True)
        finally:
            item.issues.extend(d for key, d in extra.diagnostics.items() if key != exc.details["state"])
        return {}
    return {"blocks": result.summary()["blocks"], "markers": len(result.markers)}


def validate(source, items, root, catalog_path):
    """Use bytes already checked against the manifest. Never open arbitrary document references."""
    scenes = {i.entry["path"]: i.doc for i in items if i.doc and i.identity[0] == SCENE and not i.issues}
    catalog = fingerprint = catalog_error = None
    if scenes:
        try:
            catalog, fingerprint = catalog_snapshot(root, catalog_path)
        except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError) as exc:
            catalog_error = issue(exc, "catalog")
    for item in items:
        if not item.doc or item.issues:
            continue
        fmt, native_id = item.identity
        try:
            expected = target(fmt, native_id)
            if item.entry["path"] != expected:
                raise Problem("path_mismatch", "Native id and target path disagree", expected=expected)
            if fmt == SCENE:
                if catalog_error:
                    item.issues.append(catalog_error)
                else:
                    item.facts = _scene(source, item, scenes, catalog)
            elif fmt == PROP:
                item.facts = _prop(item.doc)
            elif fmt == ENTITY:
                from entitystudio.schema import validate as validate_entity

                if len(item.content) > 32 * MB:
                    raise Problem("size_limit", "Entity source exceeds 32 MiB")
                validate_entity(item.doc)
            else:
                from VFXStudio import Project

                Project(item.doc).validate()
        except (
            ValueError,
            OSError,
            ImportError,
            TypeError,
            LookupError,
            AttributeError,
            ArithmeticError,
            RecursionError,
            subprocess.SubprocessError,
        ) as exc:
            item.issues.append(issue(exc, "native_validation"))
    return fingerprint


def occupants(root, formats):
    """Index live native IDs, including renamed and unregistered work, without following links."""
    found = {}
    pending = []
    for fmt in sorted(formats):
        try:
            pending.append(local(root, FOLDERS[fmt]))
        except Problem:
            # Do not traverse a blocked folder. Each affected destination gets its own path error.
            continue
    while pending:
        folder = pending.pop()
        if not folder.is_dir():
            continue
        for path in sorted(folder.iterdir()):
            if path.name.startswith(".") or path.name.endswith(".history"):
                continue
            info = path.lstat()
            if linked(info):
                continue
            if stat.S_ISDIR(info.st_mode):
                pending.append(path)
            elif path.suffix.lower() == ".json" and stat.S_ISREG(info.st_mode):
                try:
                    obj = document(read_bytes(path))
                except (ValueError, RecursionError):
                    # Non-native JSON may share the folder. Direct target occupancy is checked separately.
                    continue
                location = path.relative_to(root).as_posix()
                if obj.get("format") == PROP and isinstance(obj.get("namespace"), str):
                    from propstudio.family import expand

                    try:
                        names = expand(obj, [])
                    except (ValueError, TypeError, KeyError, RecursionError):
                        # Keep explicit registrations visible even in an unfinished project.
                        names = obj.get("blocks") if isinstance(obj.get("blocks"), dict) else {}
                    for name in names:
                        block = f"{obj['namespace']}:{name}".casefold()
                        found.setdefault(("prop:block", block), []).append(location)
                elif isinstance(obj.get("id"), str) and isinstance(obj.get("format"), str):
                    key = (obj["format"], obj["id"].casefold())
                    found.setdefault(key, []).append(path.relative_to(root).as_posix())
    return found
