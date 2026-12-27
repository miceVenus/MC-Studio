"""Incremental compilation. Only pure local generators are cached. Writes always replay in source order."""

from __future__ import annotations

import hashlib
from collections import OrderedDict

from .common import dumps, integer


class CompileCache:
    """An LRU of generated voxel streams, owned by a project or an agent session."""

    def __init__(self, capacity=750_000, max_operations=16_384):
        self.capacity = integer(capacity, 1)
        self.max_operations = integer(max_operations, 1)
        self.entries = OrderedDict()
        self.count = 0
        self.reused = 0
        self.generated = 0
        self.reused_writes = 0
        self.projects = OrderedDict()
        self.project_cells = 0
        self.reused_projects = 0

    def key(self, builder, node, owner, pose):
        # Deliberately exclude unrelated scene parameters, title, groups and cameras.
        # Identity of the runtime catalogue matters for default orientation properties.
        catalog = builder.scene.catalog
        token = hashlib.sha256(dumps([node, builder.materials, builder.replacements]).encode()).digest()
        return (
            token,
            builder.current,
            owner,
            pose,
            builder.seed,
            catalog if catalog.blocks else None,
            builder.strict,
        )

    def get(self, key):
        if key not in self.entries:
            self.generated += 1
            return None
        self.entries.move_to_end(key)
        result = self.entries[key]
        self.reused += 1
        self.reused_writes += len(result[0])
        return result

    def put(self, key, stream, unverified):
        if len(stream) > self.capacity:
            return
        if key in self.entries:
            self.count -= len(self.entries.pop(key)[0])
        self.count += len(stream)
        self.entries[key] = (stream, unverified)
        while self.count > self.capacity or len(self.entries) > self.max_operations:
            self.count -= len(self.entries.popitem(last=False)[1][0])

    def project(self, key):
        from .common import load
        from .history import History

        scene = self.projects.get(key)
        if scene is not None:
            root = scene.source.root
            for relative, digest in scene.dependencies.items():
                dep = (root / relative).resolve()
                if not dep.is_relative_to(root) or not dep.is_file() or History.digest(load(dep)) != digest:
                    return None
            self.projects.move_to_end(key)
            self.reused_projects += 1
            self.reused_writes += len(scene.grid)
        return scene

    def store_project(self, key, scene):
        if len(scene.grid) > self.capacity:
            return
        if key in self.projects:
            self.project_cells -= len(self.projects.pop(key).grid)
        self.projects[key] = scene
        self.project_cells += len(scene.grid)
        while self.project_cells > self.capacity or len(self.projects) > 128:
            self.project_cells -= len(self.projects.popitem(last=False)[1].grid)

    def stats(self):
        return {
            "regenerated": self.generated,
            "reused": self.reused,
            "reused_writes": self.reused_writes,
            "reused_projects": self.reused_projects,
        }

    def delta(self, baseline):
        return {k: v - baseline.get(k, 0) for k, v in self.stats().items()}
