"""Discoverable command descriptions and a direct JSON adapter for the ordinary CLI."""

from __future__ import annotations

import argparse
import inspect
import io
from pathlib import Path

from .common import StudioError, dumps, items, keys, mapping, require


def commands(parser, prefix=""):
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for key, child in action.choices.items():
                yield from commands(child, (prefix + " " + key).strip())
            return
    yield prefix, parser


def describe(parser):
    result = {
        "description": parser.description,
        "syntax": parser.format_usage().replace("usage: ", "").strip(),
        "arguments": [],
        "options": {},
    }
    for item in parser._actions:
        if item.dest == "help":
            continue
        val = {
            "required": item.required,
            "type": getattr(item.type, "__name__", "str"),
            "count": item.nargs if item.nargs is not None else 1,
        }
        if item.nargs == 0:
            val["type"] = "bool"
        if item.choices:
            val["choices"] = list(item.choices)
        if isinstance(item, argparse._AppendAction):
            val["repeatable"] = True
        if item.help:
            val["help"] = item.help
        if item.default is not None:
            val["default"] = item.default
        if item.option_strings:
            val["flags"] = item.option_strings
            result["options"][item.dest] = val
        else:
            result["arguments"].append({"name": item.dest, **val})
    return result


def python_api():
    import blockstudio

    from . import __all__, build, config, history, library, live, runtime
    from . import inspect as inspection
    from .compiler import Compiled
    from .scene import Selection

    result = {}

    def record(name, obj):
        result[name] = {"signature": str(inspect.signature(obj)), "doc": inspect.getdoc(obj) or ""}
        if inspect.isclass(obj):
            for key, member in inspect.getmembers(obj):
                if not key.startswith("_") and (inspect.isfunction(member) or inspect.ismethod(member)):
                    record(name + "." + key, member)

    for name in __all__:
        obj = getattr(blockstudio, name)
        if name == "StudioError":
            continue
        record(name, obj)
    for obj in (
        Compiled,
        Selection,
        build.build,
        live.Session,
        live.start,
        history.History,
        config.read_scene,
        config.profile,
        inspection.inspect_scene,
        inspection.diff,
        library.library,
        runtime.migrate,
        runtime.verify,
    ):
        record(obj.__module__.removeprefix("blockstudio.") + "." + obj.__name__, obj)
    return result


MANUAL = {
    "api": "API.md",
    "scene": "scene.md",
    "analysis": "analysis.md",
    "bridge": "bridge.md",
    "verification": "verification.md",
    "web": "web.md",
    "level": "level.md",
    "audit": "audit.md",
    "journey": "journey.md",
    "playtest": "playtest.md",
    "arena": "arena.md",
}


def _manual(topic):
    """Ship the same Chinese handbook with both the source and the installed wheel."""
    root = Path(__file__).parent / "manual"
    if not root.is_dir():
        root = Path(__file__).resolve().parents[1] / "docs"
    chunks = topic.split(".")
    if len(chunks) == 1:
        pages = {}
        for key, name in MANUAL.items():
            text = (root / name).read_text(encoding="utf8")
            sections = text.split("\n## ")
            slug = "manual." + key
            pages[slug] = {
                "title": sections[0].splitlines()[0].lstrip("# "),
                "sections": {f"{slug}.{i}": s.splitlines()[0] for i, s in enumerate(sections[1:], 1)},
            }
        return {"language": "zh-CN", "pages": pages}
    require(len(chunks) in (2, 3) and chunks[1] in MANUAL, "Use guide --topic manual for the index", "usage")
    text = (root / MANUAL[chunks[1]]).read_text(encoding="utf8")
    if len(chunks) == 3:
        sections = text.split("\n## ")
        require(
            chunks[2].isascii() and chunks[2].isdigit() and 1 <= int(chunks[2]) < len(sections),
            "Invalid manual section",
            "usage",
        )
        text = "## " + sections[int(chunks[2])]
    return {"language": "zh-CN", "topic": topic, "markdown": text}


