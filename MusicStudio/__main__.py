"""Standalone musicstudio and mcstudio music use the same command parser."""

import argparse
import json
import subprocess
import sys
from pathlib import Path

from studio_common.project import loads

from . import api, engine


def _document(text):
    if text == "-":
        stream = getattr(sys.stdin, "buffer", None)
        text = stream.read().decode("utf-8-sig") if stream is not None else sys.stdin.read()
    return loads(text)


def parser():
    cli = argparse.ArgumentParser(prog="musicstudio", description="Local muser authoring and Minecraft audio")
    commands = cli.add_subparsers(required=True)
    for tool in api.TOOLS:
        name = tool["name"]
        command = name.removeprefix("music_").replace("_", "-")
        cmd = commands.add_parser(command, help=tool["description"], description=tool["description"])
        cmd.set_defaults(tool=name)
        schema = tool["inputSchema"]
        for key, field in schema["properties"].items():
            options = {"help": field.get("description"), "default": argparse.SUPPRESS}
            if "enum" in field:
                options["choices"] = field["enum"]
            if field["type"] == "boolean":
                options["action"] = "store_true"
            if field["type"] == "number":
                options["type"] = float
            if key == "document":
                cmd.add_argument(
                    "--document", type=_document, required=True, help="Native JSON, or - for stdin"
                )
            elif key in schema["required"]:
                cmd.add_argument(key, **options)
            elif key == "output":
                cmd.add_argument("-o", "--output", **options)
            else:
                cmd.add_argument("--" + key, **options)
    view = commands.add_parser("view", help="Run the native muser mixer on localhost until Ctrl+C")
    view.set_defaults(tool="view")
    view.add_argument("source")
    view.add_argument("--port", type=int, default=8737)
    view.add_argument("--open", action="store_true")
    return cli


def run(argv=None):
    args = vars(parser().parse_args(argv))
    tool = args.pop("tool")
    root = Path.cwd()
    if tool == "view":
        try:
            path, _, _ = engine.load(root, args["source"])
            if not 1 <= args["port"] <= 65535:
                raise ValueError("Invalid port")
            command = [engine.binary(), "view", path, "--tail", "0", "--port", str(args["port"])]
            if args["open"]:
                command.append("--open")
            return subprocess.run(command).returncode
        except KeyboardInterrupt:
            return 130
        except (ValueError, OSError, RuntimeError, TypeError, KeyError) as exc:
            print(f"musicstudio: {exc}", file=sys.stderr)
            return 2
    result = api.run(root, tool, args)
    text = json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2)
    # Windows redirected streams may use the machine's legacy code page. Keep JSON pipes UTF-8.
    stream = getattr(sys.stdout, "buffer", None)
    if stream is not None and not sys.stdout.isatty():
        stream.write((text + "\n").encode("utf-8"))
    else:
        print(text)
    return 0 if result["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(run())
