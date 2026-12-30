"""Small, local-only MCP stdio adapter.

The agent submits data, never Python source or shell commands. A scene ID maps to
one project-owned document. Read-only asset roots are selected by the operator.
"""

from __future__ import annotations

import base64
import sys
from pathlib import Path

from . import __version__
from .analysis import analyze
from .build import build
from .cache import CompileCache
from .checks import components
from .cli import INPUT_ERRORS, error_json
from .common import StudioError, dumps, integer, keys, loads, mapping, require, resource, save
from .compiler import compile_scene
from .config import profile
from .history import History
from .inspect import diff, inspect_scene
from .picking import PickMap
from .preview_sources import TextureBake
from .project import Document, patch_scene
from .render import render
from .state import parse
from .templates import import_template

PROTOCOLS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
STR = {"type": "string"}
BOOL = {"type": "boolean"}
INT = {"type": "integer"}
POS = {"type": "array", "items": INT, "minItems": 3, "maxItems": 3}
ID = {"id": {"type": "string", "description": "Resource ID namespace:path, e.g. web:flower"}}
STRICT = {"strict": {"type": "boolean", "description": "Require authoritative properties for all states"}}
EXPECT = {
    "expect": {
        "type": "string",
        "description": "Base revision prefix, 8+ chars. Required for replacing an existing source.",
    }
}
LIMIT = {"limit": {"type": "integer", "minimum": 1, "maximum": 128}}
BAKE = {
    "bake_textures": {
        "type": "boolean",
        "default": False,
        "description": "Check shape with flat colors first. Set true to bake local textures. Missing states keep their colors.",
    }
}


def _tool(name, description, args=None, required="", *, writes=False):
    return {
        "name": name,
        "description": description,
        "annotations": {"readOnlyHint": not writes, "destructiveHint": False, "openWorldHint": False},
        "inputSchema": {
            "type": "object",
            "properties": args or {},
            "required": required.split(),
            "additionalProperties": False,
        },
    }


