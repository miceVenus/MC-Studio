"""Resolve operator-configured texture packs only when an MCP preview requests a bake."""

from __future__ import annotations

import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from zipfile import BadZipFile

from .catalog import Catalog
from .common import require


@lru_cache(maxsize=2)
def _catalog(path, mtime_ns, size):
    # Share unchanged registry defaults across render batches, never with the compiler.
    return Catalog.read(path)


@dataclass(frozen=True)
class TextureBake:
    workspace: Path
    sources: list | None = None

    def _profile(self):
        configured = os.environ.get("BLOCKSTUDIO_PROFILE")
        if configured:
            return Path(configured).expanduser(), None
        checkout = Path(__file__).resolve().parents[1]
        local = Path(".local/profile.json")
        if self.workspace != checkout and (self.workspace / local).is_file():
            return self.workspace / local, self.workspace
        return checkout / local, None

    def load(self, assets):
        from .config import profile_paths

        skipped = 0
        catalog = registry = boundary = None

        def local(path):
            # An MCP workspace cannot nominate external packs. The operator can
            # do so through startup options, the environment or the installation.
            if boundary:
                require(path.resolve().is_relative_to(boundary), "Resource outside workspace")
            return path

        try:
            paths = self.sources
            if paths is None:
                profile, boundary = self._profile()
                if not profile.is_file():
                    return None, 0
                registry, paths = profile_paths(local(profile))
            for source in paths:
                try:
                    assets.add(local(source))
                except (OSError, ValueError, BadZipFile):
                    skipped += 1
            if registry and assets.layers:
                stat = local(registry).stat()
                catalog = _catalog(registry, stat.st_mtime_ns, stat.st_size)
        except (OSError, ValueError, TypeError, AttributeError, RuntimeError):
            skipped += 1
        return catalog, skipped
