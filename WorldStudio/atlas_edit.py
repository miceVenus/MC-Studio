"""Sparse world-coordinate edits. Publish new manifests last. Never mutate an existing revision."""

import math
import os
import re
import tempfile
import zlib
from itertools import product
from pathlib import Path

from studio_common.project import fresh, publish_atomic, read, save, staged_directory

from . import atlas_io as codec
from .atlas import Atlas, append_frame, seal
from .atlas_checks import box, impact, registry, sight_report
from .atlas_view import overview
from .fixed import check, xyz

MAX_CELLS = 32768
STATE = re.compile(r"[a-z0-9_.-]+:[a-z0-9_./-]+(?:\[[a-z0-9_]+=[a-z0-9_.-]+(?:,[a-z0-9_]+=[a-z0-9_.-]+)*\])?")


def points(bounds):
    return product(*(range(a, b + 1) for a, b in zip(bounds, bounds[3:])))


def add(p, delta):
    return tuple(a + b for a, b in zip(p, delta))


class Changes:
    def __init__(self, store):
        self.store = store
        self.palette = store.palette.copy()
        self.ids = {name: i for i, name in enumerate(self.palette)}
        self.initial = {}
        self.writes = {}
        self.visited = 0
        native = store.meta["native"] or {}
        self.locked = {tuple(pos) for pos, kind in native.get("overrides", [])}
        self.locked.update(tuple(row[:3]) for row in store.meta.get("author", {}).get("chests", []))

    def current(self, p):
        if p not in self.initial:
            key, i = self.store.address(list(p))
            cells, slots = self.store.page(key)
            check(i not in slots and p not in self.locked, f"Protected template or container at {p}")
            self.initial[p] = cells[i]
        return self.writes.get(p, self.initial[p])

    def state_id(self, name):
        check(
            isinstance(name, str) and 0 < len(name) <= 1024 and STATE.fullmatch(name),
            "Invalid block-state string",
        )
        if "[" in name:
            properties = [p.split("=", 1)[0] for p in name.partition("[")[2][:-1].split(",")]
            check(len(properties) == len(set(properties)), "Repeated block-state property")
        if name not in self.ids:
            check(len(self.ids) < (65535 if self.store.meta["native"] else 65536), "Palette full")
            self.ids[name] = len(self.palette)
            self.palette.append(name)
        value = self.ids[name]
        check(not self.store.meta["native"] or value != 2, "NFM reserves structure_void for template links")
        return value

    def apply(self, op):
        check(isinstance(op, dict), "Expected an edit operation")
        verb = op.get("op")
        allowed = {
            "set": {"at", "state", "before"},
            "move": {"box", "by", "replace"},
            "fill": {"box", "state", "before"},
        }
        check(
            isinstance(verb, str) and verb in allowed and not (set(op) - allowed[verb] - {"op"}),
            "Unknown edit fields",
        )
        if verb == "set":
            check(xyz(op.get("at")), "Expected world xyz at")
            bounds = op["at"] * 2
        else:
            bounds = box(op.get("box"))
        self.visited += math.prod(b - a + 1 for a, b in zip(bounds, bounds[3:]))
        check(self.visited <= MAX_CELLS, "Split edits larger than 32,768 input cells")
        if verb == "move":
            delta = op.get("by")
            check(
                xyz(delta) and any(delta) and type(op.get("replace", False)) is bool,
                "Expected nonzero XYZ translation",
            )
            # Read all source states first, including overlapping moves. Empty space is transparent.
            moved = {p: v for p in points(bounds) if (v := self.current(p)) != 0}
            check(moved, "No non-air blocks in selection")
            for p in moved:
                dest = add(p, delta)
                current = self.current(dest)
                check(dest in moved or current == 0 or op.get("replace"), f"Occupied destination {dest}")
            self.writes.update(dict.fromkeys(moved, 0))
            self.writes.update({add(p, delta): v for p, v in moved.items()})
        else:
            state = self.state_id(op.get("state"))
            for p in points(bounds):
                old = self.current(p)
                check("before" not in op or self.palette[old] == op["before"], f"Stale block state at {p}")
                self.writes[p] = state

    def delta(self):
        changes = [
            {"at": list(p), "before": self.palette[self.initial[p]], "after": self.palette[v]}
            for p, v in self.writes.items()
            if v != self.initial[p]
        ]
        check(changes, "Edit has no net effect")
        check(len(changes) <= MAX_CELLS, "Split changes larger than 32,768 cells")
        return sorted(changes, key=lambda r: r["at"])


def make_layout(folder, delta):
    """Reuse the monorepo's sparse NBT encoder and validate with the actual GameBridge client."""
    try:
        from blockstudio import Catalog
        from blockstudio.chunks import split
        from blockstudio.compiler import Cell, Compiled
        from blockstudio.state import parse
        from gamebridge.layout import read_layout
    except ImportError as error:
        raise ValueError("Install MC Studio with BlockStudio and GameBridge for --layout") from error

    axes = list(zip(*(item["at"] for item in delta)))
    size = tuple(max(v) - min(v) + 1 for v in axes)
    origin = tuple(min(v) for v in axes)
    check(max(size) <= 1024, "GameBridge layout extent exceeds 1024. Split the edit or omit --layout.")
    compiled = Compiled({"id": "worldstudio:patch", "origin": origin, "size": size}, size, Catalog.read(None))
    for item in delta:
        pos = tuple(a - b for a, b in zip(item["at"], origin))
        compiled.grid[pos] = Cell(parse(item["after"]), "patch")
    split(compiled, folder)
    plan = read_layout(folder)
    doc = plan["doc"]
    check(doc["records"] == len(delta), "Incomplete GameBridge delta")
    return {
        "format": doc["format"],
        "folder": "layout",
        "revision": plan["revision"],
        "chunks": len(doc["chunks"]),
        "records": doc["records"],
        "air": sum(p["air"] for p in doc["chunks"]),
    }


