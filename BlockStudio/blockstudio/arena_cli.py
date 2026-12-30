"""CLI and workspace adapters for offline cover analysis. No game client imports."""

from .arena import VARIANTS, sample_arena
from .arena_check import compare_arena
from .arena_io import export_arena, verify_arena
from .arena_timing import check_arena_timing
from .common import loads, require, resource


def commands(parser):
    actions = parser.add_subparsers(dest="action", required=True)
    for key, desc in (
        ("sample", "Predict world-space ray endpoints, first cells and player sight at arbitrary cast ticks"),
        ("export", "Publish verified NBT, WEB bundles, WorldStudio sites and separate dynamic patches"),
        ("verify", "Recheck delivery integrity, voxel round-trip and the cover contrast offline"),
        (
            "timing",
            "Check a dynamic wall immediately before, at and after insertion, including ray endpoints",
        ),
        (
            "compare",
            "Compare slot and ray observations with expected geometry, keeping evidence gaps explicit",
        ),
    ):
        p = actions.add_parser(key, help=desc, description=desc)
        if key == "verify":
            p.add_argument("folder", help="Arena delivery directory or arena.json")
        else:
            p.add_argument("case", help="Arena case JSON or - for stdin. See guide --topic arena")
        if key == "sample":
            p.add_argument("--variant", choices=VARIANTS, default="dynamic")
            p.add_argument(
                "--ticks", type=int, nargs="+", help="Cast-relative ticks, returned in requested order"
            )
            p.add_argument("--placement", help="WorldStudio placement.json for the correct initial structure")
            p.add_argument("--instance-id")
        else:
            p.add_argument(
                "--enforce", action="store_true", help="Return a nonzero exit on a failed or incomplete check"
            )
        if key == "export":
            p.add_argument("--out", "-o", required=True, help="New delivery directory")
        if key == "compare":
            p.add_argument(
                "readback", help="Cast readback or world-arena-review/1 paired with its cover.json"
            )
        if key == "timing":
            evidence = p.add_mutually_exclusive_group(required=True)
            evidence.add_argument("--readback", help="Dynamic blockstudio.arena-readback/1 cast")
            evidence.add_argument(
                "--snapshots",
                nargs="+",
                help="Frozen WorldStudio readback/index.json or GameBridge binding.json files from the same cast",
            )
            p.add_argument("--placement", help="Matching dynamic placement.json, required for --snapshots")
            p.add_argument(
                "--require-server",
                action="store_true",
                help="Do not confirm timing from offline or synthetic evidence",
            )
        if key in ("compare", "timing"):
            p.add_argument("--tolerance", type=float, default=0.0001, help="Maximum endpoint error in blocks")


def command(args, *, stdin):
    if args.action == "verify":
        result = verify_arena(args.folder)
    else:
        source = loads(stdin.read()) if args.case == "-" else args.case
        if args.action == "sample":
            return sample_arena(
                source, args.variant, args.ticks, placement=args.placement, instance_id=args.instance_id
            )
        if args.action == "export":
            result = export_arena(source, args.out)
        elif args.action == "timing":
            result = check_arena_timing(
                source,
                args.readback,
                placement=args.placement,
                snapshots=args.snapshots,
                tolerance=args.tolerance,
                require_server=args.require_server,
            )
        else:
            result = compare_arena(source, args.readback, tolerance=args.tolerance)
    if args.enforce and not result["passed"]:
        result.update(
            ok=False, error={"code": "arena_not_accepted", "message": "Review issues and evidence status."}
        )
    return result


def workspace_call(ws, tool, args):
    if tool == "verify_arena":
        return verify_arena(ws.safe(args["folder"]))
    require(("case" in args) != ("file" in args), "Provide exactly one inline case or case file", "arguments")
    source = ws.safe(args["file"]) if "file" in args else args["case"]
    if tool == "sample_arena":
        return sample_arena(
            source,
            args.get("variant", "dynamic"),
            args.get("ticks"),
            placement=ws.safe(args["placement"]) if "placement" in args else None,
            instance_id=args.get("instance_id"),
        )
    if tool == "export_arena":
        tag = args["tag"]
        require("/" not in tag and resource("arena:" + tag), "Use a single new output tag", "workspace_path")
        return export_arena(source, ws.safe(ws.out / "arena" / tag))
    if tool == "check_arena_timing":
        if "snapshots" in args:
            require(
                1 <= len(args["snapshots"]) <= 256 and all(isinstance(p, str) for p in args["snapshots"]),
                "Supply 1 to 256 local index paths",
                "arguments",
            )
        return check_arena_timing(
            source,
            ws.safe(args["readback"]) if "readback" in args else None,
            placement=ws.safe(args["placement"]) if "placement" in args else None,
            snapshots=[ws.safe(p) for p in args["snapshots"]] if "snapshots" in args else None,
            tolerance=args.get("tolerance", 0.0001),
            require_server=args.get("require_server", False),
        )
    return compare_arena(source, ws.safe(args["readback"]), tolerance=args.get("tolerance", 0.0001))
