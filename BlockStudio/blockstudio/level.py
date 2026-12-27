"""Small editable layer documents over a fixed map. No expansion of untouched volume cells."""

from __future__ import annotations

import math
from collections import Counter
from copy import deepcopy
from pathlib import Path

from .catalog import Catalog
from .common import VERSION, StudioError, items, keys, mapping, require, resource, save
from .compiler import Cell, compile_scene, name
from .ground import fit_ground
from .history import History
from .markers import digest, export_markers
from .navigation import _match, rect
from .project import Document
from .scene import Scene
from .state import ZERO, add, parse, pos, scale, within
from .volume import VOLUME, PackedMap, Space

LEVEL = "blockstudio.level/1"
KINDS = ("terrain", "structure", "decoration", "mechanism")
FIELDS = "uid kind scene file at space enabled mode fit params revision"
CROP_LIMIT = 1048576


def _file(doc, path):
    require(
        isinstance(path, str) and path and not Path(path).is_absolute(),
        "Use a project-relative layer path",
        "reference",
    )
    p = (doc.folder / path).resolve()
    require(p.is_relative_to(doc.root), "Layer reference escapes the project", "reference", file=path)
    require(p.is_file(), "Layer file not found", "reference", file=path)
    return p


def _pin(record, revision):
    if "revision" in record:
        require(
            record["revision"] == revision,
            "Layer input has changed",
            "stale_revision",
            layer=record.get("uid", "base"),
            expected=record["revision"],
            actual=revision,
        )


def _marker(m, offset, uid, group, origin):
    marker = {**m, "uid": uid, "group": group, "data": deepcopy(m["data"])}
    for key, wkey in (("at", "world"), ("to", "world_to")):
        if key in m:
            marker[key] = add(m[key], offset)
            marker[wkey] = add(marker[key], origin)
    if "path" in m:
        marker["path"] = [add(q, offset) for q in m["path"]]
        marker["world_path"] = [add(q, origin) for q in marker["path"]]
    return marker


def _points(m):
    yield m["at"]
    if "to" in m:
        yield m["to"]
    yield from m.get("path", ())


def _translate_entity(entry, offset):
    return {**entry, "pos": list(add(entry["pos"], offset)), "blockPos": list(add(entry["blockPos"], offset))}


class Level:
    """Build a layered map. At is the placement of a component's local zero, in level-local coordinates by default."""

    def __init__(self, id, size=None, *, origin=None, base=None, title=None):
        self._base = None
        if isinstance(id, dict):
            self.data = deepcopy(id)
            return
        self.data = {"format": LEVEL, "id": resource(id), "layers": []}
        if title is not None:
            self.data["title"] = title
        if size is not None:
            self.data["size"] = pos(size, lo=1, hi=1024)
        if origin is not None:
            self.data["origin"] = pos(origin)
        if isinstance(base, PackedMap):
            self._base = base
        elif base is not None:
            self.data["base"] = {"file": str(base)} if isinstance(base, (str, Path)) else base

    @classmethod
    def read(cls, filename, *, root=None):
        return cls(Document.read(filename, root=root))

    def layer(self, uid, kind, scene, at=ZERO, **settings):
        require(
            all(row.get("uid") != uid for row in self.data["layers"]),
            "Duplicate layer UID",
            "duplicate_layer",
            layer=uid,
        )
        item = {"uid": name(uid), "kind": kind, "at": at, **settings}
        if isinstance(scene, (str, Path)):
            item["file"] = str(scene)
        else:
            item["scene"] = deepcopy(scene.data if isinstance(scene, Scene) else scene)
        self.data["layers"].append(item)
        return self

    def edit(self, uid, **changes):
        """Patch one layer by UID. Set fit/params/revision to None to remove that override."""
        keys(changes, "at enabled mode fit params revision space kind")
        for row in self.data["layers"]:
            if row["uid"] == uid:
                for k, v in changes.items():
                    if v is None:
                        row.pop(k, None)
                    else:
                        row[k] = deepcopy(v)
                return self
        raise StudioError("unknown_layer", "Layer not found", layer=uid)

    def order(self, uids):
        lookup = {r["uid"]: r for r in self.data["layers"]}
        require(
            len(items(uids)) == len(lookup) and {name(v) for v in uids} == lookup.keys(),
            "Specify each layer exactly once",
            "layer_order",
        )
        self.data["layers"] = [lookup[v] for v in uids]
        return self

    def route(self, id, start, goal, **options):
        self.data.setdefault("routes", {"routes": []})["routes"].append(
            {"id": id, "from": start, "to": goal, **options}
        )
        return self

    def save(self, filename):
        require(
            self._base is None,
            "Save the fixed map first and use a relative base.file before saving this level",
            "reference",
        )
        return save(filename, self.data)

    def compile(self, *, catalog=None, strict=False, base_dir=None, cache=None):
        doc = self.data
        if base_dir is not None or not isinstance(doc, Document):
            doc = Document(doc, base_dir or Path.cwd())
        return LevelView(doc.context(deepcopy(dict(doc))), self._base, catalog, strict, cache)


