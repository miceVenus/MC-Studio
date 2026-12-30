"""Single console entry point with transparent forwarding of native CLI arguments."""

import argparse
import json
import os
import shutil
import sys
from importlib import import_module
from importlib.util import find_spec
from pathlib import Path

from . import __version__
from .workspace import ASSETS, MODULES, SEEDS, configure, create


def inventory():
    return {
        "version": __version__,
        "modules": [
            {"command": key, "name": item[0], "description": item[3]} for key, item in MODULES.items()
        ],
    }


def doctor(*, check_browser=False):
    from .diagnostics import environment

    try:
        from MusicStudio.engine import find_muser
    except ModuleNotFoundError as exc:
        if exc.name not in {"MusicStudio", "MusicStudio.engine"}:
            raise
        muser = False
    else:
        muser = find_muser() is not None

    configure()
    modules = {key: find_spec(item[1].split(".")[0]) is not None for key, item in MODULES.items()}
    deps = {name: find_spec(name) is not None for name in ("PIL", "yaml", "playwright", "imageio_ffmpeg")}
    assets = all((ASSETS / name).is_file() for name in (*SEEDS, "examples/reef.json"))
    template = ASSETS / "EntityStudio/runtime"
    runtime = all(
        (template / name).is_file()
        for name in (
            "src/main/resources/META-INF/neoforge.mods.toml",
            "src/main/java/dev/entitystudio/StudioMob.java",
            "gradle/wrapper/gradle-wrapper.jar",
        )
    )
    env = environment(ASSETS, check_browser=check_browser)
    return {
        "version": __version__,
        "ok": all(modules.values())
        and all(deps.values())
        and assets
        and runtime
        and (not check_browser or env["capture"]["test"]["ok"]),
        "environment": env,
        "modules": modules,
        "dependencies": deps,
        "examples": assets,
        "entityRuntime": runtime,
        "optional": {
            **{name: bool(shutil.which(name)) for name in ("node", "java", "javac", "gradle")},
            "muser": muser,
        },
    }


def native(key, args, root=None):
    base = configure(root)
    name, module, entry, _ = MODULES[key]
    launch = getattr(import_module(module), entry)
    argv, cwd = sys.argv, Path.cwd()
    try:
        sys.argv = [name.lower(), *args]
        if base is not None:
            os.chdir(base)
        return launch()
    finally:
        sys.argv = argv
        if base is not None:
            os.chdir(cwd)


def block():
    return native("block", sys.argv[1:])


def prop():
    return native("prop", sys.argv[1:])


def entity():
    return native("entity", sys.argv[1:])


def battle():
    return native("battle", sys.argv[1:])


def bridge():
    return native("bridge", sys.argv[1:])


def main(argv=None, *, adapters=None):
    from . import assets, combat

    parser = argparse.ArgumentParser(prog="mcstudio", description="One workspace for Minecraft tools")
    parser.add_argument("--version", action="version", version="%(prog)s " + __version__)
    parser.add_argument("--root", type=Path, help="Data directory for native commands, combat, assets or MCP")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list", help="List the Studio modules")
    assets.parser(sub)
    combat.parser(sub)
    scopes = [*MODULES, "combat"]
    guide = sub.add_parser("guide", help="Discover workflows, tool schemas and examples offline")
    guide.add_argument("topic", nargs="?", default="")
    guide.add_argument("--modules", nargs="+", choices=scopes)
    diagnostics = sub.add_parser(
        "doctor", help="Check dependencies, examples, browser drivers and Java tools"
    )
    diagnostics.add_argument("--check-browser", action="store_true", help="Also render one offline VFX frame")
    for action, desc in (
        ("init", "Create a new workspace"),
        ("demo", "Run the offline crystal crab example"),
    ):
        sub.add_parser(action, help=desc).add_argument("folder", type=Path)
    server = sub.add_parser("mcp", help="Serve selected tools over MCP stdio")
    server.add_argument("--root", type=Path, default=argparse.SUPPRESS, help="Existing data directory")
    server.add_argument("--name", default="lab", help="GameBridge session name")
    server.add_argument("--modules", nargs="+", choices=scopes)
    server.add_argument(
        "--guide",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Include mcstudio_guide (default on unless --modules is specified)",
    )
    for key, (name, _, _, desc) in MODULES.items():
        sub.add_parser(key, add_help=False, help=f"{name} · {desc}")
    # Do not let argparse consume --help, --version or flags belonging to native commands.
    args, tail = parser.parse_known_args(argv)
    try:
        cmd = args.command
        if cmd in MODULES:
            return native(cmd, tail, args.root)
        if tail:
            parser.error("unrecognized arguments: " + " ".join(tail))
        if cmd == "mcp":
            if not args.root:
                parser.error("mcp requires an explicit --root")
            from .mcp import serve

            include = args.modules is None if args.guide is None else args.guide
            return serve(
                configure(args.root),
                args.name,
                args.modules or scopes,
                include_guide=include,
                adapters=adapters,
            )
        if args.root is not None and cmd not in ("assets", "combat"):
            parser.error("--root applies to native commands, assets, combat and mcp")
        if cmd == "combat":
            configure()
            result = combat.cli(args, adapters=adapters)
        elif cmd == "assets":
            configure()
            result = assets.run(args)
        elif cmd == "list":
            result = inventory()
        elif cmd == "guide":
            from .guide import lookup
            from .mcp import Server

            configure()
            selected = args.modules or (["combat"] if args.topic.lower().startswith("combat") else scopes)
            result = lookup(Server(Path.cwd(), "lab", selected), args.topic)
        elif cmd == "doctor":
            result = doctor(check_browser=args.check_browser)
        elif cmd == "init":
            result = {"ok": True, "root": str(create(args.folder))}
        else:
            from .demo import run

            result = run(args.folder)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result.get("ok", True) else 1
    except (ImportError, OSError, ValueError, RuntimeError) as exc:
        print(f"mcstudio: {exc}", file=sys.stderr)
        return 2
