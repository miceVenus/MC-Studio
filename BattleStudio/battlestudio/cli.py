"""Command entry points. Machine-readable stdout, progress and Gradle on stderr."""

from __future__ import annotations

import argparse
import json
import os
import sys
import uuid
from pathlib import Path

from . import runner, spec

HERE = Path(os.environ.get("BATTLESTUDIO_HOME", Path(__file__).resolve().parents[1])).resolve()
DEFAULT = HERE / "scenarios" / "crystal_crab.json"


def options(p):
    p.add_argument("suite", nargs="?", default=DEFAULT, type=Path)
    p.add_argument("--name", help="GameBridge session")
    p.add_argument("--out", type=Path)
    p.add_argument("--only", action="append", metavar="CASE")
    p.add_argument(
        "--record",
        action="append",
        metavar="CASE",
        help="Capture one frame per tick and encode a silent MP4",
    )
    p.add_argument("--repeat", type=int, default=1)


def launch(p):
    p.add_argument("--seed", type=int, default=771)
    p.add_argument("--size", default="1280x720")
    p.add_argument("--no-build", action="store_true")
    p.add_argument(
        "--online",
        action="store_true",
        help="Allow Gradle to retrieve missing dependencies",
    )
    p.add_argument("--visible", action="store_true")
    p.add_argument(
        "--mod",
        action="append",
        type=Path,
        default=[],
        help="Extra locally supplied test runtime, e.g. a matching VFX plugin",
    )


def demo(args):
    if args.command == "demo" and "barrage" in spec.expand(args.suite):
        raise ValueError(
            "Use barrage regress for offline casts or barrage vanilla for a fresh geometry probe"
        )
    runner.toolkit()
    from gamebridge import launcher

    name = args.name or "battle-" + uuid.uuid4().hex[:10]
    entities = launcher.root().parent / "EntityStudio/runtime"
    if not (entities / "build.gradle").is_file():
        raise ValueError(
            "The bundled JSON demo and restart test need EntityStudio next to GameBridge. A YAML demo only needs GameBridge."
        )
    if not args.no_build:
        import os

        os.environ["ENTITYSTUDIO_PYTHON"] = sys.executable
        launcher.build(offline=not args.online)
        launcher.build(entities, offline=not args.online)
    print(f"Starting clean NeoForge client {name}", file=sys.stderr, flush=True)
    size = tuple(map(int, args.size.split("x")))
    if len(size) != 2:
        raise ValueError("Use WIDTHxHEIGHT")
    launcher.create(
        name,
        mods=[launcher.jar(entities), *args.mod],
        seed=args.seed,
        size=size,
        visible=args.visible,
        wait=False,
    )
    try:
        launcher.Bridge(name).wait_ready(300)
        if args.command == "demo":
            result = runner.execute(
                args.suite,
                name,
                only=args.only,
                repeat=args.repeat,
                output=args.out,
                record=args.record,
            )
        else:
            from .restart import exercise

            result = exercise(name, args.out or HERE / "out", args.visible, after_hit=args.after_hit)
        return result
    finally:
        guest = launcher.Bridge(name)
        if launcher.alive(guest.meta["pid"]):
            guest.stop()


