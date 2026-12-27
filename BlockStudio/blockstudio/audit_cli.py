"""Shared JSON and paging adapters for map diagnostics, route matrices and template inventories."""

from .common import integer, load, loads, require
from .config import profile
from .integrity import audit_integrity
from .route_cli import open_map
from .states import audit_states
from .structure import inspect_structure

SECTIONS = ("blocks", "connections", "templates", "pools", "unresolved")


def commands(sub, setup):
    for key, help_text in (
        ("integrity", "Scan all map columns for floating groups, attachments and clearance problems"),
        ("states", "Audit routes in named layer and block configurations"),
        (
            "structure",
            "Trace a worldgen structure ID to raw templates, candidate links and interactive blocks",
        ),
    ):
        p = sub(key, help_text)
        if key == "structure":
            p.add_argument("structure", help="Structure ID or data/.../worldgen/structure/...json entry")
            p.add_argument(
                "packs", nargs="+", help="JAR, ZIP or pack directories, later packs override earlier ones"
            )
            p.add_argument("--rules", help="Interaction rules JSON, or - for stdin")
            p.add_argument("--kind", help="Filter the blocks page by interaction type")
            p.add_argument("--section", choices=SECTIONS, default="blocks")
        else:
            p.add_argument("scene", help="Scene, level, structure NBT or packed map")
            p.add_argument(
                "suite",
                nargs="?" if key == "integrity" else None,
                help="Check specification JSON or - for stdin",
            )
            p.add_argument("--markers", help="World-coordinate marker file for packed maps")
            setup(p, validate=True)
        p.add_argument("--out", "-o", help="New output directory for the full report and applicable views")
        p.add_argument("--limit", type=int, default=16, help="Page size (1–256)")
        p.add_argument("--offset", type=int, default=0)
        p.add_argument("--full", action="store_true", help="Return the full report, including paths")
        p.add_argument(
            "--enforce", action="store_true", help="Exit 2 on failed checks or incomplete template inventory"
        )


def summary(report, *, limit=16, offset=0, section="blocks", kind=None):
    limit = integer(limit, 1, 256)
    offset = integer(offset, 0)
    if "issues" in report:
        field = "issues"
        rows = report[field]
        result = {k: v for k, v in report.items() if k not in ("issues", "request")}
    elif "states" in report:
        field = "routes"
        result = {k: v for k, v in report.items() if k != "states"}
        rows = []
        result["states"] = []
        for state in report["states"]:
            result["states"].append(
                {k: state[k] for k in ("id", "compare_to", "passed", "failures", "patches", "skipped")}
            )
            for r in state["routes"]:
                row = {k: v for k, v in r.items() if k not in ("path", "binding", "policy", "change")}
                row["state"] = state["id"]
                if "change" in r:
                    row["change"] = {k: v for k, v in r["change"].items() if k != "before_path"}
                rows.append(row)
    else:
        require(
            section in SECTIONS and (not kind or section == "blocks"),
            "Use kind only with the blocks section",
            "usage",
        )
        field = section
        result = {k: v for k, v in report.items() if k not in (*SECTIONS, "by_block")}
        result["totals"] = {k: len(report[k]) for k in SECTIONS}
        result["unresolved_examples"] = report["unresolved"][:3]
        rows = report[field]
        if kind:
            rows = [r for r in rows if kind in r["kinds"]]
    return {
        **result,
        field: rows[offset : offset + limit],
        "page": {"section": field, "offset": offset, "total": len(rows), "limit": limit},
    }


def command(args, *, stdin):
    suite = args.rules if args.command == "structure" else args.suite
    spec = loads(stdin.read()) if suite == "-" else load(suite) if suite else {}
    integer(args.limit, 1, 256)
    integer(args.offset, 0)
    opts = {}
    if args.command == "structure":
        require(not args.kind or args.section == "blocks", "Use kind with the blocks section", "usage")
        require(
            not args.full or (not args.kind and args.section == "blocks"),
            "Use --full without filters",
            "usage",
        )
        report = inspect_structure(args.packs, args.structure, spec, output=args.out)
        opts = {"section": args.section, "kind": args.kind}
        passed = report["inventory_complete"]
    else:
        catalog, _ = profile(args.profile, catalog=args.catalog)
        scene = open_map(args.scene, markers=args.markers, catalog=catalog, strict=args.strict)
        if args.command == "states":
            report = audit_states(scene, spec, output=args.out, strict=args.strict)
        else:
            report = audit_integrity(scene, spec, output=args.out)
        passed = report["passed"]
    result = report if args.full else summary(report, limit=args.limit, offset=args.offset, **opts)
    if args.enforce and not passed:
        return {
            **result,
            "ok": False,
            "error": {
                "code": args.command + "_failed",
                "message": "Check failures or unresolved resources. Inspect the report for details.",
            },
        }
    return result
