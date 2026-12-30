"""Project CLI. Exports alone never run a build, a mod or a game client."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

from studio_common.jdk import find_jdk21

from .catalog import compare
from .examples import PRESETS, example
from .project import Project, save_bytes
from .validation import VERSION, decode, dump, read_json, require


def parse_state(spec):
    values = {}
    for entry in filter(None, spec.split(",")):
        name, sep, value = entry.partition("=")
        require(sep and name and value and name not in values, f"Invalid or duplicate state {entry}")
        values[name] = value
    return values


def edits(spec):
    if spec is None:
        return None
    if spec == "-":
        return decode(sys.stdin.buffer.read(16 * 1024 * 1024 + 1))
    if spec.startswith("@"):
        return read_json(spec[1:])
    return decode(spec)


def parser():
    cli = argparse.ArgumentParser(prog="propstudio", description="Author custom blocks for NeoForge 1.21.1")
    cli.add_argument("--version", action="version", version="%(prog)s " + VERSION)
    sub = cli.add_subparsers(dest="action", required=True)
    start = sub.add_parser("init", help="Create a new JSON source including editable example materials")
    start.add_argument("output", type=Path)
    start.add_argument("--namespace", default="workshop")
    start.add_argument("--preset", choices=PRESETS, default="chocolate")
    single = sub.add_parser(
        "extract", help="Write a portable, reverified block or family with its dependencies"
    )
    single.add_argument("source", type=Path)
    which = single.add_mutually_exclusive_group(required=True)
    which.add_argument("--block")
    which.add_argument("--family")
    single.add_argument("-o", "--output", type=Path, required=True)
    single.add_argument("--strict", action="store_true")
    single.add_argument("--dry-run", action="store_true")
    for action, description in (
        ("inspect", "List blocks, inspect one state or read a source field by dotted path"),
        ("probe", "Sample animated sockets, bounds and optional local rays without a game client"),
        ("patch", "Validate a batch of field updates, appends and removals. Dry run by default"),
        ("history", "List prior source snapshots"),
        ("restore", "Validate or restore one previous source revision"),
    ):
        cmd = sub.add_parser(action, help=description)
        cmd.add_argument("source", type=Path)
        if action in ("inspect", "probe"):
            cmd.add_argument("--block", required=action == "probe")
            cmd.add_argument("--state", default="", help="Comma-separated key=value pairs")
        if action == "inspect":
            cmd.add_argument("--path")
            cmd.add_argument("--limit", type=int, default=32)
            cmd.add_argument("--offset", type=int, default=0)
        if action == "probe":
            cmd.add_argument("--clip")
            cmd.add_argument(
                "--schedule", type=Path, help="Compiled mcstudio.schedule/1 for skill and world ticks"
            )
            cmd.add_argument("--event", help="Anchor event in the schedule")
            cmd.add_argument(
                "--offset", type=int, default=0, help="Action start relative to the anchor event"
            )
            cmd.add_argument(
                "--direction",
                choices=("open", "close"),
                default="open",
                help="Elapsed ticks from the closed pose (open) or the open pose (close)",
            )
            cmd.add_argument("--ticks", type=float, nargs="+")
            cmd.add_argument("--origin", type=float, nargs=3)
            cmd.add_argument("--ray", type=float, nargs=6, help="Start and end in local model pixels")
        if action == "patch":
            cmd.add_argument("--changes", help="Path-to-value JSON, @file or - for stdin")
            cmd.add_argument("--append", help="Path-to-item JSON, @file or - for stdin")
            cmd.add_argument("--remove", nargs="+", help="Paths to remove, in order")
        if action == "restore":
            cmd.add_argument("revision")
        if action in ("patch", "restore"):
            cmd.add_argument("--apply", action="store_true", help="Write the validated edit")
            cmd.add_argument("--expect", help="Source revision required for in-place changes")
            cmd.add_argument("-o", "--output", type=Path, help="Write a new JSON source instead")
            cmd.add_argument("--strict", action="store_true")
    bench = sub.add_parser(
        "bench", help="Measure a static/idle pair in a dedicated GameBridge benchmark session"
    )
    bench.add_argument("source", type=Path)
    bench.add_argument("--name", required=True)
    bench.add_argument("-o", "--output", type=Path, required=True)
    bench.add_argument("--static", default="static_drawer")
    bench.add_argument("--moving", default="walnut_drawer")
    bench.add_argument("--part", default="main")
    bench.add_argument(
        "--layout",
        choices=("open", "rooms"),
        default="open",
        help="Overview or four furnished floors with solid walls and ceilings",
    )
    bench.add_argument("--count", type=int, default=1000)
    bench.add_argument("--active", type=int, nargs="*", default=[1, 3, 100])
    bench.add_argument("--pairs", type=int, default=6)
    bench.add_argument("--warmup-ms", type=int, default=5000)
    bench.add_argument("--duration-ms", type=int, default=15000)
    bench.add_argument(
        "--require-target",
        action="store_true",
        help="Fail unless the upper paired 95%% estimate fits the 5%% frame-time budget for 1000 blocks",
    )
    bench.add_argument(
        "--fenced", action="store_true", help="Limit this test to two frames in flight on OpenGL 3.2+"
    )
    check = sub.add_parser("smoke", help="Exercise the workshop preset in a fresh GameBridge benchmark world")
    check.add_argument("source", type=Path)
    check.add_argument("--name", required=True)
    check.add_argument("-o", "--output", type=Path, required=True)
    check.add_argument("--phase", choices=("check", "save", "restore"), default="check")
    check.add_argument(
        "--timeline", action="store_true", help="Record a 64-event drawer timeline for this smoke run"
    )
    check.add_argument("--skip-reload", action="store_true", help="Skip the client resource reload check")
    for action, description in (
        ("preview", "Write a standalone HTML workbench (offline JSON download)"),
        ("edit", "Start the single-project editor on 127.0.0.1 with revision-checked saves"),
        ("render", "Render a PNG from the same workbench, using local Chromium"),
    ):
        page = sub.add_parser(action, help=description)
        page.add_argument("source", type=Path)
        page.add_argument("--block", help="Selected block ID")
        if action == "edit":
            page.add_argument("--port", type=int, default=0)
            page.add_argument("--no-open", action="store_true")
        else:
            page.add_argument("-o", "--output", type=Path, required=True)
        if action == "render":
            page.add_argument("--width", type=int, default=1280)
            page.add_argument("--height", type=int, default=900)
            page.add_argument(
                "--state", default="", help="Comma-separated properties, e.g. facing=north,lit=true"
            )
            page.add_argument("--tick", type=float, default=0)
            page.add_argument("--clip", help="Clip name for a multi-part animation")
            page.add_argument(
                "--layers", default="", help="Comma-separated model,collision,outline,regions,sockets"
            )
            page.add_argument("--editor", action="store_true", help="Include controls and structure panels")
    for action, help_text in (
        ("validate", "Check the project and inspect per-block state and runtime costs"),
        ("catalog", "Write a compatible BlockStudio catalog"),
        ("compare", "Check a live BlockStudio registry snapshot against this project"),
        (
            "bundle",
            "Write a portable source ZIP including the project, textures, catalog and generated files",
        ),
        ("export", "Generate a standalone mod, embeddable source set or resource tree"),
    ):
        command = sub.add_parser(action, help=help_text)
        command.add_argument("source", type=Path)
        command.add_argument("--strict", action="store_true", help="Treat authoring warnings as errors")
        if action in ("catalog", "export", "bundle"):
            command.add_argument("-o", "--output", type=Path, required=True)
        if action == "compare":
            command.add_argument("snapshot", type=Path)
        if action in ("export", "bundle"):
            command.add_argument(
                "--mode", default="standalone", choices=("standalone", "embedded", "resources")
            )
            command.add_argument("--package", help="Generated Java package")
        if action == "export":
            command.add_argument(
                "--timeline",
                action="store_true",
                help="Development only. Include a GameBridge position watch without replacing host hooks",
            )
            command.add_argument(
                "--lab",
                action="store_true",
                help="Include GameBridge development probes in a separate standalone lab build",
            )
            command.add_argument(
                "--patch-out",
                type=Path,
                help="With --update --dry-run, save a text diff from disk to newly generated files outside the export tree",
            )
            command.add_argument(
                "--dry-run", action="store_true", help="List ID and file differences without writing"
            )
            command.add_argument(
                "--update", action="store_true", help="Update unmodified managed files in place"
            )
            command.add_argument(
                "--allow-breaking",
                action="store_true",
                help="Allow removing IDs or changing property domains",
            )
            command.add_argument(
                "--build",
                action="store_true",
                help="Run the emitted Gradle wrapper in a trusted standalone output",
            )
            command.add_argument("--offline", action="store_true", help="Use only cached Gradle dependencies")
    return cli


def build(folder, *, offline=False):
    home = find_jdk21()
    require(home, "Set JDK21_HOME or JAVA_HOME to a Java 21 installation")
    root = Path(folder).resolve()
    args = ["build", "--console=plain"]
    if offline:
        args.append("--offline")
    command = (["cmd.exe", "/d", "/c", "gradlew.bat"] if os.name == "nt" else ["./gradlew"]) + args
    env = {**os.environ, "JAVA_HOME": str(home), "PATH": str(home / "bin") + os.pathsep + os.environ["PATH"]}
    run = subprocess.run(command, env=env, cwd=root, stdout=sys.stderr)
    require(run.returncode == 0, f"Gradle build failed (exit {run.returncode}) in {root}")
    return sorted(str(p) for p in (root / "build/libs").glob("*.jar"))


def run(args):
    if args.action == "init":
        item = example(args.preset, args.namespace)
        path = item.save(args.output)
        return {
            "ok": True,
            "path": str(path),
            "revision": item.revision,
            "blocks": len(item.compile().blocks),
        }
    project = Project.read(args.source)
    if args.action == "extract":
        return project.extract(
            args.output, block=args.block, family=args.family, strict=args.strict, dry_run=args.dry_run
        )
    if args.action == "inspect":
        return project.inspect(
            args.block,
            path=args.path,
            state=parse_state(args.state) or None,
            limit=args.limit,
            offset=args.offset,
        )
    if args.action == "probe":
        return project.probe(
            args.block,
            state=parse_state(args.state),
            clip=args.clip,
            direction=args.direction,
            schedule=read_json(args.schedule) if args.schedule else None,
            event=args.event,
            offset=args.offset,
            ticks=args.ticks,
            origin=args.origin,
            ray=[args.ray[:3], args.ray[3:]] if args.ray else None,
        )
    if args.action == "history":
        return project.history()
    if args.action in ("patch", "restore"):
        opts = dict(expect=args.expect, dry_run=not args.apply, output=args.output, strict=args.strict)
        if args.action == "restore":
            return project.restore(args.revision, **opts)
        require(not (args.changes == args.append == "-"), "Use stdin once per request")
        return project.patch(edits(args.changes), append=edits(args.append), remove=args.remove, **opts)
    if args.action == "smoke":
        from .smoke import smoke

        return smoke(
            project.compile(),
            args.name,
            args.output,
            phase=args.phase,
            reload=not args.skip_reload,
            timeline=args.timeline,
        )
    if args.action == "bench":
        from .benchmark import bench

        return bench(
            project.compile(),
            args.name,
            args.output,
            static=args.static,
            moving=args.moving,
            part=args.part,
            layout=args.layout,
            count=args.count,
            active=args.active,
            pairs=args.pairs,
            warmup=args.warmup_ms,
            duration=args.duration_ms,
            fenced=args.fenced,
            require_target=args.require_target,
        )
    if args.action in ("preview", "edit", "render"):
        from .editor import preview, render, serve

        if args.action == "preview":
            return preview(project, args.output, args.block)
        if args.action == "edit":
            serve(args.source, selected=args.block, port=args.port, open_browser=not args.no_open)
            return {"ok": True, "stopped": True}
        states = parse_state(args.state)
        return render(
            project,
            args.output,
            args.block,
            width=args.width,
            height=args.height,
            tick=args.tick,
            clip=args.clip,
            state=states,
            layers=args.layers.split(",") if args.layers else None,
            editor=args.editor,
        )
    if args.action == "export":
        require(
            not args.build or args.mode == "standalone" and not args.dry_run,
            "--build requires a standalone export",
        )
        require(not args.offline or args.build, "Use --offline with --build")
        result = project.export(
            args.output,
            package=args.package,
            mode=args.mode,
            strict=args.strict,
            dry_run=args.dry_run,
            update=args.update,
            allow_breaking=args.allow_breaking,
            lab=args.lab,
            timeline=args.timeline,
            patch_out=args.patch_out,
        )
        if args.build:
            result["jars"] = build(args.output, offline=args.offline)
        return result
    pack = project.compile(strict=args.strict)
    if args.action == "bundle":
        from .export import bundle

        return bundle(pack, args.output, mode=args.mode, package=args.package)
    if args.action == "validate":
        return pack.report()
    if args.action == "catalog":
        data = pack.catalog()
        path = save_bytes(args.output, dump(data.as_dict()))
        return {"ok": True, "path": str(path), "stats": data.stats()}
    if args.action == "compare":
        return compare(pack.catalog(), args.snapshot)
    raise ValueError(f"Unknown operation {args.action}")


def main(argv=None):
    try:
        result = run(parser().parse_args(argv))
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result["ok"] else 1
    except (ValueError, OSError, RuntimeError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2
