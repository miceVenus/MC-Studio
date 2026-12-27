"""Separate command surface for the opt-in game sandbox."""

from __future__ import annotations

from pathlib import Path

from .common import load, loads, require, save
from .compiler import compile_scene
from .config import profile, read_scene
from .live import Session, start


def commands(p, java, setup):
    actions = p.add_subparsers(dest="action", required=True)
    for key, desc in (
        ("start", "Launch an isolated GameTest server or a new local development client"),
        ("status", "Query the running session"),
        ("push", "Place a scene, or only the cells changed since --base"),
        ("audit", "Read back placed cells, block entities, collisions and light in batches"),
        ("read", "Read up to 4096 world positions with collision and lighting"),
        ("pull", "Import a bounded world region as a new scene"),
        ("camera", "Teleport the sandbox camera using world-space eye and target coordinates"),
        ("screenshot", "Capture a real frame from a running Minecraft development client"),
        ("advance", "Wait for the running game to advance ticks"),
        ("stop", "Close the current sandbox session"),
    ):
        cmd = actions.add_parser(key, help=desc)
        cmd.add_argument("session", help="Private sandbox directory")
        if key == "start":
            java(cmd)
            cmd.add_argument(
                "--client-index", help="Local launcher assets/indexes/<version>.json to enable the client"
            )
            cmd.add_argument(
                "--show", action="store_true", help="Show the development client for interactive edits"
            )
            cmd.add_argument("--timeout", type=int, default=240)
        elif key in ("push", "audit"):
            cmd.add_argument("scene")
            if key == "push":
                cmd.add_argument("--base", help="Previously placed source for a delta update")
            else:
                cmd.add_argument("--limit", type=int, default=16)
                cmd.add_argument("-o", "--out")
            cmd.add_argument(
                "--at", type=int, nargs=3, help="World placement origin, defaults to the scene origin"
            )
            cmd.add_argument("--region", type=int, nargs=6, help="Limit update to this inclusive local box")
            setup(cmd, validate=True)
        elif key == "read":
            group = cmd.add_mutually_exclusive_group(required=True)
            group.add_argument("--at", action="append", type=int, nargs=3)
            group.add_argument("--points", help="JSON array or - for stdin")
        elif key == "pull":
            cmd.add_argument("--region", nargs=6, type=int, required=True)
            cmd.add_argument("--id", required=True)
            cmd.add_argument("--air", action="store_true", help="Keep explicit air cells")
            cmd.add_argument("-o", "--out", required=True)
        elif key == "camera":
            cmd.add_argument("--eye", nargs=3, type=float, required=True)
            cmd.add_argument("--target", nargs=3, type=float, required=True)
            cmd.add_argument("--time", type=int)
            cmd.add_argument(
                "--creative", action="store_true", help="Enable block editing for the test player"
            )
        elif key == "screenshot":
            cmd.add_argument("--delay", type=int, default=40, help="Game ticks before capture")
            cmd.add_argument("-o", "--out", required=True)
        elif key == "advance":
            cmd.add_argument("ticks", type=int)


def command(args, java, *, stdin):
    action = args.action
    if action == "start":
        return start(
            args.session, client_index=args.client_index, show=args.show, timeout=args.timeout, **java(args)
        )
    session = Session(args.session)
    if action in ("push", "audit"):
        catalog, _ = profile(args.profile, catalog=args.catalog)
        if not catalog.blocks and (session.root / "live.json").is_file():
            catalog, _ = profile(catalog=session.root / "live.json")

        def compile_file(file):
            return compile_scene(read_scene(file, stdin=stdin), catalog=catalog, strict=args.strict)

        if action == "audit":
            report = session.audit(compile_file(args.scene), at=args.at, region=args.region, limit=args.limit)
            if args.out:
                save(args.out, report)
            return report
        return session.push(
            compile_file(args.scene),
            base=compile_file(args.base) if args.base else None,
            at=args.at,
            region=args.region,
        )
    if action == "read":
        if args.points:
            return session.read(loads(stdin.read()) if args.points == "-" else load(args.points))
        return session.read(args.at)
    if action == "pull":
        require(not Path(args.out).exists(), "Destination exists", "output_conflict", path=args.out)
        doc = session.pull(args.region, args.id, air=args.air)
        summary = compile_scene(doc).summary()
        save(args.out, doc)
        return {**summary, "scene": args.out}
    if action == "camera":
        return session.camera(args.eye, args.target, daytime=args.time, creative=args.creative)
    if action == "screenshot":
        return session.screenshot(args.out, delay=args.delay)
    if action == "advance":
        return session.request(action, ticks=args.ticks)
    return session.request(action)
