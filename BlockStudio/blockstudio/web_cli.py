"""CLI adapters for the optional WEB exchange profile. Also available through the JSON request dispatcher."""

from __future__ import annotations

from pathlib import Path

from .common import integer, require, save
from .compiler import compile_scene
from .config import profile, read_scene
from .web import _projection, _root, web_export, web_sample, web_verify
from .web_grid import TerrainGrid, _screen
from .web_io import context, fail
from .web_markers import validate_web
from .web_placement import projection_query, read_placement


def commands(p, setup):
    actions = p.add_subparsers(dest="action", required=True)
    for key, desc in (
        ("validate", "Check WEB markers and compare stable UIDs to a previous delivery"),
        ("export", "Publish a new, verified WEB bundle with the native build and chunk layout"),
        ("verify", "Verify pins, references, geometry and byte-identical chunk reassembly"),
        ("project", "Project local markers, geometry and parts to a planned origin exactly once"),
        ("sample", "Sample a local or translated path by distance in blocks"),
        ("placement", "Read a pinned WorldStudio placement or sample a verified instance by UID"),
        ("grid", "Inspect read-only WorldStudio columns and display unsampled gaps"),
        ("site", "Screen declared supports and entrance cells against sampled terrain"),
    ):
        cmd = actions.add_parser(key, help=desc, description=desc)
        if key in ("validate", "export", "verify"):
            cmd.add_argument(
                "--worldstudio",
                action="store_true",
                help="Enforce WorldStudio reader limits. Export resolves relative path and camera UIDs in the delivery copy.",
            )
        if key in ("validate", "export"):
            cmd.add_argument("scene", help="Scene JSON, '-' for stdin, or a structure NBT")
            cmd.add_argument("--previous", help="Previous WEB bundle directory or native marker JSON")
            setup(cmd, validate=True)
        if key == "export":
            cmd.add_argument("--height", type=int, default=16, help="Vertical size of each NBT slice")
            cmd.add_argument(
                "--resolution", type=int, default=8, help="Surface subdivisions on each axis (1..64)"
            )
        if key in ("verify", "project", "sample", "site"):
            cmd.add_argument("bundle", help="Directory or bundle.json")
        if key in ("project", "sample", "site"):
            cmd.add_argument("--origin", type=int, nargs=3, required=key != "sample", metavar=("X", "Y", "Z"))
        if key in ("project", "sample"):
            cmd.add_argument("--space", choices=("world", "arena"), default="world")
        if key in ("project", "site"):
            cmd.add_argument("--instance-id", help="Caller-assigned instance, never a placement receipt")
            cmd.add_argument(
                "--rotation", type=int, default=0, help="Translation only. Rotation must be zero."
            )
            cmd.add_argument("--mirror", default="none", help="Translation only. Mirror must be none.")
        if key == "placement":
            cmd.add_argument("placement", help="WorldStudio web-placement/1 JSON")
            cmd.add_argument("--instance-id", help="Select one instance. Required for multi-instance plans.")
            cmd.add_argument("--seed", help="Expected seed as a signed 64-bit decimal string")
            cmd.add_argument(
                "--distance", type=float, help="Sample the selected path UID at this arc distance in blocks"
            )
        if key in ("project", "placement"):
            cmd.add_argument("--uid", help="Return one marker or path by exact UID")
        if key == "sample":
            cmd.add_argument("uid", help="Exact path UID, including @")
            cmd.add_argument("distance", type=float, help="Arc distance in blocks")
        if key in ("grid", "site"):
            cmd.add_argument("grid", help="studio-grid/1 JSON. Use '-' for a missing sample in site.")
            cmd.add_argument("--seed", help="Expected seed as a signed 64-bit decimal string")
            cmd.add_argument("--provenance", help="web-grid-source/1 sidecar")
            cmd.add_argument("--map", help="New north-up XZ PNG. Sample gaps are hatched.")
            cmd.add_argument("--layer", type=int, help="World Y for the PNG, default is the surface")
        if key in ("grid", "site", "project", "placement"):
            cmd.add_argument("--dimension", required=key == "site", help="Target dimension ID")
        if key == "grid":
            cmd.add_argument("--at", type=int, nargs=3, action="append", help="Exact world XYZ (repeatable)")
            cmd.add_argument("--column", type=int, nargs=2, help="Exact world X Z")
            cmd.add_argument(
                "--detail", help="Optional block-state structure NBT to compare against sampled IDs"
            )
            cmd.add_argument(
                "--detail-origin", nargs=3, type=int, help="World XYZ minimum corner of the detail NBT"
            )
            cmd.add_argument("--detail-sha256", help="Expected SHA-256 of the NBT bytes")
            cmd.add_argument(
                "--expand", action="store_true", help="Also unpack every Y in the selected column"
            )
        if key in ("validate", "project", "site", "placement"):
            cmd.add_argument(
                "--limit", type=int, default=32, help="Maximum detail rows (0..256) in terminal output"
            )
        if key in ("validate", "export", "project", "site", "grid", "placement"):
            cmd.add_argument(
                "--out", "-o", required=key == "export", help="New export directory or full JSON report file"
            )


