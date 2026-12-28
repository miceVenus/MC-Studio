"""Agent adapters for mixed navigation and explicit GameBridge verification."""

from .common import StudioError, integer, load, loads, require
from .config import profile
from .journey import audit_journey
from .journey_bridge import follow_route, verify_run
from .route_cli import open_map


def commands(sub, setup):
    p = sub("journey", "Search mixed movement routes and review approach views. See manual.journey")
    p.add_argument("scene")
    p.add_argument("suite", help="Route specification JSON or - for stdin")
    p.add_argument("--markers")
    p.add_argument("--out", "-o", help="New directory for evidence and passive route plan")
    p.add_argument("--offset", type=int, default=0)
    p.add_argument("--limit", type=int, default=16)
    p.add_argument("--full", action="store_true")
    p.add_argument("--enforce", action="store_true")
    setup(p, validate=True, assets=True)
    p = sub("journey-run", "Preflight an existing GameBridge session. Only --execute enables real inputs")
    p.add_argument("plan")
    p.add_argument("--name", required=True, help="Prepared GameBridge lab session name")
    p.add_argument(
        "--offset", type=int, nargs=3, default=(0, 0, 0), help="Translation from map WORLD coordinates"
    )
    p.add_argument("--execute", action="store_true")
    p.add_argument("--tolerance", type=float, default=0.68)
    p.add_argument("--attempts", type=int, default=16)
    p.add_argument("--max-inputs", type=int, default=1000)
    p.add_argument("--photo", type=int, action="append", help="Checkpoint index. Repeatable")
    p.add_argument("-o", "--out", help="New receipt JSON file, required for execution")
    p = sub("journey-check", "Check a run receipt against the original plan offline")
    p.add_argument("plan")
    p.add_argument("receipt")


def summary(report, *, limit=16, offset=0):
    limit = integer(limit, 1, 256)
    offset = integer(offset, 0)
    result = {
        k: v
        for k, v in report.items()
        if k not in ("nodes", "guidance", "legs", "approximate_collisions", "examples")
    }
    result.update(
        nodes=report["nodes"][offset : offset + limit],
        node_count=len(report["nodes"]),
        offset=offset,
        legs=report["legs"][:limit],
        leg_count=len(report["legs"]),
        approximate_count=len(report["approximate_collisions"]),
        examples=report["examples"][:limit],
    )
    if "guidance" in report:
        guide = report["guidance"]
        result["guidance"] = {
            **{k: guide[k] for k in ("texture_mode", "texture_hint", "fallback_examples") if k in guide},
            "passed": guide["passed"],
            "failures": guide["failures"][:limit],
            "warnings": guide["warnings"][:limit],
            "frames": len(guide["frames"]),
            "selected": guide["selected"],
            "landmarks": dict(list(guide["landmarks"].items())[:limit]),
        }
    return result


def command(args, *, stdin):
    if args.command == "journey-check":
        return verify_run(args.plan, args.receipt)
    if args.command == "journey-run":
        require(not args.execute or args.out, "--execute needs -o receipt.json", "usage")
        try:
            from gamebridge.client import Bridge
        except ImportError as exc:
            raise StudioError(
                "gamebridge", "Install the local GameBridge Python package or add its root to PYTHONPATH"
            ) from exc
        try:
            result = follow_route(
                Bridge(args.name),
                args.plan,
                execute=args.execute,
                offset=args.offset,
                tolerance=args.tolerance,
                attempts=args.attempts,
                max_inputs=args.max_inputs,
                photos=args.photo or (),
                output=args.out,
            )
        except RuntimeError as exc:
            raise StudioError("gamebridge", str(exc)) from exc
        if not args.execute:
            return result
        brief = {k: v for k, v in result.items() if k not in ("checkpoints", "pulses")}
        brief.update(count=len(result["checkpoints"]), file=args.out)
        if not result["passed"]:
            brief.update(ok=False, error=result["failure"])
        return brief
    integer(args.limit, 1, 256)
    integer(args.offset, 0)
    spec = loads(stdin.read()) if args.suite == "-" else load(args.suite)
    catalog, assets = profile(args.profile, catalog=args.catalog, assets=args.assets or ())
    scene = open_map(args.scene, markers=args.markers, catalog=catalog, strict=args.strict)
    report = audit_journey(scene, spec, assets=assets, output=args.out)
    result = report if args.full else summary(report, limit=args.limit, offset=args.offset)
    if args.enforce and not report["passed"]:
        return {
            **result,
            "ok": False,
            "error": {"code": "journey_failed", "message": report.get("reason", "Guidance checks failed")},
        }
    return result