BOX = {"type": "array", "items": INT, "minItems": 6, "maxItems": 6}
CLOSURES = {"type": "array", "items": BOX}
ARENA = {
    "file": STR,
    "case": {"type": "object", "description": "Inline arena case instead of file. See guide topic arena."},
}
TOOLS = [
    _tool(
        "sample_arena",
        "Predict wall intersections and player sight in world space. Supply case or file.",
        {
            **ARENA,
            "variant": {"type": "string", "enum": ["empty", "wall", "slit", "dynamic"]},
            "ticks": {"type": "array", "items": INT, "maxItems": 256},
            "placement": STR,
            "instance_id": STR,
        },
    ),
    _tool(
        "export_arena",
        "Build three local WEB fixtures and separate wall patches under out/arena/tag. Supply case or file.",
        {**ARENA, "tag": STR},
        "tag",
        writes=True,
    ),
    _tool(
        "verify_arena",
        "Verify a cover delivery, its NBT round-trip and expected obstruction.",
        {"folder": STR},
        "folder",
    ),
    _tool(
        "compare_arena",
        "Review cast-relative slot and ray observations offline. Supply case or file.",
        {**ARENA, "readback": STR, "tolerance": {"type": "number"}},
        "readback",
    ),
    _tool(
        "check_arena_timing",
        "Check the three ticks around wall insertion. Supply case or file, plus either readback or placement and snapshots. Does not certify a full cast.",
        {
            **ARENA,
            "readback": STR,
            "placement": STR,
            "snapshots": {"type": "array", "items": STR, "minItems": 1, "maxItems": 256},
            "require_server": BOOL,
            "tolerance": {"type": "number"},
        },
    ),
    _tool(
        "audit_journey",
        "Plan a mixed route, review landmarks and optionally export views and a passive GameBridge plan. See manual.journey.",
        {
            "file": STR,
            "request": {"type": "object"},
            **BAKE,
            "markers": STR,
            "tag": STR,
            "offset": INT,
            **LIMIT,
            **STRICT,
        },
        "file request",
        writes=True,
    ),
    _tool(
        "check_playtest",
        "Re-evaluate recorded movement, gates and limits offline. See manual.playtest. Reads files only.",
        {"plan": STR, "receipt": STR, "scene": STR, "markers": STR},
        "plan receipt",
    ),
    _tool(
        "compare_playtests",
        "Compare two playtest run JSON files with matching endpoints and acceptance rules.",
        {"before": STR, "after": STR, "max_extra_ticks": INT},
        "before after",
    ),
    _tool(
        "verify_journey_run",
        "Check a GameBridge run against a route plan. Does not connect to a client.",
        {"plan": STR, "receipt": STR},
        "plan receipt",
    ),
    _tool(
        "audit_integrity",
        "Whole-map support groups and attachment checks. Optional tag publishes JSON and a PNG. See manual.audit.",
        {
            "file": STR,
            "markers": STR,
            "request": {"type": "object"},
            "offset": INT,
            "tag": STR,
            **LIMIT,
            **STRICT,
        },
        "file",
        writes=True,
    ),
    _tool(
        "audit_states",
        "Evaluate route expectations across named layers and sparse block patches. See manual.audit.",
        {
            "file": STR,
            "markers": STR,
            "request": {"type": "object"},
            "offset": INT,
            "tag": STR,
            **LIMIT,
            **STRICT,
        },
        "file request",
        writes=True,
    ),
    _tool(
        "inspect_structure",
        "List raw templates, candidate Jigsaw links and interactions. File is the first pack. See manual.audit.",
        {
            "file": STR,
            "structure": STR,
            "overlays": {"type": "array", "items": STR},
            "request": {"type": "object"},
            "section": STR,
            "kind": STR,
            "offset": INT,
            "tag": STR,
            **LIMIT,
        },
        "file structure",
        writes=True,
    ),
    _tool(
        "audit_routes",
        "Compare routes for a scene, level, native NBT or packed map. See route_policy. Optional tag publishes an offline viewer.",
        {
            "file": STR,
            "markers": STR,
            "request": {"type": "object"},
            "before": STR,
            "before_markers": STR,
            "baseline": STR,
            "closed": CLOSURES,
            "before_closed": CLOSURES,
            "offset": INT,
            "tag": STR,
            **LIMIT,
            **STRICT,
        },
        "file",
        writes=True,
    ),
    _tool(
        "inspect_level",
        "List map layers or inspect the full stack at one block.",
        {"file": STR, "at": POS, "world": BOOL, "offset": INT, **LIMIT, **STRICT},
        "file",
    ),
    _tool(
        "edit_level",
        "Patch layer settings with revision checking, history and optional route enforcement.",
        {"file": STR, "patch": {"type": "object"}, "dry_run": BOOL, "enforce": BOOL, **EXPECT, **STRICT},
        "file patch expect",
        writes=True,
    ),
    _tool(
        "build_level",
        "Bake a native scene selection or a whole packed volume into a new directory.",
        {
            "file": STR,
            "tag": STR,
            "region": BOX,
            "world": BOOL,
            "packed": BOOL,
            "fill_air": BOOL,
            "keep_format": BOOL,
            "preview": BOOL,
            **BAKE,
            "baseline": STR,
            **STRICT,
        },
        "file tag",
        writes=True,
    ),
    _tool("scene_guide", "Get the scene language, API, operation, or analysis guide.", {"topic": STR}),
    _tool(
        "search_blocks",
        "Search registry IDs and translated labels, or filter by property and #rrggbb.",
        {"query": STR, "namespace": STR, "prop": STR, "color": STR, "offset": INT, **LIMIT},
    ),
    _tool(
        "get_block",
        "Verify a state and return allowed properties, defaults and preview metadata.",
        {"block": STR},
        "block",
    ),
    _tool("list_scenes", "List local scenes saved by resource ID.", LIMIT),
    _tool(
        "validate_web",
        "Validate WEB anchors and list deleted or renamed marker UIDs.",
        {**ID, "previous": STR, "offset": INT, "worldstudio": BOOL, **LIMIT, **STRICT},
        "id",
    ),
    _tool(
        "export_web",
        "Publish a verified WEB bundle in out/<namespace>/<scene>/web/<tag>. Choose a new tag.",
        {**ID, "tag": STR, "previous": STR, "height": INT, "resolution": INT, "worldstudio": BOOL, **STRICT},
        "id tag",
        writes=True,
    ),
    _tool(
        "verify_web",
        "Check all files and the chunk join in a workspace WEB bundle.",
        {"bundle": STR, "worldstudio": BOOL},
        "bundle",
    ),
    _tool(
        "project_marker",
        "Translate one marker from structure to world or arena coordinates without placing it.",
        {
            "bundle": STR,
            "uid": STR,
            "origin": POS,
            "space": {"type": "string", "enum": ["world", "arena"]},
            "instance_id": STR,
            "dimension": STR,
        },
        "bundle uid origin",
    ),
    _tool(
        "placement_marker",
        "Read a marker or sample a path by distance from an existing WorldStudio placement file. Never places blocks.",
        {
            "placement": STR,
            "uid": STR,
            "instance_id": STR,
            "seed": STR,
            "dimension": STR,
            "distance": {"type": "number"},
        },
        "placement uid",
    ),
    _tool(
        "sample_web_path",
        "Sample a WEB path by distance, optionally translated by a world origin.",
        {"bundle": STR, "uid": STR, "distance": {"type": "number"}, "origin": POS},
        "bundle uid distance",
    ),
    _tool(
        "inspect_grid",
        "Inspect one exact read-only studio-grid/1 cell. Missing samples return unknown.",
        {"grid": STR, "at": POS, "dimension": STR, "seed": STR},
        "grid at",
    ),
    _tool(
        "screen_site",
        "Screen a planned WEB origin against an exact read-only WorldStudio grid.",
        {
            "bundle": STR,
            "grid": STR,
            "origin": POS,
            "dimension": STR,
            "seed": STR,
            "instance_id": STR,
            **LIMIT,
        },
        "bundle grid origin dimension",
    ),
    _tool(
        "write_scene",
        "Validate and store a complete declarative scene. Replacements keep a snapshot.",
        {"scene": {"type": "object"}, **EXPECT, **STRICT},
        "scene",
        writes=True,
    ),
    _tool(
        "import_nbt",
        "Disassemble a versioned Java structure under this workspace, preserving its DataVersion.",
        {**ID, "path": STR, "split": STR, "palette_index": INT, "assume_version": INT, **EXPECT, **STRICT},
        "id path",
        writes=True,
    ),
    _tool(
        "read_scene",
        "Get a source page. Large nested fields are summarized unless full is true.",
        {**ID, "offset": INT, "full": BOOL, **LIMIT},
        "id",
    ),
    _tool(
        "export_markers",
        "Write the complete marker JSON and return a bounded page in local and world coordinates.",
        {**ID, "group": STR, "offset": INT, **LIMIT},
        "id",
        writes=True,
    ),
    _tool(
        "edit_scene",
        "Append operations. dry_run reports differences without changing files. Revisions allow undo.",
        {
            **ID,
            "nodes": {"type": "array", "items": {"type": "object"}, "minItems": 1},
            "dry_run": BOOL,
            "note": STR,
            **EXPECT,
            **STRICT,
        },
        "id nodes",
        writes=True,
    ),
    _tool(
        "validate_scene",
        "Check state legality, structure bounds and gameplay assertions.",
        {**ID, **STRICT},
        "id",
    ),
    _tool(
        "patch_scene",
        "Change source parameters, groups, or a node selected by its pixel ID.",
        {
            **ID,
            "changes": {"type": "array", "items": {"type": "object"}},
            "dry_run": BOOL,
            "note": STR,
            **EXPECT,
            **STRICT,
        },
        "id changes",
        writes=True,
    ),
    _tool(
        "analyze_scene",
        "Run spatial tests. Optional maps go to the project's analysis directory.",
        {**ID, "request": {"type": "object"}, **STRICT},
        "id request",
        writes=True,
    ),
    _tool(
        "pick_pixel",
        "Query the original PNG from render_scene using zero-based top-left pixel coordinates.",
        {"image": STR, "x": INT, "y": INT, "radius": INT, "cube": BOOL},
        "image x y",
    ),
    _tool(
        "patch_pixel",
        "Edit a rendered component or node. Rejects stale PNGs and changed project files.",
        {
            **ID,
            "image": STR,
            "x": INT,
            "y": INT,
            "change": {"type": "object"},
            "target": {
                "type": "string",
                "enum": ["component", "node", "generated_by", "voxel"],
                "description": "voxel changes one cell via {block: ID} or {omit: true}.",
            },
            "dry_run": BOOL,
            "note": STR,
            **EXPECT,
            **STRICT,
        },
        "id image x y change",
        writes=True,
    ),
    _tool(
        "project_pixel",
        "Locate a visible pixel for a voxel, or report that it was occluded.",
        {"image": STR, "at": POS, "world": BOOL},
        "image at",
    ),
    _tool(
        "read_camera",
        "Read the exact fixed camera from a render, for render_scene.camera.",
        {"image": STR},
        "image",
    ),
    _tool(
        "patch_pixels",
        "Atomically change multiple pixels from one or more images of the same revision.",
        {
            **ID,
            "edits": {
                "type": "array",
                "minItems": 1,
                "maxItems": 256,
                "items": {
                    "type": "object",
                    "required": ["image", "x", "y", "change"],
                    "properties": {
                        "image": STR,
                        "x": INT,
                        "y": INT,
                        "change": {"type": "object"},
                        "target": {"type": "string", "enum": ["component", "node", "generated_by", "voxel"]},
                    },
                    "additionalProperties": False,
                },
            },
            "dry_run": BOOL,
            "note": STR,
            **EXPECT,
            **STRICT,
        },
        "id edits",
        writes=True,
    ),
    _tool(
        "pick_region",
        "Return visible components and representative pixels in a rectangle.",
        {"image": STR, "rect": {"type": "array", "items": INT, "minItems": 4, "maxItems": 4}, **LIMIT},
        "image rect",
    ),
    _tool(
        "describe_node",
        "Read source expressions and evaluated geometry for a component or operation UID.",
        {**ID, "uid": STR, "offset": INT, **LIMIT, **STRICT},
        "id uid",
    ),
    _tool(
        "compare_views",
        "Compare surfaces from two PNGs rendered with the same camera.",
        {"before": STR, "after": STR, **LIMIT},
        "before after",
    ),
    _tool(
        "inspect_scene",
        "Inspect one coordinate, a floor plan, connectivity or group materials and markers.",
        {
            **ID,
            "at": POS,
            "layer": INT,
            "group": STR,
            "components": BOOL,
            "world": BOOL,
            "cells": BOOL,
            "offset": INT,
            "region": {"type": "array", "items": INT, "minItems": 6, "maxItems": 6},
            **LIMIT,
        },
        "id",
    ),
    _tool(
        "build_scene",
        "Write NBT, optional worldgen, marker data, manifest and HTML. review also renders PNGs.",
        {**ID, "review": BOOL, **BAKE, **STRICT},
        "id",
        writes=True,
    ),
    _tool(
        "render_scene",
        "Capture a view or several. First PNG is returned inline. Use bake_textures after checking shape.",
        {
            **ID,
            **BAKE,
            "views": {"type": "array", "items": STR, "minItems": 1, "maxItems": 6},
            "night": BOOL,
            "layer": INT,
            "group": STR,
            "width": INT,
            "height": INT,
            "gray": BOOL,
            "through": BOOL,
            "tag": {
                "type": "string",
                "description": "Use a new tag to keep the previous shots for compare_views.",
            },
            "camera": {"type": "object"},
            "clip": {"type": "array", "items": INT, "minItems": 6, "maxItems": 6},
        },
        "id",
        writes=True,
    ),
    _tool(
        "compare_scene",
        "Compare current compiled scene with a revision, including NBT and marker changes.",
        {**ID, "rev": STR, **LIMIT},
        "id rev",
    ),
    _tool(
        "revisions",
        "List, save, undo, redo or restore a scene snapshot. Use restore with rev.",
        {
            **ID,
            "action": {"type": "string", "enum": ["list", "snapshot", "undo", "redo", "restore"]},
            "note": STR,
            "rev": STR,
            **LIMIT,
        },
        "id action",
        writes=True,
    ),
]
BY_NAME = {tool["name"]: tool for tool in TOOLS}