def _new_file(path):
    if path:
        p = Path(path)
        require(
            not p.exists() and not p.is_symlink(),
            "Choose a new output file",
            "output_conflict",
            path=str(path),
        )


def _report(args, result):
    if args.out:
        if args.action in ("project", "placement"):
            base = Path(args.out).resolve().parent
            source = (
                Path(args.placement) if args.action == "placement" else _root(args.bundle) / "bundle.json"
            ).resolve()
            if not source.is_relative_to(base):
                fail(
                    args.out,
                    "dependencies[0].path",
                    "a source under the report directory",
                    source.name,
                    "Save the report next to its input JSON or at a parent of the input folder.",
                    "web_path",
                )
            result["dependencies"][0]["path"] = source.relative_to(base).as_posix()
        save(args.out, result)
    reply = dict(result)
    if args.out:
        reply["output"] = str(args.out)
    if args.action in ("project", "placement"):
        if args.uid is not None:
            return reply
        reply["markers"] = dict(list(result["markers"].items())[: args.limit])
        reply["totalMarkers"] = len(result["markers"])
        for key in ("paths", "surfaces", "entrances", "pieces"):
            reply[key] = len(result[key])
        reply["foundation"] = {
            "columns": len(result["foundation"]["columns"]),
            "coverage": result["foundation"]["coverage"],
        }
    if args.action == "validate":
        for key in ("references", "issues", "warnings", "invalidated", "renamed"):
            reply[key + "Count"] = len(result[key])
            reply[key] = result[key][: args.limit]
        reply["ok"] = result["valid"]
    return reply


def command(args, *, stdin):
    action = args.action
    if hasattr(args, "limit"):
        integer(args.limit, 0, 256)
    if action == "verify":
        return web_verify(args.bundle, worldstudio=args.worldstudio)
    if action == "sample":
        return web_sample(args.bundle, args.uid, args.distance, origin=args.origin, space=args.space)
    _new_file(args.out)
    if action in ("validate", "export"):
        with context(
            args.scene, hint="Correct the source scene and recompile. Out-of-bounds cells are never clamped."
        ):
            catalog, _ = profile(args.profile, catalog=args.catalog)
            scene = compile_scene(read_scene(args.scene, stdin=stdin), catalog=catalog, strict=args.strict)
        if action == "validate":
            return _report(
                args,
                validate_web(scene, previous=args.previous, file=args.scene, worldstudio=args.worldstudio),
            )
        return web_export(
            scene,
            args.out,
            previous=args.previous,
            height=args.height,
            resolution=args.resolution,
            worldstudio=args.worldstudio,
        )
    plan = None
    if action == "placement":
        plan = read_placement(
            args.placement, instance_id=args.instance_id, dimension=args.dimension, seed=args.seed
        )
        return _report(args, projection_query(plan, args.uid, args.distance))
    if action in ("project", "site"):
        plan, scene = _projection(
            args.bundle,
            args.origin,
            dimension=args.dimension,
            instance_id=args.instance_id,
            space=getattr(args, "space", "world"),
            rotation=args.rotation,
            mirror=args.mirror,
        )
    if action == "project":
        return _report(args, projection_query(plan, args.uid))
    _new_file(args.map)
    if args.map and args.out:
        require(
            Path(args.map).resolve() != Path(args.out).resolve(),
            "Choose separate PNG and report files",
            "output_conflict",
        )
    require(args.layer is None or args.map, "--layer requires --map", "usage")
    grid = None
    if args.grid != "-" or action != "site":
        grid = TerrainGrid.read(
            args.grid, dimension=args.dimension, seed=args.seed, provenance=args.provenance
        )
    elif args.map or args.provenance:
        fail("grid.json", "$", "grid for the requested map or sidecar", None)
    if action == "site":
        result = _screen(
            plan, scene, grid, seed=args.seed, limit=4096 if args.out or args.map else args.limit
        )
    else:
        result = grid.summary()
        require(
            bool(args.detail) == bool(args.detail_origin) and (not args.detail_sha256 or args.detail),
            "Use --detail and --detail-origin together for NBT checks.",
            "usage",
        )
        if args.detail:
            result["detail"] = grid.compare_nbt(
                args.detail, args.detail_origin, expected_sha256=args.detail_sha256
            )
            result["ok"] = result["detail"]["verified"]
        require(not args.expand or args.column, "--expand requires --column", "usage")
        if args.at:
            integer(len(args.at), 1, 256)
            result["probes"] = [grid.probe(p) for p in args.at]
        if args.column:
            result["column"] = grid.column(*args.column, expand=args.expand)
    if args.map:
        result["map"] = grid.map(
            args.map, y=args.layer, projection=plan, report=result if action == "site" else None
        )
    reply = _report(args, result)
    if action == "site":
        reply["issues"] = result["issues"][: args.limit]
        reply["truncated"] = result["total"] > len(reply["issues"])
    return reply
