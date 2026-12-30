"""Authoring API. Project JSON is data and never imports or evaluates Python."""

from __future__ import annotations

import os
import tempfile
from copy import deepcopy
from pathlib import Path

from studio_common.atomic import publish_atomic
from studio_common.project import replace_versioned, revision

from .validation import FORMAT, MAX_SOURCE, PropError, dump, identifier, namespace, read_json, require


def save_bytes(path, data, *, expected=None):
    """Create an output atomically, or use MC Studio's shared edit lock and source history."""
    path = Path(path).absolute()
    if expected is not None:
        require(path.is_file() and not path.is_symlink(), f"Revision conflict: reload {path} before saving")
        previous = read_json(path)
        require(
            isinstance(previous, dict)
            and previous.get("format") == FORMAT
            and revision(previous) == expected,
            f"Revision conflict: reload {path} before saving",
        )
        from .validation import decode

        latest = decode(data)
        if revision(latest) != expected:
            replace_versioned(path, previous, latest)
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    lock = path.with_name("." + path.name + ".prop-lock")
    try:
        guard = lock.open("xb")
    except FileExistsError as exc:
        raise PropError(f"Another writer holds {lock}") from exc
    try:
        with guard, tempfile.TemporaryDirectory(dir=path.parent) as scratch:
            staged = Path(scratch) / "new"
            staged.write_bytes(data)
            if os.path.lexists(path):
                raise FileExistsError(f"Output already exists: {path}")
            publish_atomic(staged, path, replace=False)
    finally:
        lock.unlink(missing_ok=True)
    return path


class MaterialFamily:
    """Reusable source recipe. The ID may be local or qualified with a mod namespace."""

    def __init__(self, id: str, texture, **properties):
        self.id = id
        self.definition = {"texture": texture, **properties, "forms": {}}

    def generate(self, *forms: str):
        from .templates import FAMILY, FORMS

        for form in forms or FAMILY:
            require(form in FORMS, f"Unsupported family template {form!r}")
            self.definition["forms"].setdefault(form, {})
        return self

    def override(self, form: str, **values):
        require(form in self.definition["forms"], f"Generate {form} before overriding it")
        self.definition["forms"][form].update(deepcopy(values))
        return self

    def derive(self, id: str, **changes):
        family = deepcopy(self)
        family.id = id
        family.definition.update(deepcopy(changes))
        return family

    def as_dict(self):
        return deepcopy(self.definition)


class Project:
    def __init__(self, namespace: str, *, base=".", **values):
        self.base = Path(base).resolve()
        self.path = None
        self.document = {"format": FORMAT, "namespace": namespace, "families": {}, "blocks": {}, **values}

    @classmethod
    def from_dict(cls, data, *, base="."):
        project = cls("", base=base)
        project.document = deepcopy(data)
        return project

    @classmethod
    def read(cls, filename):
        path = Path(filename).absolute()
        project = cls.from_dict(read_json(path), base=path.resolve().parent)
        project.path = path
        return project

    @property
    def revision(self):
        return revision(self.document)

    def _key(self, key):
        ns = namespace(self.document["namespace"])
        return identifier(key.removeprefix(ns + ":"), "id")

    def add(self, *families: MaterialFamily):
        for family in families:
            key = self._key(family.id)
            current = self.document.setdefault("families", {})
            require(key not in current, f"Duplicate family {key}")
            current[key] = family.as_dict()
        return self

    def block(self, id: str, **values):
        key = self._key(id)
        current = self.document.setdefault("blocks", {})
        require(key not in current, f"Duplicate block {key}")
        current[key] = deepcopy(values)
        return self

    def texture(self, id: str, source):
        key = self._key(id)
        current = self.document.setdefault("textures", {})
        require(key not in current, f"Duplicate texture {key}")
        current[key] = deepcopy(source)
        return self

    def compile(self, *, strict=False):
        from .compiler import compile_project

        return compile_project(self.document, self.base, strict=strict)

    def validate(self, *, strict=False):
        return self.compile(strict=strict).report()

    def save(self, path, *, expected=None):
        # Relative file references belong to the new file's directory.
        project = Project.from_dict(self.document, base=Path(path).resolve().parent)
        project.compile()
        data = dump(self.document)
        require(
            len(data) <= MAX_SOURCE, "Formatted project exceeds 16 MiB. Move embedded textures into PNG files"
        )
        return save_bytes(path, data, expected=expected)

    def patch(self, changes=None, **options):
        from .editing import patch

        return patch(self, changes, **options)

    def history(self):
        from .editing import history

        return history(self)

    def restore(self, revision, **options):
        from .editing import restore

        return restore(self, revision, **options)

    def inspect(self, block=None, **options):
        from .inspect import inspect

        return inspect(self, block, **options)

    def probe(self, block, **options):
        from .inspect import probe

        return probe(self, block, **options)

    def catalog(self):
        return self.compile().catalog()

    def extract(self, output, **options):
        from .extract import extract

        return extract(self, output, **options)

    def export(self, directory, **options):
        from .export import export

        return export(self.compile(strict=options.pop("strict", False)), directory, **options)
