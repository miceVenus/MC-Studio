"""Read selected local model assets. A JAR is a data container, never added to any classpath."""

from __future__ import annotations

import re
import stat
import zipfile
from contextlib import AbstractContextManager
from pathlib import Path, PurePosixPath

from .schema import require

LIMIT = 16 * 1024 * 1024


def safe(name):
    if not isinstance(name, str) or not name or len(name) > 512 or name.startswith("/") or "\\" in name:
        return False
    for part in name.split("/"):
        if part in ("", ".", "..") or part.endswith((" ", ".")) or any(c in part for c in '<>:"|?*'):
            return False
        if any(ord(c) < 32 for c in part):
            return False
        if re.fullmatch(r"(?i)(?:con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\..*)?", part):
            return False
    return True


def kind(name):
    p = name.lower()
    if p.endswith(".geo.json") or ("/geo/" in "/" + p and p.endswith(".json")):
        return "geckolib"
    if p.endswith((".animation.json", ".animations.json")) or (
        "/animations/" in "/" + p and p.endswith(".json")
    ):
        return "animation"
    if p.startswith("entitystudio/catalog/") and p.endswith(".json"):
        return "entitystudio"
    if p.endswith(".png"):
        return "png"
    if p.endswith(".java"):
        return "java"
    if p.endswith(".class"):
        return "class"
    return None


def stem(name):
    key = PurePosixPath(name).name.split(".")[0].lower()
    return re.sub(r"[^a-z0-9]", "", re.sub(r"(?i)(^model|model$)", "", key))


def slug(label, used):
    value = re.sub(r"[^a-z0-9_]+", "_", label.lower()).strip("_") or "part"
    if not value[0].isalpha():
        value = "part_" + value
    base = value[:48]
    key = base
    count = 2
    while key in used:
        suffix = "_" + str(count)
        key = base[: 48 - len(suffix)] + suffix
        count += 1
    return key


class Assets(AbstractContextManager):
    def __init__(self, path):
        self.input = Path(path).resolve(strict=True)
        self.files = {}
        self.skipped = []
        self.jar = None
        self.direct = None
        self.bytes = 0

    def __enter__(self):
        try:
            root = self.input
            if root.is_file() and root.suffix.lower() in (".jar", ".zip"):
                self.jar = zipfile.ZipFile(root)
                require(len(self.jar.infolist()) <= 100_000, "Archive file count exceeds 100000")
                for row in self.jar.infolist():
                    if row.is_dir():
                        continue
                    name = row.filename
                    if (
                        row.flag_bits & 1
                        or stat.S_ISLNK(row.external_attr >> 16)
                        or row.file_size > LIMIT
                        or row.file_size > max(1048576, 1000 * row.compress_size)
                        or not safe(name)
                    ):
                        self.skipped.append(name)
                        continue
                    if not kind(name):
                        continue
                    require(name not in self.files, "Duplicate archive entry " + name)
                    self.files[name] = row
            else:
                if root.is_file():
                    self.direct = root.name
                    root = root.parent
                    paths = root.iterdir()
                else:
                    paths = root.rglob("*")
                for i, path in enumerate(paths):
                    require(i < 100000, "Limit the scan to a smaller resource folder")
                    name = path.relative_to(root).as_posix()
                    if not kind(name) or not path.is_file():
                        continue
                    if (
                        not safe(name)
                        or path.is_symlink()
                        or not path.resolve().is_relative_to(root)
                        or path.stat().st_size > LIMIT
                    ):
                        self.skipped.append(name)
                        continue
                    self.files[name] = path
            return self
        except Exception:
            self.__exit__(None, None, None)
            raise

    def __exit__(self, *args):
        if self.jar:
            self.jar.close()

    def read(self, name):
        require(name in self.files, "Asset not found or unsafe " + str(name))
        item = self.files[name]
        with self.jar.open(item) if self.jar else item.open("rb") as f:
            value = f.read(LIMIT + 1)
        self.bytes += len(value)
        require(len(value) <= LIMIT and self.bytes <= 32 * 1024 * 1024, "Resource read budget exceeded")
        return value

    def candidates(self, *kinds):
        return sorted(k for k in self.files if kind(k) in kinds)

    def models(self):
        named = self.candidates("geckolib", "entitystudio")
        java = [
            v
            for v in self.candidates("java", "class")
            if v == self.direct
            or (
                "model" in v.lower()
                and "$" not in v
                and not v.lower().endswith(("package-info.java", "module-info.class"))
            )
        ]
        return [*named, *java]

    def resolve(self, model, ref, asset, *, required=False):
        ext = "png" if asset == "glow" else asset
        if ref is not None:
            require(
                ref in self.files and kind(ref) == ext, f"Expected {asset} path in the selected resource set"
            )
            return ref
        choices = self.candidates(ext)
        base = stem(model)
        matches = (
            [base] if asset != "glow" else [base + "glow", base + "glowmask", base + "e", base + "emissive"]
        )
        exact = [k for k in choices if stem(k) in matches]
        if len(exact) > 1:
            prefix = "/".join(model.split("/")[:2]) + "/"
            scoped = [n for n in exact if n.startswith(prefix)]
            if len(scoped) == 1:
                exact = scoped
        if len(exact) == 1:
            return exact[0]
        if required and not exact and len(choices) == 1:
            return choices[0]
        if required or exact:
            raise ValueError(
                f"Select --{'texture' if asset == 'png' else asset} explicitly from {str(exact or choices)[:450]}"
            )
        return None

    def model(self, ref):
        if ref is None:
            ref = self.direct
        if ref is None:
            choices = self.candidates("geckolib", "entitystudio") or self.models()
            require(len(choices) == 1, "Select --model explicitly using scan")
            ref = choices[0]
        require(
            ref in self.files and kind(ref) in ("java", "class", "geckolib", "entitystudio"),
            "Unknown model. Use the exact archive-relative path from scan",
        )
        return ref


def scan(path):
    with Assets(path) as assets:
        models = []
        for name in assets.models():
            row = {"model": name, "kind": kind(name)}
            for k, t in (("texture", "png"), ("glow", "glow"), ("animation", "animation")):
                try:
                    row[k] = assets.resolve(name, None, t)
                except ValueError:
                    row[k] = None
            models.append(row)
        return {
            "models": models,
            "animations": assets.candidates("animation"),
            "textures": assets.candidates("png"),
            "skipped": assets.skipped,
            "counts": {"models": len(models), "files": len(assets.files)},
        }