def source_page(doc, offset, limit, full):
    """Avoid accidentally returning a whole imported NBT inside a single group."""
    total = len(doc["nodes"])
    page = {**doc, "nodes": doc["nodes"][offset : offset + limit]}
    remaining = 2048
    truncated = False

    def compact(obj):
        nonlocal remaining, truncated
        if isinstance(obj, (list, dict)):
            if len(obj) > remaining or len(obj) > 256:
                truncated = True
                return {"_summary": "list" if isinstance(obj, list) else "object", "total": len(obj)}
            remaining -= len(obj)
            if isinstance(obj, list):
                return [compact(v) for v in obj]
            return {k: compact(v) for k, v in obj.items()}
        if isinstance(obj, str) and len(obj) > 4096:
            truncated = True
            return {"_summary": "text", "length": len(obj)}
        return obj

    if not full:
        nodes = compact(page.pop("nodes"))
        page = {"nodes": nodes, **{k: compact(v) for k, v in page.items()}}
    return {
        "scene": page,
        "total_nodes": total,
        "offset": offset,
        "truncated": truncated,
        "next_offset": offset + limit if offset + limit < total else None,
    }


class Workspace:
    def __init__(self, root, settings=None):
        self.root = Path(root).resolve()
        require(self.root.is_dir(), "MCP root must be a local directory")
        self.catalog, self.assets = profile(settings)
        self._bake = TextureBake(self.root, self.assets if settings else None)
        self.cache = CompileCache()
        self.scenes = self.safe("scenes")
        self.out = self.safe("out")

    def _preview_assets(self, args):
        return self._bake if args.get("bake_textures") else ()

    def safe(self, path):
        raw = self.root / path
        result = raw.resolve()
        require(
            result.is_relative_to(self.root) and result != self.root and raw.absolute() == result,
            "Path must be inside the workspace and cannot use links or traversal",
            "workspace_path",
        )
        return result

    def _image(self, path):
        image = self.safe(path)
        require(
            image.is_relative_to(self.out) and image.suffix.lower() == ".png",
            "Expected an output PNG",
            "workspace_path",
        )
        self.safe(image.with_suffix(".bspick"))
        return image

    def paths(self, rid):
        ns, key = resource(rid).split(":")
        source = self.safe(self.scenes / ns / (key + ".json"))
        self.safe(source.parent / ".blockstudio" / source.name)
        return source, self.safe(self.out / ns / key)

    def _catalog(self):
        require(
            self.catalog.blocks, "No catalogue. Launch MCP with --profile containing a catalogue.", "catalog"
        )
        return self.catalog

    def _store(self, src, expect, strict):
        dest, _ = self.paths(src.get("id"))
        src = Document(src, dest.parent, root=self.scenes, chain=(dest,))
        s = compile_scene(src, catalog=self.catalog, strict=strict, cache=self.cache)
        if dest.exists():
            require(expect, "Pass the revision of the existing scene", "stale_revision")
            rev = History(dest).replace(src, "write scene", expect)
        else:
            save(dest, src)
            rev = History(dest).snapshot("first version")
        return {**s.summary(), **rev}

    def _bundle(self, value):
        folder = self.safe(value)
        manifest = folder / "bundle.json" if folder.is_dir() else folder
        require(manifest.name == "bundle.json", "Expected a WEB directory or bundle.json", "workspace_path")
        return self.safe(manifest)

    def _previous(self, args):
        if "previous" not in args:
            return None
        path = self.safe(args["previous"])
        if path.name == "bundle.json" or path.is_dir():
            return self._bundle(path)
        require(
            path.suffix.lower() == ".json", "Expected an earlier marker file or WEB bundle", "workspace_path"
        )
        return path

    def _web_query(self, tool, args, limit):
        from .web import project_web, web_sample, web_verify
        from .web_grid import TerrainGrid, assess_site
        from .web_io import fail

        origin = args.get("origin")
        if tool in ("inspect_grid", "screen_site"):
            grid = self.safe(args["grid"])
            if grid.is_dir():
                grid = self.safe(grid / "grid.json")
            require(grid.suffix == ".json", "Expected a studio-grid/1 JSON file", "workspace_path")
            if grid.name == "grid.json":
                self.safe(grid.parent / "source.json")
            layer = TerrainGrid.read(grid, dimension=args.get("dimension"), seed=args.get("seed"))
            if tool == "inspect_grid":
                return {"grid": layer.summary(), "probe": layer.probe(args["at"])}
            return assess_site(
                self._bundle(args["bundle"]),
                layer,
                origin,
                dimension=args["dimension"],
                instance_id=args.get("instance_id"),
                seed=args.get("seed"),
                limit=limit,
            )
        if tool == "placement_marker":
            from .web_placement import projection_query, read_placement

            path = self.safe(args["placement"])
            require(path.suffix.lower() == ".json", "Expected a WorldStudio placement JSON", "workspace_path")
            plan = read_placement(
                path,
                instance_id=args.get("instance_id"),
                dimension=args.get("dimension"),
                seed=args.get("seed"),
            )
            result = projection_query(plan, args["uid"], args.get("distance"))
            if "markers" in result:
                result["path"], result["marker"] = next(iter(result.pop("markers").items()))
            return result
        bundle = self._bundle(args["bundle"])
        if tool == "verify_web":
            return web_verify(bundle, worldstudio=args.get("worldstudio", False))
        if tool == "sample_web_path":
            return web_sample(bundle, args["uid"], args["distance"], origin=origin)
        plan = project_web(
            bundle,
            origin,
            instance_id=args.get("instance_id"),
            dimension=args.get("dimension"),
            space=args.get("space", "world"),
        )
        for name, marker in plan["markers"].items():
            if marker["uid"] == args["uid"]:
                return {
                    "structureId": plan["structureId"],
                    "revision": plan["revision"],
                    "instanceId": plan.get("instanceId"),
                    "origin": origin,
                    "space": plan["space"],
                    "status": plan["status"],
                    "path": name,
                    "marker": marker,
                }
        fail(
            "markers.json",
            "markers[].uid",
            "a published marker UID",
            args["uid"],
            "Check references.json for available identifiers.",
            "missing_reference",
        )

    def _level_query(self, tool, args, limit, offset):
        from .level import Level
        from .level_cli import edit_level, inspect_level
        from .route_cli import open_map
        from .routes import audit_routes, route_summary

        opts = {"catalog": self.catalog, "strict": args.get("strict", False)}
        path = self.safe(args["file"])
        output = None
        if "tag" in args:
            tag = args["tag"]
            require("/" not in tag and "\\" not in tag, "Use a single export name", "workspace_path")
            resource("level:" + tag)
            output = self.safe(self.out / "levels" / tag)
        baseline = None
        if "baseline" in args:
            baseline = self.safe(args["baseline"])
            if baseline.is_dir():
                baseline = self.safe(baseline / "routes.json")
        if tool == "edit_level":
            self.safe(path.parent / ".blockstudio" / path.name)
            return edit_level(
                path,
                args["patch"],
                root=self.root,
                expect=args["expect"],
                dry_run=args.get("dry_run", False),
                enforce=args.get("enforce", False),
                cache=self.cache,
                **opts,
            )
        if tool == "inspect_structure":
            from .audit_cli import SECTIONS, summary
            from .structure import inspect_structure

            require(all(isinstance(p, str) for p in args.get("overlays", [])), "Expected pack paths")
            section = args.get("section", "blocks")
            require(
                section in SECTIONS and (not args.get("kind") or section == "blocks"),
                "Invalid section or filter",
                "usage",
            )
            packs = [path, *(self.safe(p) for p in args.get("overlays", []))]
            report = inspect_structure(packs, args["structure"], args.get("request"), output=output)
            return summary(report, limit=limit, offset=offset, section=section, kind=args.get("kind"))
        if tool in ("audit_routes", "audit_integrity", "audit_states", "audit_journey"):

            def read(key, markers):
                return open_map(
                    self.safe(args[key]),
                    markers=self.safe(args[markers]) if markers in args else None,
                    root=self.root,
                    **opts,
                )

            scene = read("file", "markers")
            if tool == "audit_journey":
                from .journey import audit_journey
                from .journey_cli import summary

                result = audit_journey(
                    scene, args["request"], assets=self._preview_assets(args), output=output
                )
                return summary(result, limit=limit, offset=offset)
            if tool in ("audit_integrity", "audit_states"):
                from .audit_cli import summary
                from .integrity import audit_integrity
                from .states import audit_states

                if tool == "audit_integrity":
                    report = audit_integrity(scene, args.get("request"), output=output)
                else:
                    report = audit_states(scene, args["request"], output=output, strict=opts["strict"])
                return summary(report, limit=limit, offset=offset)
            suite = args.get("request", scene.source.get("routes"))
            require(suite is not None, "Supply request or embed routes in the source", "usage")
            require(
                "before_markers" not in args or "before" in args, "before_markers requires before", "usage"
            )
            old = read("before", "before_markers") if "before" in args else None
            result = audit_routes(
                scene,
                suite,
                baseline=baseline,
                before=old,
                closed=args.get("closed", ()),
                before_closed=args.get("before_closed"),
                output=output,
            )
            return route_summary(result, limit=limit, offset=offset)
        view = Level.read(path, root=self.root).compile(cache=self.cache, **opts)
        if tool == "inspect_level":
            return inspect_level(
                view, at=args.get("at"), world=args.get("world", False), limit=limit, offset=offset
            )
        return view.build(
            output,
            region=args.get("region"),
            world=args.get("world", False),
            packed=args.get("packed", False),
            fill_air=args.get("fill_air", False),
            keep_format=args.get("keep_format", False),
            preview=args.get("preview", False),
            assets=self._preview_assets(args),
            baseline=baseline,
        )

    def call(self, tool, args):
        require(tool in BY_NAME, "Unknown tool", "method")
        fields = BY_NAME[tool]["inputSchema"]
        keys(args, " ".join(fields["properties"]), " ".join(fields["required"]))
        for k, v in args.items():
            spec = fields["properties"][k]
            if spec["type"] == "number":
                from .common import number

                number(v)
                continue
            t = {"string": str, "boolean": bool, "integer": int, "object": dict, "array": list}[spec["type"]]
            require(type(v) is t and ("enum" not in spec or v in spec["enum"]), f"Invalid {k}", "arguments")
        strict = args.get("strict", False)
        limit = integer(args.get("limit", 24), 1, 128)
        offset = integer(args.get("offset", 0), 0)
        if tool in ("sample_arena", "export_arena", "verify_arena", "compare_arena", "check_arena_timing"):
            from .arena_cli import workspace_call

            return workspace_call(self, tool, args)
        if tool in ("check_playtest", "compare_playtests"):
            from .playtest_review import check_playtest, compare_playtests

            def receipt(key):
                path = self.safe(args[key])
                if path.is_dir():
                    path = self.safe(path / "run.json")
                require(path.is_file(), "Expected a playtest run.json file", "receipt")
                return path

            if tool == "compare_playtests":
                return compare_playtests(
                    receipt("before"), receipt("after"), max_extra_ticks=args.get("max_extra_ticks")
                )
            scene = None
            if "scene" in args:
                from .route_cli import open_map

                scene = open_map(
                    self.safe(args["scene"]),
                    root=self.root,
                    markers=self.safe(args["markers"]) if "markers" in args else None,
                )
            return check_playtest(self.safe(args["plan"]), receipt("receipt"), scene=scene)
        if tool == "verify_journey_run":
            from .journey_bridge import verify_run

            return verify_run(self.safe(args["plan"]), self.safe(args["receipt"]))
        if tool in (
            "audit_journey",
            "audit_integrity",
            "audit_states",
            "inspect_structure",
            "audit_routes",
            "inspect_level",
            "edit_level",
            "build_level",
        ):
            return self._level_query(tool, args, limit, offset)
        if tool in (
            "verify_web",
            "project_marker",
            "placement_marker",
            "sample_web_path",
            "inspect_grid",
            "screen_site",
        ):
            return self._web_query(tool, args, limit)
        if tool == "scene_guide":
            from .interface import guide_topic

            return guide_topic(args.get("topic"))
        if tool == "search_blocks":
            return self._catalog().search(
                args.get("query", ""),
                namespace=args.get("namespace"),
                prop=args.get("prop"),
                color=args.get("color"),
                limit=limit,
                offset=offset,
            )
        if tool == "get_block":
            state = parse(args["block"])
            verified = self._catalog().check(state)
            return {"id": state.id, **self.catalog.physical(state), "state_verified": verified}
        if tool == "compare_views":
            from .review import compare_views

            images = [self.safe(args[k]) for k in ("before", "after")]
            for image in images:
                require(
                    image.suffix.lower() == ".png" and image.is_relative_to(self.out),
                    "Expected an output PNG",
                    "workspace_path",
                )
                self.safe(image.with_suffix(".bspick"))
            return compare_views(*images, limit=limit)
        if tool in ("pick_pixel", "pick_region", "project_pixel", "read_camera"):
            path = self.safe(args["image"])
            require(
                path.suffix.lower() == ".png" and path.is_relative_to(self.out),
                "Provide an output PNG",
                "workspace_path",
            )
            self.safe(path.with_suffix(".bspick"))
            with PickMap(path) as index:
                if tool == "project_pixel":
                    return index.project(args["at"], world=args.get("world", False))
                if tool == "read_camera":
                    return {"camera": index.frame["camera"], "image": str(path)}
                if tool == "pick_region":
                    require(len(args["rect"]) == 4, "Provide [x0,y0,x1,y1]")
                    return index.region(*args["rect"], limit=limit)
                return index.pick(
                    args["x"], args["y"], radius=args.get("radius", 1), cube=args.get("cube", False)
                )
        if tool == "list_scenes":
            ids = []
            for p in self.scenes.rglob("*.json"):
                if ".blockstudio" in p.parts:
                    continue
                parts = p.relative_to(self.scenes).with_suffix("").parts
                if len(parts) >= 2:
                    ids.append(parts[0] + ":" + "/".join(parts[1:]))
            return {"total": len(ids), "scenes": sorted(ids)[:limit]}
        if tool == "write_scene":
            return self._store(args["scene"], args.get("expect"), strict)
        if tool == "import_nbt":
            path = self.safe(args["path"])
            require(path.suffix.lower() == ".nbt", "Input must have a .nbt extension")
            imported = import_template(
                path.read_bytes(),
                args["id"],
                split=args.get("split", "none"),
                palette_index=args.get("palette_index"),
                assume_version=args.get("assume_version"),
            )
            return self._store(imported, args.get("expect"), strict)
        source, folder = self.paths(args["id"])
        require(source.is_file(), "No such scene. Use write_scene or import_nbt first.", "not_found")
        h = History(source)
        doc = Document.read(source, root=self.scenes)
        require(doc.get("id") == args["id"], "Scene ID and path differ", "workspace_path")
        revision = h.digest(doc)
        if tool == "revisions":
            action = args["action"]
            if action == "list":
                return h.list(limit)
            if action == "snapshot":
                return h.snapshot(args.get("note", "snapshot"))
            if action == "restore":
                require("rev" in args, "restore requires rev")
                require(h.read(args["rev"]).get("id") == args["id"], "Invalid snapshot ID")
                return h.restore(args["rev"])
            return h.step(-1 if action == "undo" else 1)
        if tool == "read_scene":
            return {"revision": revision, **source_page(doc, offset, limit, args.get("full", False))}
        if tool == "build_scene":
            return build(
                doc,
                folder,
                catalog=self.catalog,
                strict=strict,
                assets=self._preview_assets(args),
                review=args.get("review", False),
            )
        scene = compile_scene(doc, catalog=self.catalog, strict=strict, cache=self.cache)
        if tool == "validate_web":
            from .web_markers import validate_web

            report = validate_web(
                scene,
                previous=self._previous(args),
                file=str(source),
                worldstudio=args.get("worldstudio", False),
            )
            for key in ("issues", "warnings", "renamed", "invalidated", "references"):
                report[key + "Count"] = len(report[key])
                report[key] = report[key][offset : offset + limit]
            return report
        if tool == "export_web":
            from .web import web_export

            tag = args["tag"]
            require(
                "/" not in tag and resource("studio:" + tag), "Use a single tag, e.g. first", "workspace_path"
            )
            return web_export(
                scene,
                self.safe(folder / "web" / tag),
                previous=self._previous(args),
                height=args.get("height", 16),
                resolution=args.get("resolution", 8),
                worldstudio=args.get("worldstudio", False),
            )
        if tool == "export_markers":
            from .markers import export_markers

            return export_markers(
                scene,
                self.safe(folder / "annotations" / "markers.json"),
                group=args.get("group"),
                limit=limit,
                offset=offset,
            )
        if tool == "analyze_scene":
            return analyze(scene, args["request"], self.safe(folder / "analysis"))
        if tool == "describe_node":
            from .inspect import describe_node

            return describe_node(scene, args["uid"], limit=limit, offset=offset)
        if tool == "validate_scene":
            return {
                **scene.summary(),
                "revision": revision,
                "project_revision": scene.project_revision,
                "dependencies": scene.dependencies,
                "verified_states": not scene.unverified,
            }
        if tool == "inspect_scene":
            if args.get("components"):
                return components(scene, args.get("group"), limit)
            return {
                "revision": revision,
                **inspect_scene(
                    scene,
                    at=args.get("at"),
                    layer=args.get("layer"),
                    group=args.get("group"),
                    region=args.get("region"),
                    limit=limit,
                    world=args.get("world", False),
                    cells=args.get("cells", False),
                    offset=offset,
                ),
            }
        if tool in ("edit_scene", "patch_scene", "patch_pixel", "patch_pixels"):
            expect = args.get("expect", revision)
            require(
                len(expect) >= 8
                and (revision.startswith(expect) or scene.project_revision.startswith(expect)),
                "Revision mismatch",
                "stale_revision",
                actual=revision,
            )
            extra = {}
            if tool == "edit_scene":
                require(args["nodes"], "Append at least one node")
                new = doc.context({**doc, "nodes": [*doc["nodes"], *args["nodes"]]})
            elif tool == "patch_pixels":
                from .project import pixel_changes

                extra = pixel_changes(scene, args["edits"], resolve=self._image)
                new = patch_scene(doc, extra["changes"], compiled=scene)
            elif tool == "patch_pixel":
                from .project import pixel_change

                image = self._image(args["image"])
                hit, op = pixel_change(
                    scene, image, args["x"], args["y"], args["change"], target=args.get("target", "component")
                )
                extra = {"pick": hit, "change": op}
                new = patch_scene(doc, op, compiled=scene)
            else:
                new = patch_scene(doc, args["changes"], compiled=scene)
            updated = compile_scene(new, catalog=self.catalog, strict=strict, cache=self.cache)
            require(updated.id == args["id"], "Use write_scene to create a new ID", "workspace_path")
            result = {
                **extra,
                "before": revision,
                "after": h.digest(new),
                "delta": diff(scene, updated),
                "checks": updated.checks,
                "warnings": updated.warnings,
                "dry_run": args.get("dry_run", False),
                "incremental": updated.incremental,
            }
            if not result["dry_run"]:
                result.update(h.replace(new, args.get("note", "edit"), revision))
            return result
        if tool == "compare_scene":
            return diff(
                compile_scene(doc.context(h.read(args["rev"])), catalog=self.catalog), scene, limit=limit
            )
        if tool == "render_scene":
            output = self.safe(folder / "shots")
            if "tag" in args:
                tag = args["tag"]
                require(
                    "/" not in tag and len(tag) <= 48,
                    "Use one lowercase path segment for tag",
                    "workspace_path",
                )
                resource("tag:" + tag)
                output = self.safe(output / tag)
            views = args.get("views", ["hero"])
            camera = args.get("camera", {})
            require(1 <= len(views) <= 6, "Use one to six views")
            return render(
                scene,
                output,
                assets=self._preview_assets(args),
                views=views,
                width=integer(args.get("width", camera.get("width", 960)), 128, 1920),
                height=integer(args.get("height", camera.get("height", 672)), 128, 1440),
                night=args.get("night", False),
                layer=args.get("layer"),
                group=args.get("group"),
                clip=args.get("clip"),
                camera=args.get("camera"),
                through=args.get("through", False),
                gray=args.get("gray", False),
            )
        raise StudioError("method", "Not implemented")