class _Overlay:
    def __init__(self, backing=None):
        self.backing = backing
        self.cells = {}

    def get(self, p, default=None):
        c = self.cells.get(p)
        if c is not None:
            return c
        return self.backing.get(p, default) if self.backing is not None else default


class LevelView(Space):
    """Compiled snapshot with provenance. The two sparse maps are terrain, then other layers."""

    def __init__(self, doc, base, catalog, strict, cache):
        keys(doc, "format id origin size title base layers routes", "format id layers")
        require(doc["format"] == LEVEL, "Expected " + LEVEL, "version")
        self.source = doc
        self.id = resource(doc["id"])
        self.title = doc.get("title", self.id)
        require(isinstance(self.title, str), "Expected a level title")
        self.catalog = catalog or (base and base.catalog) or Catalog()
        self.strict = strict
        require(self.catalog.version_ok(), "Catalogue is for a different game version", "version")
        require(not strict or self.catalog.blocks, "Strict verification needs --catalog", "catalog")
        if "base" in doc:
            rec = doc["base"]
            keys(rec, "file markers revision", "file")
            base = PackedMap.read(
                _file(doc, rec["file"]),
                markers=_file(doc, rec["markers"]) if "markers" in rec else None,
                catalog=self.catalog,
            )
            _pin(rec, base.project_revision)
        self.base = base
        self.size = pos(doc.get("size", base.size if base else None), lo=1, hi=1024)
        self.origin = pos(doc.get("origin", base.origin if base else ZERO))
        self.unverified = set()
        if base:
            require(
                self.size == base.size and self.origin == base.origin,
                "Base and level must share the same size and origin",
                "map_origin",
            )
            for state in base.palette:
                self.check_state(state)
        self.terrain = _Overlay(base.grid if base else None)
        self.grid = _Overlay(self.terrain)
        self.layers = []
        self._parts = []
        self.markers = deepcopy(base.markers) if base else {}
        self.entities = []
        self.appearance = {}
        self.groups = {}
        self._marker_ids = {m["uid"] for m in self.markers.values()}
        self._overlaps = Counter()
        self._examples = []
        self._pins = {}
        if base:
            self._pins["base"] = base.project_revision
        names = {"base"}
        ground = True
        require(len(items(doc["layers"])) <= 4096, "Too many layers", "limit")
        for i, row in enumerate(doc["layers"]):
            try:
                keys(row, FIELDS, "uid kind")
                uid = name(row["uid"])
                require(uid not in names, "Duplicate or reserved layer UID", "duplicate_layer", layer=uid)
                names.add(uid)
                kind = row["kind"]
                require(kind in KINDS, "Expected terrain, structure, decoration or mechanism", "layer_kind")
                require(
                    ("scene" in row) != ("file" in row), "A layer needs either scene or file", "layer_source"
                )
                require(type(row.get("enabled", True)) is bool, "enabled must be boolean")
                require(row.get("space", "local") in ("local", "world"), "Unknown layer coordinate space")
                require(
                    row.get("mode", "replace") in ("replace", "keep", "error"),
                    "Expected replace, keep or error",
                    "layer_mode",
                )
                at = pos(row.get("at", ZERO))
                if row.get("space") == "world":
                    at = self.local(at)
                if not row.get("enabled", True):
                    self.layers.append({"uid": uid, "kind": kind, "enabled": False})
                    continue
                require(
                    ground or kind != "terrain", "Enabled terrain layers must precede objects", "layer_order"
                )
                ground = kind == "terrain"
                self._compose(row, at, cache)
            except StudioError as exc:
                exc.at = f"layers[{i}]" + ("." + exc.at if exc.at else "")
                if isinstance(row, dict):
                    exc.details.setdefault("layer", row.get("uid"))
                raise
        self.project_revision = digest([doc, self._pins])
        self.revision = History.digest(doc)

    def check_state(self, state):
        if not self.catalog.blocks or not self.catalog.check(state):
            require(not self.strict, "Missing state definitions", "unverified_state", state=str(state))
            self.unverified.add(state.id)

    def _source(self, row, cache):
        doc = self.source
        if "scene" in row:
            source = doc.context(mapping(row["scene"]))
        else:
            p = _file(doc, row["file"])
            if p.suffix.lower() == ".nbt":
                from .route_cli import open_map

                require("params" not in row, "NBT layers do not have parameters", "parameter")
                scene = open_map(p, catalog=self.catalog, strict=self.strict, root=doc.root)
                require(
                    not isinstance(scene, PackedMap),
                    "Use a compact map as base instead of a layer",
                    "layer_source",
                )
                return scene
            source = Document.read(p, root=doc.root, chain=doc.chain)
        if "params" in row:
            values = mapping(row["params"])
            defaults = mapping(source.get("params", {}))
            require(
                values.keys() <= defaults.keys(),
                "Unknown layer parameters",
                "parameter",
                unknown=sorted(values.keys() - defaults.keys()),
            )
            source["params"] = {**defaults, **values}
        return compile_scene(source, catalog=self.catalog, strict=self.strict, cache=cache)

    def _compose(self, row, at, cache):
        uid, kind = row["uid"], row["kind"]
        scene = self._source(row, cache)
        require(
            scene.source.get("data_version", VERSION) == VERSION,
            "Migrate legacy layers before merging versions",
            "legacy_version",
        )
        require(
            not scene.source.get("nbt_metadata"),
            "Level composition cannot merge root NBT metadata",
            "level_metadata",
        )
        _pin(row, scene.project_revision)
        self._pins[uid] = scene.project_revision
        self.unverified.update(scene.unverified)
        for rid, spec in scene.source.get("appearance", {}).items():
            require(
                rid not in self.appearance or self.appearance[rid] == spec,
                "Conflicting block appearance",
                "level_appearance",
                state=rid,
            )
            self.appearance[rid] = spec
        if kind == "mechanism":
            require(
                not scene.grid and not scene.entities,
                "Use markers only in a mechanism layer",
                "mechanism_blocks",
            )
        info = {
            "uid": uid,
            "kind": kind,
            "enabled": True,
            "revision": scene.project_revision,
            "requested": self.world(at),
            "markers": len(scene.markers),
            "entities": len(scene.entities),
            "warnings": scene.warnings[:5],
        }
        extra = {}
        protected = []
        if "fit" in row:
            require(
                kind in ("structure", "decoration"),
                "Only structure or decoration can fit terrain",
                "fit_layer",
            )
            at, extra, info["fit"], protected = fit_ground(
                self, scene, uid, at, mapping(row["fit"]), world=row.get("space") == "world"
            )
        mode = row.get("mode", "replace")
        target = self.terrain if kind == "terrain" else self.grid
        cells = dict(extra)
        kept = 0

        def qualify(key):
            return uid + ("/" + key if key else "")

        def check(p):
            require(
                within(p, self.size),
                "Layer extends beyond level",
                "out_of_bounds",
                world=self.world(p),
                pos=p,
            )

        for p, c in scene.grid.items():
            q = add(p, at)
            check(q)
            require(
                not any(_match(q, b) for b in protected),
                "Placement touches a protected volume",
                "fit_conflict",
                world=self.world(q),
                reason="protected",
            )
            old = extra.get(q) or target.get(q)
            if old and not old.state.air:
                if mode == "keep":
                    kept += 1
                    continue
                require(
                    mode != "error",
                    "Placement overlaps a solid cell",
                    "layer_overlap",
                    world=self.world(q),
                    previous=old.group,
                    block=str(old.state),
                    replacement=str(c.state),
                )
                pair = old.group.partition("/")[0], uid
                self._overlaps[pair] += 1
                if len(self._examples) < 12:
                    self._examples.append(
                        {
                            "from": old.group,
                            "to": qualify(c.group),
                            "world": self.world(q),
                            "previous": str(old.state),
                            "replacement": str(c.state),
                        }
                    )
            cells[q] = Cell(
                c.state, qualify(c.group), c.nbt, qualify(c.node), qualify(c.generated) if c.generated else ""
            )
        child_refs = set(scene.operations) | {v["uid"] for v in scene.markers.values()}
        for path, m in scene.markers.items():
            label = qualify(path)
            key = qualify(m["uid"])
            require(
                label not in self.markers and key not in self._marker_ids,
                "Duplicate marker",
                "duplicate_marker",
                marker=label,
            )
            record = _marker(m, at, key, qualify(m["group"]), self.origin)
            for q in _points(record):
                check(q)
            for field in ("target", "pathUid"):
                ref = record["data"].get(field)
                if isinstance(ref, str) and ref in child_refs:
                    record["data"][field] = qualify(ref)
            self.markers[label] = record
            self._marker_ids.add(key)
        for entry in scene.entities:
            obj = _translate_entity(entry, at)
            check(pos(obj["blockPos"]))
            self.entities.append(obj)
        info.update(at=at, world=self.world(at), cells=len(cells), kept=kept, ground_edits=len(extra))
        self.groups[uid] = info
        self.layers.append(info)
        self._parts.append((uid, cells))
        target.cells.update(cells)

    def states(self):
        states = set(self.base.palette if self.base else ())
        states.update(c.state for part in (self.terrain, self.grid) for c in part.cells.values())
        return sorted(states, key=str)

    def summary(self):
        return {
            "id": self.id,
            "format": LEVEL,
            "title": self.title,
            "size": self.size,
            "origin": self.origin,
            "revision": self.revision,
            "project_revision": self.project_revision,
            "layers": self.layers,
            "base": self.base.summary() if self.base else None,
            "markers": len(self.markers),
            "entities": len(self.entities),
            "overwrites": sum(self._overlaps.values()),
            "overlap_examples": self._examples,
            "overlap_counts": [
                {"from": a, "to": b, "cells": n} for (a, b), n in sorted(self._overlaps.items())
            ],
            "unverified_count": len(self.unverified),
            "unverified_examples": sorted(self.unverified)[:8],
        }

    def inspect(self, p, *, world=False):
        q = self.local(pos(p)) if world else pos(p)
        require(within(q, self.size), "Inspect position outside level", "out_of_bounds", world=self.world(q))
        stack = []

        def record(uid, c):
            if c:
                stack.append(
                    {
                        "layer": uid,
                        "group": c.group,
                        "block": str(c.state),
                        "node": c.node,
                        "generated": c.generated,
                        "air": c.state.air,
                        "has_nbt": c.nbt is not None,
                    }
                )

        if self.base:
            record("base", self.base.grid.get(q))
        for uid, cells in self._parts:
            record(uid, cells.get(q))
        return {
            "local": q,
            "world": self.world(q),
            "result": stack[-1] if stack else None,
            "stack": stack,
            "markers": [k for k, m in self.markers.items() if tuple(m["at"]) == q],
        }

    def _effective(self):
        for p, c in self.terrain.cells.items():
            if p not in self.grid.cells:
                yield p, c
        yield from self.grid.cells.items()

    def _box(self, region, world):
        return rect(self, region, world) if region is not None else (ZERO, add(self.size, (-1, -1, -1)))

    def crop(self, region=None, *, world=False):
        """Flatten a bounded selection for native structure workflows. Keep air and omit distinct."""
        lo, hi = self._box(region, world)
        shift = scale(lo, -1)
        size = add(add(hi, shift), (1, 1, 1))
        scene = Scene(self.id, size, origin=self.world(lo), title=self.title)
        if self.appearance:
            scene.data["appearance"] = deepcopy(self.appearance)
        if self.base:
            require(
                math.prod(size) <= CROP_LIMIT,
                "Use --region for a dense map, or --packed for the entire level",
                "crop_limit",
                limit=CROP_LIMIT,
            )
            entries = (
                ((x, y, z), self.grid.get((x, y, z)))
                for z in range(lo[2], hi[2] + 1)
                for x in range(lo[0], hi[0] + 1)
                for y in range(lo[1], hi[1] + 1)
            )
        else:
            entries = ((p, c) for p, c in self._effective() if _match(p, (lo, hi)))
        tables = {}
        for index, (p, c) in enumerate(entries):
            require(
                index < CROP_LIMIT,
                "Too many cells in selection. Choose a smaller region.",
                "crop_limit",
                limit=CROP_LIMIT,
            )
            owner = c.group.partition("/")[0]
            palette, rows = tables.setdefault(owner, ({}, []))
            k = palette.setdefault(c.state, len(palette))
            row = [*add(p, shift), k]
            if c.nbt is not None:
                row.append(deepcopy(c.nbt))
            rows.append(row)
        for owner, (ids, rows) in sorted(tables.items()):
            scene.group(owner, uid=owner).stamp([str(s) for s in ids], rows, uid="voxels")
        records = {}
        for key, m in self.markers.items():
            if all(_match(p, (lo, hi)) for p in _points(m)):
                records[key] = _marker(m, shift, m["uid"], m["group"], self.world(lo))
        if records:
            scene.data["marker_records"] = records
        if self.entities:
            scene.data["entities"] = [
                _translate_entity(e, shift) for e in self.entities if _match(e["blockPos"], (lo, hi))
            ]
        require(
            tables or records or scene.data.get("entities"),
            "Selection has no cells, markers or entities",
            "empty_scene",
        )
        return scene

    def packed(self, *, fill_air=False, keep_format=False):
        """Bake the level to a whole-map palette. Refuse any implicit conversion of omitted cells or NBT."""
        from .nbt import MAX_BYTES

        require(
            not keep_format or self.base is not None, "Preserving format requires a packed base", "map_format"
        )
        total = math.prod(self.size)
        require(total <= MAX_BYTES - 65536, "Map exceeds compact NBT limits", "limit", cells=total)
        require(not self.entities, "Packed maps cannot store entities. Use crop().", "map_entities")
        palette = list(self.base.palette) if self.base else []
        index = {s: i for i, s in enumerate(palette)}

        def slot(s):
            if s not in index:
                require(
                    len(palette) < 256,
                    "Fixed maps support at most 256 palette entries",
                    "map_palette",
                    block=str(s),
                )
                index[s] = len(palette)
                palette.append(s)
            return index[s]

        if self.base:
            buf = bytearray(self.base.voxels)
        else:
            count = len(self.grid.cells) + sum(p not in self.grid.cells for p in self.terrain.cells)
            require(
                fill_air or count == total,
                "Explicitly opt in to filling omitted cells with air",
                "map_omits",
                omitted=total - count,
            )
            if count < total:
                slot(parse("minecraft:air"))
            buf = bytearray(total)
        sx, sy, _ = self.size
        for (x, y, z), c in self._effective():
            require(
                c.nbt is None,
                "Packed maps cannot store block NBT. Use crop().",
                "map_nbt",
                world=self.world((x, y, z)),
                node=c.node,
            )
            buf[(z * sx + x) * sy + y] = slot(c.state)
        return PackedMap(
            self.size,
            [str(s) for s in palette],
            buf,
            id=self.id,
            origin=self.origin,
            markers=export_markers(self),
            catalog=self.catalog,
            format=self.base.format if keep_format else VOLUME,
        )

    def audit(self, spec=None, **options):
        from .routes import audit_routes

        if spec is None:
            spec = self.source.get("routes")
        require(spec is not None, "Provide a route suite", "usage")
        return audit_routes(self, spec, **options)

    def build(
        self,
        output,
        *,
        region=None,
        world=False,
        packed=False,
        fill_air=False,
        keep_format=False,
        baseline=None,
        preview=False,
        assets=(),
    ):
        """Publish one complete directory, including route comparisons when configured."""
        from .route_view import page
        from .routes import route_summary
        from .web_io import publish

        require(
            not packed or region is None,
            "Use --region for a scene or --packed for a whole fixed map",
            "usage",
        )
        require(packed or not fill_air, "--fill-air requires --packed", "usage")
        require(packed or not keep_format, "--keep-format requires --packed", "usage")
        require(
            not packed or not preview, "Use a scene selection (optionally --region) for a 3D preview", "usage"
        )
        require(baseline is None or "routes" in self.source, "A baseline requires level routes", "usage")
        root = Path(output)
        result = self.summary()
        files = {"manifest": str(root / "level.json"), "markers": str(root / "markers.json")}
        with publish(root) as stage:
            export_markers(self, stage / "markers.json")
            if packed:
                volume = self.packed(fill_air=fill_air, keep_format=keep_format)
                if (
                    self.base
                    and self.base.plan is not None
                    and self.base.plan.get("format") != "blockstudio.markers/1"
                ):
                    # Preserve the generator's extra fields. Layer markers are separate.
                    save(stage / "source-plan.json", self.base.plan)
                    result["source_plan"] = {
                        "sha256": digest(self.base.plan),
                        "uninterpreted_fields": sorted(set(self.base.plan) - {"points", "chests", "format"}),
                        "merged": False,
                    }
                    files["source_plan"] = str(root / "source-plan.json")
                volume.save(stage / "map.nbt")
                check = PackedMap.read(stage / "map.nbt", markers=stage / "markers.json")
                require(
                    check.project_revision == volume.project_revision,
                    "Volume round-trip failed",
                    "map_roundtrip",
                )
                result["packed"] = volume.summary()
                files["map"] = str(root / "map.nbt")
            else:
                crop = self.crop(region, world=world)
                compiled = crop.compile(catalog=self.catalog, strict=self.strict)
                crop.save(stage / "scene.json")
                files["scene"] = str(root / "scene.json")
                if preview:
                    from .preview import html

                    result["render"] = {}
                    save(stage / "preview.html", html(compiled, assets=assets, report=result["render"]))
                    files["preview"] = str(root / "preview.html")
                result["selection"] = {
                    "size": compiled.size,
                    "origin": compiled.origin,
                    "cells": len(compiled.grid),
                    "markers": len(compiled.markers),
                    "excluded_markers": len(self.markers) - len(compiled.markers),
                }
            if "routes" in self.source:
                report = self.audit(baseline=baseline)
                save(stage / "routes.json", report)
                save(stage / "index.html", page(self, report, preview=preview))
                result["routes"] = route_summary(report)
                files.update(routes=str(root / "routes.json"), viewer=str(root / "index.html"))
            save(stage / "level.json", {**result, "files": {k: Path(v).name for k, v in files.items()}})
        return {**result, "files": files}