def guide_topic(topic=None):
    from .cli import parser
    from .config import guide

    table = dict(commands(parser()))
    if topic is None:
        return {
            **guide(),
            "commands": list(table),
            "topics": [
                "commands",
                "python",
                "nodes",
                "manual",
                "analysis",
                "web",
                "arena",
                "level",
                "route_policy",
                *table,
            ],
            "query": "blockstudio guide --topic <topic>",
        }
    if topic == "manual" or topic.startswith("manual."):
        return _manual(topic)
    if topic == "commands":
        return {name: describe(p) for name, p in table.items()}
    if topic == "python":
        return python_api()
    if topic == "nodes":
        return {"common": {"required": ["op"], "optional": ["uid"]}, "nodes": guide()["nodes"]}
    if topic == "mcp":
        from .mcp import TOOLS

        return {"tools": TOOLS}
    if topic == "arena":
        from .arena import FORMAT, VARIANTS, arena_schema
        from .arena_check import READBACK, SITE_REVIEW

        return {
            "manual": "manual.arena",
            "format": FORMAT,
            "schema": arena_schema(),
            "readback": READBACK,
            "site_review": SITE_REVIEW,
            "timing": {
                "scope": "wall_timing",
                "offsets": [-1, 0, 1],
                "inputs": [READBACK, "world-readback/1", "GameBridge ticks/<tick>/binding.json"],
            },
            "placement": ["web-placement/1", "world-arena-placement/1"],
            "variants": list(VARIANTS),
            "commands": [k for k in table if k.startswith("arena ")],
            "example": {"id": "lab:cover", "origin": [-5, 63, -2], "rotation": 0, "ticks": [84, 85, 96]},
        }
    if topic == "web":
        from .web_markers import KINDS

        return {
            "manual": "manual.web",
            "commands": [k for k in table if k.startswith("web ")],
            "references": ["structureId", "uid"],
            "worldstudio": "Use --worldstudio on web validate, export and verify for WorldStudio. Bind cameras by marker UID.",
            "targets": KINDS,
            "coordinates": {
                "world": "origin + local",
                "endpoints": "inclusive",
                "feet": [0.5, 0, 0.5],
                "paths": "continuous block coordinates, no additional offset",
            },
            "files": [
                "bundle.json",
                "layout.json",
                "manifest.json",
                "markers.json",
                "structure.nbt",
                "geometry.json",
                "references.json",
            ],
            "example": [
                {"command": "web validate", "args": ["scene.json"]},
                {"command": "web export", "args": ["scene.json"], "options": {"out": "out/web-a"}},
                {"command": "web verify", "args": ["out/web-a"]},
                {"command": "web project", "args": ["out/web-a"], "options": {"origin": [-80, 56, -94]}},
                {"command": "web placement", "args": ["placement.json"], "options": {"uid": "@boss_center"}},
            ],
        }
    if topic == "level":
        from .level import FIELDS, KINDS, LEVEL

        return {
            "format": LEVEL,
            "manual": "manual.level",
            "kinds": list(KINDS),
            "fields": FIELDS.split(),
            "commands": [
                "level inspect",
                "level edit",
                "level build",
                "routes",
                "journey",
                "integrity",
                "states",
            ],
            "mixed_routes": "manual.journey",
            "audits": "manual.audit",
            "route_guide": "route_policy",
            "shape_tools": [
                "Scene.bezier",
                "Scene.sweep",
                "Scene.petal",
                "Scene.loft",
                "Scene.instance",
                "Scene.dress",
                "Scene.weather",
            ],
            "example": {
                "format": LEVEL,
                "id": "demo:level",
                "size": [16, 8, 16],
                "layers": [
                    {
                        "kind": "terrain",
                        "uid": "ground",
                        "scene": {
                            "format": "blockstudio.scene/1",
                            "id": "demo:terrain",
                            "size": [16, 8, 16],
                            "nodes": [
                                {
                                    "op": "box",
                                    "from": [0, 0, 0],
                                    "to": [15, 0, 15],
                                    "block": "minecraft:stone",
                                }
                            ],
                        },
                    }
                ],
                "routes": {
                    "routes": [
                        {"id": "crossing", "from": [1, 1, 1], "to": [13, 1, 1], "policy": {"max_steps": 16}}
                    ]
                },
            },
        }
    if topic == "route_policy":
        from .routes import guide_routes

        return guide_routes()
    if topic == "playtest":
        from .playtest_rules import CASE, MODES

        return {
            **describe(table[topic]),
            "manual": "manual.playtest",
            "format": CASE,
            "modes": list(MODES),
            "example": {
                "id": "ramp",
                "mode": "forward_only",
                "max_stuck_ticks": 20,
                "failure_capture": {"screenshot": True, "history_seconds": 5},
            },
        }
    if topic == "journey":
        from .journey import FORMAT, KINDS

        return {
            **describe(table[topic]),
            "manual": "manual.journey",
            "format": FORMAT,
            "modes": sorted(KINDS),
            "example": {
                "id": "pier",
                "from": [0, 2, 0],
                "to": [3, 0, 0],
                "start_mode": "walk",
                "goal_mode": "swim",
                "modes": {"walk": {}, "swim": {"air": 12}},
                "transfers": [
                    {
                        "id": "enter",
                        "at": [1, 2, 0],
                        "from": "walk",
                        "to": "swim",
                        "exit": [2, 0, 0],
                        "action": "dive",
                    }
                ],
                "guidance": {"every": 3, "shots": 4},
            },
        }
    if topic == "analysis":
        from .analysis import guide_analysis

        return guide_analysis()
    if topic == "request":
        return {
            **describe(table[topic]),
            "examples": [
                {"argv": ["inspect", "scene.json", "--at", 1, 2, 3]},
                {
                    "command": "catalog search",
                    "args": ["砖"],
                    "options": {"catalog": "catalog.json", "limit": 8},
                },
                {"command": "validate", "args": ["-"], "stdin": guide()["example"]},
            ],
        }
    if topic in table:
        return describe(table[topic])
    if topic in guide()["nodes"]:
        return {"op": topic, **guide()["nodes"][topic]}
    api = python_api()
    key = topic.removeprefix("python.")
    if key in api:
        return {"python": key, **api[key]}
    raise StudioError(
        "usage",
        "Unknown guide topic",
        topic=topic,
        topics=["commands", "nodes", "analysis", "python", "manual", "web", "level", "route_policy", *table],
    )