def dispatch(workspace, request):
    mapping(request)
    if "id" not in request:
        return None
    rid = request["id"]
    method = request.get("method")
    params = request.get("params", {})
    envelope = {"jsonrpc": "2.0", "id": rid}
    if request.get("jsonrpc") != "2.0" or not isinstance(method, str) or not isinstance(params, dict):
        return {**envelope, "error": {"code": -32600, "message": "Invalid request"}}
    if method == "initialize":
        proposed = params.get("protocolVersion")
        result = {
            "protocolVersion": proposed if proposed in PROTOCOLS else PROTOCOLS[0],
            "serverInfo": {"name": "blockstudio", "version": __version__},
            "capabilities": {"tools": {"listChanged": False}},
            "instructions": "Start with scene_guide. Pass resource IDs, not file names. Validate, render, inspect, edit and build.",
        }
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": TOOLS}
    elif method == "tools/call":
        name = params.get("name")
        if not isinstance(name, str) or name not in BY_NAME:
            return {**envelope, "error": {"code": -32602, "message": "Unknown tool"}}
        try:
            data = {"ok": True, **workspace.call(name, params.get("arguments", {}))}
            if "bake_textures" in BY_NAME[name]["inputSchema"]["properties"]:
                preview = data.get("render", data.get("guidance", data))
                preview.pop("fallback", None)  # Full diagnostics stay in the build manifest.
                if preview.get("texture_mode") == "shape" and not preview.get("gray"):
                    preview["texture_hint"] = "色块预览。确认造型后传 bake_textures=true 烘焙本地贴图。"
            content = [{"type": "text", "text": dumps(data)}]
            if name == "render_scene":
                image = Path(next(iter(data["shots"].values()))).read_bytes()
                content.append(
                    {
                        "type": "image",
                        "mimeType": "image/png",
                        "data": base64.b64encode(image).decode("ascii"),
                    }
                )
            result = {"content": content, "structuredContent": data, "isError": False}
        except INPUT_ERRORS as exc:
            data = error_json(exc)
            result = {
                "content": [{"type": "text", "text": dumps(data)}],
                "structuredContent": data,
                "isError": True,
            }
    else:
        return {**envelope, "error": {"code": -32601, "message": "Method not found"}}
    return {**envelope, "result": result}


def serve(root, settings):
    # A startup error belongs on stderr, never in the JSON-RPC message stream.
    try:
        workspace = Workspace(root, settings)
    except INPUT_ERRORS as exc:
        print(dumps(error_json(exc)), file=sys.stderr)
        return 2
    for line in sys.stdin:
        try:
            req = loads(line)
            if isinstance(req, dict):
                response = dispatch(workspace, req)
            else:
                response = {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {"code": -32600, "message": "Invalid request"},
                }
        except INPUT_ERRORS:
            response = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}
        if response is not None:
            print(dumps(response), flush=True)
    return 0