def run(argv=None):
    p = argparse.ArgumentParser(
        prog="battlestudio", description="Run regression scenarios against GameBridge"
    )
    commands = p.add_subparsers(dest="command", required=True)
    build_bot = commands.add_parser("build-bot", help="Build the BattleStudio test plugin")
    build_bot.add_argument("--online", action="store_true", help="Allow Gradle dependency downloads")
    check = commands.add_parser("check", help="Validate and expand a suite without starting the game")
    check.add_argument("suite", nargs="?", default=DEFAULT, type=Path)
    check.add_argument("--expand", action="store_true")
    run = commands.add_parser(
        "run",
        help="Use an isolated lab. YAML only resets terrain on explicit arena steps.",
    )
    options(run)
    run.add_argument(
        "--keep",
        action="store_true",
        help="Keep the last case in the arena after success",
    )
    session = commands.add_parser("demo", help="Build, launch one client, run cases and close it")
    options(session)
    launch(session)
    review = commands.add_parser("report", help="Regenerate an offline report from an existing run")
    review.add_argument("folder", type=Path)
    audit = commands.add_parser(
        "audit",
        help="Verify stored evidence offline, optionally compare deterministic game and presentation results",
    )
    audit.add_argument("folder", type=Path)
    audit.add_argument("--compare", type=Path)
    for op in ("replay-check", "replay"):
        sub = commands.add_parser(op, help="Compare the sealed inputs before any new simulation")
        sub.add_argument("folder", type=Path)
        sub.add_argument("--name", default="lab" if op == "replay" else None)
        sub.add_argument(
            "--current",
            type=Path,
            help="Also compare this source suite and its local fixtures",
        )
        if op == "replay":
            sub.add_argument("--out", type=Path, default=HERE / "out")
    reopen = commands.add_parser(
        "restart-test",
        help="Verify actual world save and process restart during a cast",
    )
    reopen.add_argument(
        "--after-hit",
        action="store_true",
        help="Save a tidal_crush between damage and knockback",
    )
    launch(reopen)
    reopen.add_argument("--name")
    reopen.add_argument("--out", type=Path)
    from . import barrage_cli, damage, trials

    barrage_cli.register(commands)
    damage.register(commands)
    trials.register(commands)
    args = p.parse_args(argv)
    if args.command == "barrage":
        return barrage_cli.run(args)
    if args.command in ("audit", "report", "replay-check", "replay"):
        from .barrage_run import is_run, reopen

        if is_run(args.folder):
            return reopen(args)
    if args.command == "build-bot":
        from .combat import build

        return {"ok": True, "jar": str(build(args.online))}
    if args.command == "damage":
        return damage.run(args)
    if args.command == "trials":
        return trials.run(args)
    from . import dungeon

    if args.command in ("run", "check", "demo") and args.suite.suffix.lower() in (
        ".yaml",
        ".yml",
    ):
        plan = dungeon.load(args.suite)
        if args.command == "check":
            return dungeon.check(plan, args.expand)
        if args.only or args.record or args.repeat != 1 or getattr(args, "keep", False):
            raise ValueError(
                "YAML experiments use explicit screenshot, reset and reload steps. Run a separate plan for each case."
            )
        if args.command == "demo":
            return dungeon.demo(args, plan)
        return dungeon.run(runner.toolkit()(args.name or "lab", timeout=90), plan, args.out)
    if (
        args.command in ("report", "audit", "replay-check", "replay")
        and (args.folder / "hashes.json").exists()
        and (args.folder / "plan.json").exists()
    ):
        if args.command == "report":
            return dungeon.report(args.folder)
        if args.command == "audit":
            return dungeon.audit(args.folder, args.compare)
        bridge = runner.toolkit()(args.name, timeout=90) if args.name else None
        status, plan = dungeon.replay_check(args.folder, args.current, bridge)
        if args.command == "replay-check" or not status["ok"]:
            return status
        return dungeon.run(bridge, plan, args.out)
    if args.command == "audit":
        from .audit import review as verify

        return verify(args.folder, args.compare)
    if args.command in ("replay-check", "replay"):
        from .replay import check as check_replay

        bridge = runner.toolkit()(args.name) if args.name else None
        report = check_replay(args.folder, client=bridge, current=args.current)
        if args.command == "replay-check" or not report["ok"]:
            return report
        return runner.execute(
            report["suite"],
            args.name,
            client=bridge,
            only=report["selection"],
            output=args.out,
            repeat=report["repeat"],
            record=report["record"],
        )
    if args.command == "check":
        suite = spec.expand(args.suite)
        return {
            "ok": True,
            "suite": suite if args.expand else suite["id"],
            "cases": [c["id"] for c in suite["cases"]],
            "assertions": sum(len(c["expect"]) for c in suite["cases"]),
        }
    if args.command == "run":
        return runner.execute(
            args.suite,
            args.name or "lab",
            only=args.only,
            output=args.out,
            repeat=args.repeat,
            record=args.record,
            keep=args.keep,
        )
    if args.command == "report":
        from .report import report

        folder = args.folder.resolve()
        data = spec.load(folder / "results.json")
        for c in data["cases"]:
            spec.label(c["folder"])
            for f in c["frames"]:
                spec.local(folder / c["folder"], f["file"])
        return {"ok": True, "report": str(report(folder, data))}
    return demo(args)


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    try:
        result = run()
        print(json.dumps(result, ensure_ascii=False, allow_nan=False))
        return 0 if result["ok"] else 1
    except Exception as err:  # noqa: BLE001 - translate failures at the JSON command boundary
        print(
            json.dumps(
                {
                    "ok": False,
                    "error": f"{type(err).__name__}: {err}",
                    **({"details": err.details} if hasattr(err, "details") else {}),
                },
                ensure_ascii=False,
            )
        )
        return 2
