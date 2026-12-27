"""Command and input adapters shared by route reports and the layer editor."""

from __future__ import annotations

from pathlib import Path

from . import nbt
from .common import load, loads, require
from .compiler import compile_scene
from .config import profile
from .project import Document
from .routes import audit_routes, guide_routes, route_summary
from .volume import PackedMap


def open_map(path, *, markers=None, catalog=None, strict=False, root=None):
    """Resolve a scene, structure NBT, level, or byte-palette map. No user Python is executed."""
    file = Path(path).resolve()
    if root is not None:
        require(file.is_relative_to(Path(root).resolve()), "Map outside workspace", "workspace_path")
        if markers is not None:
            require(
                Path(markers).resolve().is_relative_to(Path(root).resolve()),
                "Plan outside workspace",
                "workspace_path",
            )
    if file.suffix.lower() == ".nbt":
        require(file.stat().st_size <= nbt.MAX_BYTES, "NBT file exceeds size limit", "limit")
        data = file.read_bytes()
        raw = nbt.decode(data, raw_bytes=True)
        if "Format" in raw or "Voxels" in raw:
            result = PackedMap.from_nbt(raw, markers=markers, catalog=catalog)
            if strict:
                require(catalog and catalog.blocks, "Strict verification needs --catalog", "catalog")
                for state in result.palette:
                    require(
                        catalog.version_ok() and catalog.check(state),
                        "Missing or unverified volume state",
                        "unverified_state",
                        state=str(state),
                    )
            return result
        from .templates import import_template

        doc = import_template(data, "blockstudio:imported")
    else:
        doc = Document.read(file, root=root)
        if doc.get("format") == "blockstudio.level/1":
            from .level import Level

            require(markers is None, "Set the map's marker file inside the level document", "usage")
            return Level(doc).compile(catalog=catalog, strict=strict)
    require(
        markers is None,
        "--markers is for packed maps. Scene and level markers are already included.",
        "usage",
    )
    return compile_scene(doc, catalog=catalog, strict=strict)


def commands(cmd, setup):
    cmd.add_argument("scene", help="Scene, level, structure NBT or compact fixed map")
    cmd.add_argument("suite", nargs="?", help="JSON route suite or - for stdin. Omit for --from / --to")
    cmd.add_argument("--markers", help="World-coordinate point table for a packed map")
    cmd.add_argument("--from", dest="start", help="Marker path or UID. Without --to, audit all other markers")
    cmd.add_argument("--to", dest="targets", action="append", help="Target marker (repeatable)")
    cmd.add_argument(
        "--engine", choices=["collision", "tiles"], help="Collision shapes or discrete column checks"
    )
    cmd.add_argument("--movement", choices=["walk", "jump"])
    cmd.add_argument("--max-steps", type=int, help="Upper bound for the number of cardinal steps")
    cmd.add_argument("--max-increase", type=int, help="Allowed extra steps relative to the baseline")
    cmd.add_argument("--baseline", help="Previous routes.json or its directory")
    cmd.add_argument("--before", help="Alternate source to evaluate with the same suite")
    cmd.add_argument("--before-markers", help="Point table for --before")
    for name in ("closed", "before-closed"):
        cmd.add_argument(
            "--" + name,
            type=int,
            nargs=6,
            action="append",
            metavar="N",
            help="Temporary inclusive closure for feet X0 Y0 Z0 X1 Y1 Z1. Repeatable.",
        )
    cmd.add_argument(
        "-o", "--out", help="Fresh report directory. Includes paths and an offline interactive map"
    )
    cmd.add_argument(
        "--enforce",
        action="store_true",
        help="Return nonzero if any route fails its budget or is unreachable",
    )
    cmd.add_argument("--full", action="store_true", help="Return all path points in the requested page")
    cmd.add_argument("--limit", type=int, default=12)
    cmd.add_argument("--offset", type=int, default=0)
    setup(cmd, validate=True)


def command(args, *, stdin):
    catalog, _ = profile(args.profile, catalog=args.catalog)
    scene = open_map(args.scene, markers=args.markers, catalog=catalog, strict=args.strict)
    if args.suite:
        require(
            not any((args.start, args.targets, args.engine, args.movement))
            and args.max_steps is None
            and args.max_increase is None,
            "Put route and movement options in the suite when using a suite file",
            "usage",
        )
        spec = loads(stdin.read()) if args.suite == "-" else load(args.suite)
    elif args.start:
        targets = args.targets or sorted(
            k for k, v in scene.markers.items() if args.start not in (k, v["uid"])
        )
        spec = {
            "space": "world",
            "from": args.start,
            "engine": args.engine or "collision",
            "movement": args.movement or "walk",
            "routes": [{"id": k, "to": k} for k in targets],
            "policy": {
                k: v
                for k, v in (("max_steps", args.max_steps), ("max_increase", args.max_increase))
                if v is not None
            },
        }
    else:
        require(
            not args.targets
            and not args.engine
            and not args.movement
            and args.max_steps is None
            and args.max_increase is None,
            "Use --from to specify a starting marker",
            "usage",
        )
        spec = scene.source.get("routes")
        require(
            spec is not None,
            "Supply a route suite or --from with a start marker",
            "usage",
            example=guide_routes()["example"],
        )
    require(not args.before_markers or args.before, "--before-markers requires --before", "usage")
    before = (
        open_map(args.before, markers=args.before_markers, catalog=catalog, strict=args.strict)
        if args.before
        else None
    )
    result = audit_routes(
        scene,
        spec,
        before=before,
        baseline=args.baseline,
        closed=args.closed or (),
        before_closed=args.before_closed,
        output=args.out,
    )
    summary = route_summary(result, limit=args.limit, offset=args.offset, full=args.full)
    if args.enforce and result["pending_comparisons"]:
        summary.update(
            ok=False,
            error={
                "code": "route_baseline",
                "message": "Relative thresholds need --baseline, --before or --before-closed.",
                "routes": result["pending_comparisons"],
            },
        )
    elif args.enforce and not result["passed"]:
        summary.update(
            ok=False,
            error={"code": "route_failed", "message": "Route checks failed", "failures": result["failures"]},
        )
    return summary
