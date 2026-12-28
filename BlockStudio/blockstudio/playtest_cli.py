"""JSON adapters for the playtest controller and its read-only tools."""

from pathlib import Path

from .common import StudioError, keys, load, loads, require
from .playtest_bridge import playtest, playtest_suite
from .playtest_review import check_playtest, compare_playtests
from .route_cli import open_map


def commands(sub):
    for cmd in ("playtest", "playtest-suite"):
        p = sub(
            cmd, "Preflight prepared GameBridge sessions. Only --execute drives players. See manual.playtest"
        )
        if cmd == "playtest":
            p.add_argument("plan", help="gamebridge.json from journey")
            p.add_argument("case", help="Acceptance policy JSON or - for stdin")
            p.add_argument("--name", required=True, help="Existing dedicated GameBridge session")
            p.add_argument("--offset", type=int, nargs=3, default=(0, 0, 0))
            p.add_argument(
                "--scene", help="Matching source for visibility, nearby nodes and interactive 3D trace"
            )
            p.add_argument("--markers")
            p.add_argument("--baseline", help="Earlier run.json or run directory")
            p.add_argument("--max-extra-ticks", type=int)
        else:
            p.add_argument("suite", help="JSON cases with distinct prepared sessions")
        p.add_argument("--execute", action="store_true")
        p.add_argument("-o", "--out", help="New evidence directory, required with --execute")
        p.add_argument(
            "--enforce",
            action="store_true",
            help="Exit with error for missing evidence, failure or regression",
        )
    p = sub("playtest-check", "Replay a playtest receipt offline. Does not control the game")
    p.add_argument("plan")
    p.add_argument("receipt")
    p.add_argument("--scene")
    p.add_argument("--markers")
    p.add_argument("--enforce", action="store_true")
    p = sub("playtest-compare", "Compare two playtest runs under identical acceptance rules")
    p.add_argument("before")
    p.add_argument("after")
    p.add_argument("--max-extra-ticks", type=int)
    p.add_argument("--enforce", action="store_true")


def _bridge(name):
    try:
        from gamebridge.client import Bridge

        return Bridge(name)
    except (ImportError, RuntimeError) as exc:
        raise StudioError("gamebridge", str(exc)) from exc


def _suite(path):
    doc = load(path)
    keys(doc, "cases", "cases")
    base = Path(path).resolve().parent
    entries = []
    for entry in doc["cases"]:
        keys(entry, "name plan case scene markers offset baseline max_extra_ticks", "name plan case")
        spec = entry["case"]
        item = {
            "bridge": _bridge(entry["name"]),
            "plan": base / entry["plan"],
            "spec": base / spec if isinstance(spec, str) else spec,
        }
        if "scene" in entry:
            item["scene"] = open_map(
                base / entry["scene"], markers=base / entry["markers"] if "markers" in entry else None
            )
        if "baseline" in entry:
            item["baseline"] = base / entry["baseline"]
        item.update({k: entry[k] for k in ("offset", "max_extra_ticks") if k in entry})
        entries.append(item)
    return entries


def command(args, *, stdin):
    cmd = args.command
    if cmd in ("playtest", "playtest-suite"):
        require(args.out or not args.execute, "--execute requires a new evidence directory", "usage")
    scene = None
    if getattr(args, "scene", None):
        scene = open_map(args.scene, markers=args.markers)
    if cmd == "playtest-check":
        result = check_playtest(args.plan, args.receipt, scene=scene)
        ok = result["passed"] and not (result["regression"] or {}).get("regressed")
    elif cmd == "playtest-compare":
        result = compare_playtests(args.before, args.after, max_extra_ticks=args.max_extra_ticks)
        ok = not result["regressed"] and result["after"]["outcome"] == "passed"
    elif cmd == "playtest-suite":
        result = playtest_suite(_suite(args.suite), execute=args.execute, output=args.out)
        ok = result["passed"] if args.execute else result["ready"]
    else:
        spec = loads(stdin.read()) if args.case == "-" else load(args.case)
        report = playtest(
            _bridge(args.name),
            args.plan,
            spec,
            offset=args.offset,
            scene=scene,
            execute=args.execute,
            output=args.out,
            baseline=args.baseline,
            max_extra_ticks=args.max_extra_ticks,
        )
        result = {k: v for k, v in report.items() if k not in ("trace", "inputs")}
        if args.execute:
            result["output"] = str(args.out)
            warnings = Path(args.out) / "review-errors.json"
            if warnings.is_file():
                result["review_errors"] = load(warnings)
            if args.baseline:
                result["comparison"] = load(Path(args.out) / "comparison.json")
            ok = result["passed"] and not result.get("comparison", {}).get("regressed")
        else:
            ok = result["ready"]
    if args.enforce and not ok:
        result.update(
            ok=False,
            error={
                "code": "playtest_failed",
                "message": "Playtest not accepted. Inspect evidence and comparison.",
            },
        )
    return result
