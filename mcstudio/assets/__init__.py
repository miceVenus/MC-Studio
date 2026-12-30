"""Optional workspace imports. The native Studios do not import this package."""

from pathlib import Path

from . import plan, store
from .paths import Problem, directory, issue, local


def parser(subparsers):
    assets = subparsers.add_parser("assets", help="Preflight, add and track a local Atlas delivery")
    commands = assets.add_subparsers(dest="assets_command", required=True)
    ingest = commands.add_parser(
        "import", allow_abbrev=False, help="Preview a batch. Add new files only with --apply --expect PLAN_ID"
    )
    ingest.add_argument("--from", dest="source", type=Path, help="Unpacked read-only atlas.lock/1 directory")
    ingest.add_argument(
        "--catalog", type=Path, help="Target block registry JSON (default: ROOT/.mcstudio/catalog.json)"
    )
    ingest.add_argument(
        "--apply", action="store_true", help="Add new files if the confirmed plan is still current"
    )
    ingest.add_argument("--expect", metavar="PLAN_ID", help="Exact planId returned by a read-only preflight")
    commands.add_parser("status", help="Read saved provenance and local changes without the source directory")


def _apply(root, source, catalog, expected):
    with store.writer(root) as lock:
        try:
            pending = plan.preflight(root, source, catalog)
        except (ValueError, OSError, RecursionError) as exc:
            raise Problem("stale_plan", "Cannot revalidate inputs. Preview again.", cause=issue(exc)) from exc
        report = pending.report
        if report["planId"] != expected:
            return {
                **report,
                "ok": False,
                "canApply": False,
                "error": {"code": "stale_plan", "message": "Inputs or workspace changed. Preview again."},
            }
        if not report["canApply"]:
            return report
        if pending.additions:
            report["batchId"] = store.publish(root, lock, pending.manifest, pending.additions, expected)
        report.update(
            applied=True, imported=len(pending.additions), skipped=report["summary"].get("unchanged", 0)
        )
        return report


def run(args):
    try:
        if not args.root:
            raise Problem("root_required", "Use mcstudio --root WORKSPACE assets ...")
        root = directory(args.root)
        if local(root, store.LOCK).exists():
            raise Problem("import_busy", "Another import is active or needs recovery")
        if args.assets_command == "status":
            return plan.status(root)
        if not args.source:
            raise Problem("source_required", "Use --from with an unpacked delivery directory")
        if args.apply != (args.expect is not None):
            raise Problem("confirmation_required", "Use --apply and --expect PLAN_ID together")
        source = directory(args.source)
        plan.check_roots(root, source)
        if args.apply:
            return _apply(root, source, args.catalog, args.expect)
        return plan.preflight(root, source, args.catalog).report
    except (OSError, ValueError, RecursionError) as exc:
        return {
            "ok": False,
            "canApply": False,
            "planId": None,
            "applied": False,
            "items": [],
            "summary": {},
            "error": issue(exc, "io_error"),
        }