def _token(v):
    require(type(v) in (str, int, float), "Expected a string or number as a command argument", "usage")
    return str(v)


def _argv(doc, root):
    keys(doc, "argv command args options stdin")
    if "argv" in doc:
        require(
            not {"command", "args", "options"} & doc.keys(),
            "Use argv or command with args and options",
            "usage",
        )
        return [_token(v) for v in items(doc["argv"])]
    table = dict(commands(root))
    command = doc.get("command")
    require(
        isinstance(command, str) and command in table, "Expected a command name", "usage", choices=list(table)
    )
    result = [*command.split(), *[_token(v) for v in items(doc.get("args", []))]]
    options = {a.dest: a for a in table[command]._actions if a.option_strings and a.dest != "help"}
    for key, value in mapping(doc.get("options", {})).items():
        require(key in options, "Unknown request option", "usage", option=key, allowed=list(options))
        option = options[key]
        name = next(v for v in option.option_strings if v.startswith("--"))
        if option.nargs == 0:
            require(type(value) is bool, "Expected a boolean flag", "usage", option=key)
            if value:
                result.append(name)
            elif isinstance(option, argparse.BooleanOptionalAction):
                result.append("--no-" + name[2:])
            continue
        repeat = isinstance(option, argparse._AppendAction)
        for item in items(value) if repeat else [value]:
            result.append(name)
            if option.nargs is None:
                result.append(_token(item))
            else:
                result.extend(_token(v) for v in items(item))
    return result


def request(document):
    """Execute a JSON command or an ordered batch, with individual structured failures."""
    from .cli import INPUT_ERRORS, error_json, parser, run

    root = parser()

    def one(doc):
        argv = _argv(mapping(doc), root)
        require(
            not any(v in ("--help", "-h", "--version") for v in argv),
            "Use the guide command for help",
            "usage",
        )
        args = root.parse_args(argv)
        require(
            args.command not in ("request", "mcp"),
            "Nested requests and streaming servers are disabled",
            "usage",
        )
        stdin = io.StringIO(dumps(doc["stdin"]) if "stdin" in doc else "")
        return {"ok": True, **run(args, stdin=stdin)}

    if isinstance(document, list):
        require(1 <= len(document) <= 256, "Use 1–256 commands per request", "limit")
        results = []
        for i, doc in enumerate(document):
            try:
                item = one(doc)
            except INPUT_ERRORS as exc:
                item = error_json(exc)
            results.append({"index": i, **item})
        return {"ok": all(r["ok"] for r in results), "results": results}
    return one(document)