def bake(store, changes, delta, meta, pack, stream):
    grouped = {}
    for item in delta:
        key, i = store.address(item["at"])
        grouped.setdefault(key, []).append((i, changes.ids[item["after"]]))
    updated = {}
    for key in sorted(grouped):
        original, slots = store.page(key)
        cells = original[:]
        for i, value in grouped[key]:
            cells[i] = value
        surface = codec.serialized(cells)
        for i in slots:
            cells[i] = 2
        data = codec.serialized(cells)
        frame = zlib.compress(data, 4)
        check(codec.decode(frame, store.h, len(changes.palette)) == data, "Failed frame round trip")
        row = store.table[key]
        updated[key] = append_frame(stream, pack, key, frame, surface, meta, row.get("refs"), row["missing"])
    meta["tiles"] = [updated.get(key, row) for key, row in store.table.items()]


def edit(source, output, files, *, patch=None, expect=None, layout=False, trace=False):
    store = Atlas(source)
    check(("edits" in files) != (patch is not None), "Supply either --edits JSON or options.patch")
    if patch is None:
        patch = read(files["edits"])
    check(
        isinstance(patch, dict)
        and patch.get("format") == "world-edit/1"
        and not (set(patch) - {"ops", "expect", "format"}),
        "Expected world-edit/1",
    )
    ops = patch.get("ops")
    check(isinstance(ops, list) and 1 <= len(ops) <= MAX_CELLS, "Missing or excessive edit operations")
    base = store.meta["revision"]
    check(
        (expect is None or expect == base) and ("expect" not in patch or patch["expect"] == base),
        "Stale atlas revision",
    )
    if output:
        output = Path(output).absolute()
        check(
            expect == base or patch.get("expect") == base, "Saving an edit requires the exact base revision"
        )
        check(
            output.parent.resolve() == store.root and re.fullmatch(r"[A-Za-z0-9_-]{1,80}\.json", output.name),
            "Choose a sibling revision such as atlas/v2.json",
        )
        check(not os.path.lexists(output), "Revision already exists")
    checks = (
        registry(read(files["checks"]))
        if "checks" in files
        else registry({"format": "world-checks/1", "checks": store.meta["checks"]})
    )
    changes = Changes(store)
    for op in ops:
        changes.apply(op)
    delta = changes.delta()
    changed = sorted({(p["at"][0] // 16, p["at"][2] // 16) for p in delta})
    dirty = sorted(
        {(x + i, z + j) for x, z in changed for i in (-1, 0, 1) for j in (-1, 0, 1)} & store.table.keys()
    )
    selected, ranges = impact(checks, [d["at"] for d in delta])
    report = {
        "format": "world-review/1",
        "dimension": store.meta["id"],
        "base": base,
        "changed": changed,
        "dirty": dirty,
        "cells": len(delta),
        "bounds": ranges,
        "tests": [r["id"] for r in selected],
        "registered": len(checks),
        "dryRun": not output,
        "tileLoads": store.cache.loads,
        "baked": 0,
        "gameVerified": False,
    }
    if trace:
        report["sight"] = sight_report(store, selected, delta)
        report["traceLoads"] = store.cache.loads - report["tileLoads"]
    if output:
        side = output.with_suffix(".changes")
        meta = {**store.meta, "palette": changes.palette, "checks": checks, "parent": base}
        with tempfile.TemporaryDirectory(dir=store.root) as name:
            pending = Path(name) / "index.json"
            with staged_directory(side) as folder:
                with (folder / "frames.bin").open("xb") as stream:
                    bake(store, changes, delta, meta, side.name + "/frames.bin", stream)
                    report["compressedBytes"] = stream.tell()
                fresh(pending, seal(meta))
                report.update(
                    revision=meta["revision"],
                    source=meta["source"],
                    baked=len(changed),
                    tileLoads=store.cache.loads - report.get("traceLoads", 0),
                )
                if layout:
                    report["layout"] = make_layout(folder / "layout", delta)
                undo = [
                    {"op": "set", "at": record["at"], "state": record["before"], "before": record["after"]}
                    for record in delta
                ]
                save(
                    folder / "undo.json", {"format": "world-edit/1", "expect": meta["revision"], "ops": undo}
                )
                save(folder / "review.json", {**report, "changes": delta, "checks": selected})
                overview(folder, meta, output.name, changed, dirty, selected, delta)
            publish_atomic(pending, output, replace=False)
        report.update(
            index=str(output),
            review=str(side / "review.json"),
            preview=str(side / "overview.html"),
            undo=str(side / "undo.json"),
        )
    # Bound the MCP reply. Full lists and before/after states are in review.json.
    if trace:
        report["sight"] = report["sight"][:16]
    return {
        **report,
        **{k: report[k][:128] for k in ("changed", "dirty", "tests", "bounds")},
        "changedCount": len(changed),
        "dirtyCount": len(dirty),
        "testCount": len(selected),
        "examples": delta[:16],
    }
