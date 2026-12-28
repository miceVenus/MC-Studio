"""Input and project configuration shared by the CLI and MCP adapter."""

from __future__ import annotations

from pathlib import Path

from .catalog import Catalog
from .common import GAME, VERSION, items, keys, load, mapping
from .compiler import NODE_FIELDS, TOP_FIELDS
from .templates import import_template


def profile_paths(filename):
    root = Path(filename).resolve().parent
    options = mapping(load(filename), "profile")
    keys(options, "catalog assets")
    catalog = root / options["catalog"] if options.get("catalog") else None
    return catalog, [root / p for p in items(options.get("assets", []))]


def profile(filename=None, *, catalog=None, assets=()):
    if filename:
        default, paths = profile_paths(filename)
        catalog = catalog or default
        assets = paths + list(assets or ())
    return Catalog.read(catalog), list(assets or ())


def read_scene(filename, *, stdin=None, id=None):
    if str(filename) == "-" and stdin is not None:
        from .common import loads

        return mapping(loads(stdin.read()))
    path = Path(filename)
    if path.suffix.lower() == ".nbt":
        return import_template(path.read_bytes(), id or "blockstudio:imported")
    from .project import Document

    return Document.read(path)


def guide():
    from .checks import CHECKS
    from .render import VIEWS

    return {
        "target": {"edition": "Java", "minecraft": GAME, "data_version": VERSION},
        "level_workflow": [
            "guide --topic level",
            "routes",
            "level inspect",
            "level edit --dry-run",
            "level build --preview",
            "routes --baseline ... --enforce",
        ],
        "workflow": [
            "catalog scan",
            "catalog search",
            "init",
            "validate",
            "render",
            "pick",
            "node",
            "patch-pixel",
            "render --camera",
            "compare",
            "analyze",
            "build",
        ],
        "conventions": [
            "x east, y up, z south. Inclusive endpoints. Zero-based local voxel positions.",
            "Use namespace:path[prop=value] or $material. Later writes win by default.",
            "Air clears terrain. Omitted positions preserve terrain.",
            "Group transform: mirror, clockwise rotation in degrees, translation.",
            "Checks use local scene coordinates or full group and marker names.",
            "world = origin + local. Use inspect --world or analyze with space=world.",
            "Set a uid on editable nodes. Use the original PNG with its .bspick sidecar.",
            "Only path-bound VFX markers may omit at. Use guide --topic web for optional WEB exchange.",
        ],
        "fields": TOP_FIELDS.split(),
        "nodes": {
            key: {"requires": req.split(), "optional": opt.split()} for key, (req, opt) in NODE_FIELDS.items()
        },
        "checks": {k: v.split() for k, v in CHECKS.items()},
        "views": VIEWS,
        "example": starter("demo:gate", (9, 7, 9)),
    }


def starter(id, size):
    from .common import FORMAT
    from .state import pos

    sx, sy, sz = pos(size, lo=1, hi=1024)
    return {
        "format": FORMAT,
        "id": id,
        "title": id.split(":")[-1],
        "size": [sx, sy, sz],
        "seed": 0,
        "materials": {"floor": "minecraft:stone_bricks"},
        "nodes": [
            {
                "op": "group",
                "name": "base",
                "nodes": [{"op": "box", "from": [0, 0, 0], "to": [sx - 1, 0, sz - 1], "block": "$floor"}],
            }
        ],
        "checks": [{"kind": "expect", "at": [0, 0, 0], "block": "minecraft:stone_bricks"}],
    }
