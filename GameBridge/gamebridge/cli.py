"""Agent interface. CLI results and errors are single JSON documents."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

from . import launcher
from .client import Bridge, BridgeError, alive, instance, read


def parse_fields(words):
    result = {}
    for item in words:
        if item.startswith("@"):
            fields = read(Path(item[1:]))
        elif item.startswith("{"):
            fields = json.loads(item)
        else:
            key, eq, value = item.partition("=")
            if not key or not eq:
                raise ValueError("Use key=value, a JSON object or @path.json")
            try:
                fields = {key: json.loads(value)}
            except json.JSONDecodeError:
                fields = {key: value}
        if not isinstance(fields, dict) or result.keys() & fields.keys():
            raise ValueError("Arguments must be objects with distinct fields")
        result.update(fields)
    return result


def run(argv=None):
    parser = argparse.ArgumentParser(
        description="Control a private NeoForge 1.21.1 test client"
    )
    parser.add_argument("--name", default="lab")
    parser.add_argument("--timeout", type=float, default=45)
    parser.add_argument(
        "operation", help="build, start, wait, status, stop, help or a bridge operation"
    )
    args, rest = parser.parse_known_args(argv)
    if args.operation == "mcp":
        from .mcp import serve

        if rest:
            raise ValueError("Use --name to select an MCP lab")
        return serve(args.name)
    if args.operation == "schema":
        from .operations import describe

        return describe()
    if args.operation == "range-review":
        from .range_review import command

        return command(rest, args.name, args.timeout)
    if args.operation == "take":
        from .takes import command

        return command(rest, args.name, args.timeout)
    if args.operation == "prop-timeline":
        from .prop_timeline import command

        return command(rest, args.name, args.timeout)
    if args.operation == "setup":
        from .workspace import setup

        options = argparse.ArgumentParser()
        options.add_argument("--tools", action="store_true")
        return setup(**vars(options.parse_args(rest)))
    if args.operation == "doctor":
        options = argparse.ArgumentParser()
        options.add_argument(
            "--runtime", type=Path, help="Save a validated launcher directory locally"
        )
        return launcher.doctor(**vars(options.parse_args(rest)))
    if args.operation == "build":
        build = argparse.ArgumentParser()
        build.add_argument("--online", action="store_true")
        return {"jar": str(launcher.build(offline=not build.parse_args(rest).online))}
    if args.operation in {"snapshot", "branch"}:
        from .snapshots import command

        return command(args.operation, rest, args.name)
    if args.operation == "start":
        from .presets import from_args

        start = argparse.ArgumentParser()
        start.add_argument("--seed", type=int, default=771)
        start.add_argument("--size", default="1280x720")
        start.add_argument("--visible", action="store_true")
        start.add_argument("--mod", action="append", type=Path, default=[])
        start.add_argument(
            "--entities",
            action="store_true",
            help="Load the sibling EntityStudio runtime JAR",
        )
        start.add_argument("--reopen", action="store_true")
        start.add_argument("--preset")
        start.add_argument("--config", type=Path)
        start.add_argument(
            "--generate-structures", action=argparse.BooleanOptionalAction
        )
        start.add_argument("--rule", action="append", default=[])
        start.add_argument("--audio", choices=["muted", "virtual"])
        start.add_argument("--manual-screens", action="store_true")
        start.add_argument(
            "--extended",
            action="store_true",
            help="Enable chunk layouts in a disposable test world",
        )
        start.add_argument("--no-wait", action="store_true")
        start.add_argument(
            "--hold",
            action="store_true",
            help="Keep parent process alive in managed terminals",
        )
        cfg = start.parse_args(rest)
        if cfg.reopen and (cfg.entities or cfg.mod):
            raise ValueError("Reopen uses the saved instance's own mod copies")
        if cfg.entities:
            if not (
                launcher.root().parent / "EntityStudio/runtime/build.gradle"
            ).is_file():
                raise ValueError(
                    "--entities requires an EntityStudio sibling checkout. Supply a local JAR with --mod instead."
                )
            cfg.mod.append(
                launcher.jar(launcher.root().parent / "EntityStudio/runtime")
            )
        width, height = map(int, cfg.size.split("x"))
        result = launcher.create(
            args.name,
            mods=cfg.mod,
            seed=cfg.seed,
            world_settings=from_args(cfg, parse_fields),
            size=(width, height),
            reopen=cfg.reopen,
            wait=not cfg.no_wait,
            visible=cfg.visible,
            timeout=max(320, args.timeout),
            extended=cfg.extended,
            audio=cfg.audio,
            auto_screens=not cfg.manual_screens,
        )
        if cfg.hold:
            print(json.dumps(result), file=sys.stderr, flush=True)
            while alive(result["pid"]):
                time.sleep(0.5)
            return {"closed": True, "run": result["run"]}
        return result
    if args.operation == "locate":
        run, meta = instance(args.name)
        return {
            "pid": meta["pid"],
            "running": alive(meta["pid"]),
            "directory": str(run),
            "profile": meta["profile"],
        }
    if args.operation == "act_until":
        from .conditions import perform

        return perform(Bridge(args.name, args.timeout), parse_fields(rest))
    if args.operation == "benchmark":
        from .benchmark import command

        return command(rest, args.name, args.timeout)
    if args.operation in ("check-review", "world-review"):
        from .world_review import command

        return command(rest, args.name, args.timeout, offline=args.operation == "check-review")
    if args.operation in ("experiment", "check", "survey"):
        from .experiment import execute, load_plan

        options = argparse.ArgumentParser()
        options.add_argument("file", type=Path)
        options.add_argument("--out", type=Path)
        cfg = options.parse_args(rest)
        plan = load_plan(cfg.file)
        if args.operation == "check":
            return {
                "ok": True,
                "dimension": plan["dimension"],
                "steps": len(plan["steps"]),
            }
        dest = cfg.out or launcher.root() / "out" / (
            "experiment-" + time.strftime("%Y%m%d-%H%M%S")
        )
        return execute(Bridge(args.name, args.timeout), plan, dest)
    client = Bridge(args.name, args.timeout)
    if args.operation == "startup":
        return {f.stem: read(f) for f in client.io.glob("startup*.json")}
    if args.operation == "screenshot":
        import uuid

        return client.call(
            "photo", **{"name": "shot_" + uuid.uuid4().hex[:14], **parse_fields(rest)}
        )
    if args.operation == "entities":
        return client.call("list", **parse_fields(rest))
    if args.operation == "teleport" and len(rest) >= 3 and "=" not in rest[0]:
        return client.call(
            "teleport", pos=list(map(float, rest[:3])), **parse_fields(rest[3:])
        )
    if args.operation == "dimension" and rest[:1] == ["enter"] and len(rest) >= 2:
        return client.call(
            "dimension", action="enter", dimension=rest[1], **parse_fields(rest[2:])
        )
    if (
        args.operation in ("dimension", "control", "input", "observe", "stimulus")
        and rest
        and rest[0].isidentifier()
    ):
        return client.call(args.operation, action=rest[0], **parse_fields(rest[1:]))
    if args.operation == "until":
        return client.wait_until(**parse_fields(rest))
    if args.operation == "replay-input":
        return client.replay_inputs(**parse_fields(rest))
    if args.operation == "wait":
        return client.wait_ready(args.timeout)
    if args.operation == "stop":
        return client.stop(max(180, args.timeout))
    if args.operation == "paste":
        return client.paste(**parse_fields(rest))
    if args.operation == "sample-grid":
        return client.sample_grid(timeout=max(args.timeout, 300), **parse_fields(rest))
    if args.operation in ("place-layout", "reset-layout"):
        from .client import write

        fields = parse_fields(rest)
        out = fields.pop("out", None)
        if out is not None and Path(out).exists():
            raise ValueError("Choose a new path for the receipt")
        result = (
            client.place_layout
            if args.operation == "place-layout"
            else client.reset_layout
        )(**fields)
        if out is not None:
            Path(out).parent.mkdir(parents=True, exist_ok=True)
            write(Path(out), result)
        return result
    if args.operation in ("grid", "layout"):
        fields = parse_fields(rest)
        for key in ("seed", "expectedSeed"):
            if key in fields:
                fields[key] = str(fields[key])
        return client.call(args.operation, **fields)
    if args.operation == "speed":
        if rest and rest[0] == "start":
            return client.start_step(**parse_fields(rest[1:]))
        if rest and rest[0] in ("cancel", "status"):
            return client.call("speed", action=rest[0], **parse_fields(rest[1:]))
        fields = parse_fields(rest)
        fields.setdefault("action", "status")
        return client.call("speed", **fields)
    if args.operation == "step" and rest and rest[0].isdigit():
        rest[0] = "ticks=" + rest[0]
    return client.call(args.operation, **parse_fields(rest))


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    try:
        result = run()
        if result is not None:
            print(json.dumps(result, ensure_ascii=False, allow_nan=False))
            if isinstance(result, dict) and result.get("ok") is False:
                return 1
            if isinstance(result, dict) and result.get("state") in {
                "failed",
                "cancelled",
                "incomplete",
            }:
                return 1
        return 0
    except (
        BridgeError,
        TypeError,
        ValueError,
        OSError,
        KeyError,
        subprocess.CalledProcessError,
    ) as error:
        print(json.dumps({"ok": False, "error": str(error)}, ensure_ascii=False))
        return 1
