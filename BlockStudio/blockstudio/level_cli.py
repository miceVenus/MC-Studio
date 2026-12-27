"""CLI/JSON entry points for level inspection, revisioned edits and exports."""

from __future__ import annotations

from pathlib import Path

from .common import integer, items, keys, load, loads, mapping, require
from .config import profile
from .history import History
from .level import Level
from .routes import route_summary


def commands(p, setup):
    sub = p.add_subparsers(dest="action", required=True)
    for action, desc in (
        ("inspect", "List map layers and query a block stack"),
        ("edit", "Edit placements or layer order and compare embedded routes"),
        ("build", "Export a native scene selection or bake a full level to fixed-map NBT"),
    ):
        cmd = sub.add_parser(action, help=desc, description=desc)
        cmd.add_argument("scene", help="blockstudio.level/1 JSON document")
        if action == "inspect":
            cmd.add_argument("--at", nargs=3, type=int, metavar="N")
            cmd.add_argument("--limit", type=int, default=32)
            cmd.add_argument("--offset", type=int, default=0)
        if action == "edit":
            cmd.add_argument("patch", help="JSON {layers: [{uid, ...}], order?: [...]} or - for stdin")
            cmd.add_argument("--expect", help="Source revision prefix (8+ characters)")
            cmd.add_argument(
                "--dry-run",
                action="store_true",
                help="Compile the new state and return the path differences without writing",
            )
            cmd.add_argument("--note", default="edit level")
            cmd.add_argument(
                "--enforce", action="store_true", help="Reject the edit if a configured route fails"
            )
        if action == "build":
            cmd.add_argument("-o", "--out", required=True, help="New output directory")
            cmd.add_argument(
                "--region", type=int, nargs=6, metavar="N", help="Crop to inclusive X0 Y0 Z0 X1 Y1 Z1"
            )
            cmd.add_argument(
                "--packed", action="store_true", help="Produce blockstudio.volume/1 instead of a scene"
            )
            cmd.add_argument(
                "--fill-air",
                action="store_true",
                help="For packed output, convert omissions into explicit air",
            )
            cmd.add_argument("--baseline", help="Compare embedded routes to a prior routes.json")
            cmd.add_argument(
                "--keep-format", action="store_true", help="Preserve the base volume format when packing"
            )
            cmd.add_argument(
                "--preview",
                action="store_true",
                help="Include a standalone 3D preview of the scene selection",
            )
        if action != "edit":
            cmd.add_argument(
                "--world", action="store_true", help="Use world coordinates for the query or region"
            )
        setup(cmd, validate=True, assets=action == "build")


def inspect_level(view, *, at=None, world=False, limit=32, offset=0):
    result = view.summary()
    integer(offset, 0)
    integer(limit, 1, 256)
    layers = result["layers"]
    result.update(
        layers=layers[offset : offset + limit],
        offset=offset,
        layer_count=len(layers),
        more=offset + limit < len(layers),
    )
    result["overlap_counts"] = result["overlap_counts"][:limit]
    if at is not None:
        result["cell"] = view.inspect(at, world=world)
    return result


def edit_level(
    path, patch, *, expect=None, dry_run=False, enforce=False, note="edit level", root=None, **opts
):
    """Validate the entire patch before writing history. Verify the current snapshot again on commit."""
    level = Level.read(path, root=root)
    keys(patch, "layers order")
    require(
        patch.get("layers") or "order" in patch,
        "An edit must change at least one layer or its order",
        "usage",
    )
    old = level.compile(**opts)
    if expect is not None:
        require(
            isinstance(expect, str) and len(expect) >= 8 and old.revision.startswith(expect),
            "Level source changed",
            "stale_revision",
            actual=old.revision,
        )
    touched = set()
    for entry in items(patch.get("layers", [])):
        row = dict(mapping(entry))
        uid = row.pop("uid", None)
        require(
            isinstance(uid, str) and uid not in touched,
            "Supply one edit per layer UID",
            "duplicate_layer",
            layer=uid,
        )
        level.edit(uid, **row)
        touched.add(uid)
    if "order" in patch:
        level.order(patch["order"])
    new = level.compile(**opts)
    result = {
        "before": old.revision,
        "revision": new.revision,
        "project_revision": new.project_revision,
        "dry_run": dry_run,
        "written": False,
        "changed": old.revision != new.revision,
        "layers": [r for r in new.layers if r["uid"] in touched],
        "overwrites": new.summary()["overwrites"],
    }
    if "routes" in new.source:
        report = new.audit(before=old)
        result["routes"] = route_summary(report)
        if enforce and not report["passed"]:
            result.update(
                ok=False,
                error={
                    "code": "route_failed",
                    "message": "Edit would break a level route",
                    "failures": report["failures"],
                },
            )
            return result
    elif enforce:
        require(False, "Configure routes before enforcing them", "usage")
    if result["changed"] and not dry_run:
        History(path).replace(level.data, note, expected=old.revision)
        result["written"] = True
    return result


def command(args, *, stdin):
    catalog, assets = profile(args.profile, catalog=args.catalog, assets=getattr(args, "assets", None))
    opts = {"catalog": catalog, "strict": args.strict}
    if args.action == "edit":
        patch = loads(stdin.read()) if args.patch == "-" else load(args.patch)
        return edit_level(
            Path(args.scene),
            patch,
            expect=args.expect,
            dry_run=args.dry_run,
            enforce=args.enforce,
            note=args.note,
            **opts,
        )
    view = Level.read(args.scene).compile(**opts)
    if args.action == "inspect":
        return inspect_level(view, at=args.at, world=args.world, limit=args.limit, offset=args.offset)
    return view.build(
        args.out,
        region=args.region,
        world=args.world,
        packed=args.packed,
        fill_air=args.fill_air,
        keep_format=args.keep_format,
        preview=args.preview,
        assets=assets,
        baseline=args.baseline,
    )
