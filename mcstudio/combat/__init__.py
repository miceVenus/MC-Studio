"""Public offline combat tools, shared by CLI, MCP and trusted Python hosts."""

from copy import deepcopy
from pathlib import Path

from studio_common.combat_clock import schedule_digest, validate_schedule
from studio_common.mcp import resolve
from studio_common.project import encode, read, save
from studio_common.tool_help import argument_error

from .clock import MAX_FRAMES, Problem, check
from .components import Adapter
from .native import import_markers
from .session import Session

__all__ = ["Adapter", "run", "parser", "TOOLS", "EXAMPLES"]

SAMPLE = "examples/combat/refraction.json"
EXAMPLES = {
    "combat_inspect": {"source": SAMPLE},
    "combat_validate": {"source": SAMPLE},
    "combat_sample": {"source": SAMPLE, "ticks": [119, 13, 109, 96, 96.5]},
    "combat_export": {"source": SAMPLE, "target": "schedule"},
    "combat_retime": {"source": SAMPLE, "event": "fire", "tick": 100},
    "combat_import_markers": {"source": SAMPLE, "interface": "interface.zip", "clip": "prism"},
}

OPTIONS = {
    "source": {"type": "string", "description": "Workspace-relative mcstudio.combat/1 JSON."},
    "output": {
        "type": "string",
        "description": "New JSON file, or new directory for sample. Omit for an in-memory result.",
    },
    "capture": {"type": "string", "description": "Optional mcstudio.capture/1 evidence JSON."},
    "ticks": {
        "type": "array",
        "items": {"type": "number"},
        "minItems": 1,
        "maxItems": MAX_FRAMES,
        "description": "Skill-local ticks, including fractional and out-of-order queries.",
    },
    "range": {
        "type": "array",
        "items": {"type": "number"},
        "minItems": 3,
        "maxItems": 3,
        "description": "[first,last,step], both endpoints eligible.",
    },
    "around": {
        "type": "array",
        "items": {"type": "string"},
        "minItems": 1,
        "maxItems": 512,
        "description": "Request each event at offsets -1, 0, +1.",
    },
    "target": {"type": "string", "description": "Default preview target wire, export target schedule."},
    "expect": {
        "type": "string",
        "description": "Expected revision from inspect. Required when writing edited sources.",
    },
    "event": {"type": "string", "description": "Name of one absolute event."},
    "tick": {"type": "integer", "description": "New absolute tick."},
    "interface": {"type": "string", "description": "EntityStudio interface.zip."},
    "clip": {"type": "string", "description": "Clip in the verified timeline."},
}


def _tool(key, description, required="", optional=""):
    required = ["source", *required.split()]
    keys = [*required, *optional.split()]
    return {
        "name": "combat_" + key,
        "description": description,
        "annotations": {
            "readOnlyHint": "output" not in keys,
            "destructiveHint": False,
            "openWorldHint": False,
        },
        "inputSchema": {
            "type": "object",
            "required": required,
            "additionalProperties": False,
            "properties": {k: OPTIONS[k] for k in keys},
        },
    }


TOOLS = [
    _tool("inspect", "Discover the cast revision, timing, parameter schemas and component capabilities."),
    _tool(
        "validate",
        "Validate tracks, component references, native inputs and optional observations.",
        optional="capture",
    ),
    _tool(
        "sample",
        "Join frames and optional evidence. Select ticks, range or around. Output creates paired wire previews.",
        optional="ticks range around capture target output",
    ),
    _tool(
        "retime",
        "Move an absolute cue. Preview unless a new output and expected revision are given.",
        "event tick",
        "expect output",
    ),
    _tool(
        "import_markers",
        "Import verified clip markers once. Keep the owner and reject conflicts.",
        "interface clip",
        "expect output",
    ),
    _tool(
        "export",
        "Resolve symbolic times and component recipes for a consumer.",
        optional="target output expect",
    ),
]
SCHEMAS = {t["name"]: t["inputSchema"] for t in TOOLS}


def parser(sub):
    actions = sub.add_parser(
        "combat", help="Offline combat clock, components and frame evidence"
    ).add_subparsers(dest="action", required=True)
    for tool in TOOLS:
        key = tool["name"]
        p = actions.add_parser(
            key.removeprefix("combat_").replace("_", "-"),
            help=tool["description"],
            description=tool["description"],
        )
        p.set_defaults(tool=key)
        p.add_argument("source", help=OPTIONS["source"]["description"])
        for opt, spec in tool["inputSchema"]["properties"].items():
            if opt == "source":
                continue
            kind = spec.get("items", spec)["type"]
            p.add_argument(
                "--" + opt,
                help=spec["description"],
                required=opt in SCHEMAS[key]["required"],
                type={"number": float, "integer": int, "string": str}[kind],
                nargs="+" if "items" in spec else None,
            )


def cli(args, *, adapters=None):
    return run(
        args.root or Path.cwd(),
        args.tool,
        {k: vars(args)[k] for k in SCHEMAS[args.tool]["properties"] if vars(args)[k] is not None},
        adapters=adapters,
    )


def _publish(root, output, doc):
    check(output.lower().endswith(".json"), "/output", "new .json file", output)
    save(resolve(root, output), doc)
    return output


def _execute(root, key, args, adapters):
    source = read(resolve(root, args["source"]))
    session = Session(root, source, adapters)
    output = args.get("output")
    if "output" in args:
        resolve(root, output)
    if "expect" in args or (output and key in ("combat_retime", "combat_import_markers")):
        check(
            args.get("expect") == session.revision,
            "/expect",
            session.revision,
            args.get("expect"),
            "Inspect the current source, review the diff and retry.",
            "revision_conflict",
        )
    if key == "combat_inspect":
        return dict(
            session.meta,
            components=session.registry.catalog(),
            tracks=session.tracks,
            imports=source.get("imports", {}),
        )
    if key in ("combat_retime", "combat_import_markers"):
        changed = deepcopy(source)
        if key == "combat_retime":
            event = args["event"]
            check(
                type(changed["events"].get(event)) is int,
                "/event",
                "absolute event",
                event,
                "Edit the referenced absolute event, not its derived offset.",
            )
            changed["events"][event] = args["tick"]
        else:
            import_markers(root, args["interface"], args["clip"], changed)
        new = Session(root, changed, adapters)
        new.prepare()
        diff = {
            k: {"before": session.clock.events.get(k), "after": v}
            for k, v in new.clock.events.items()
            if session.clock.events.get(k) != v
        }
        report = dict(new.meta, before=session.revision, changes=diff, dryRun=not output, tracks=new.tracks)
        if output:
            report["output"] = _publish(root, output, changed)
        else:
            report["source"] = changed
        return report
    if key == "combat_export":
        target = args.get("target", "schedule")
        session.prepare("export", target)
        compiled = dict(
            session.meta,
            format="mcstudio.schedule/1",
            target=target,
            unit="tick",
            interval="[start,end)",
            anchors=session.anchors,
            tracks=[session.registry.export(row, target) for row in session.tracks],
        )
        if session.native:
            compiled["plan"] = session.native.plan
        compiled["scheduleDigest"] = schedule_digest(compiled)
        validate_schedule(compiled)
        encode(compiled)
        if output:
            return dict(session.meta, output=_publish(root, output, compiled), target=target)
        return compiled
    if key == "combat_validate":
        session.prepare(capture=args.get("capture"))
        return dict(session.meta, evidence=session.evidence, tracks=session.tracks)
    ticks = session.clock.select(args)
    target = args.get("target", "wire")
    session.prepare("preview", target, args.get("capture"))
    frames = session.sample(ticks)
    report = dict(session.meta, format="mcstudio.frames/1", target=target, evidence=session.evidence)
    if output:
        from .preview import publish

        return publish(resolve(root, output), output, session, frames, report)
    return dict(report, frames=frames)


def run(root, tool, arguments, *, adapters=None):
    """No process-global registry. A host may supply an explicit name@version -> Adapter map."""
    if error := argument_error(tool, SCHEMAS[tool], arguments):
        return {"ok": False, "error": error}
    try:
        return dict(ok=True, **_execute(Path(root).resolve(strict=True), tool, arguments, adapters))
    except Problem as exc:
        return {"ok": False, "error": exc.details}
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        AttributeError,
        ArithmeticError,
        RuntimeError,
        ImportError,
    ) as exc:
        missing = isinstance(exc, ImportError)
        if isinstance(getattr(exc, "details", None), dict):
            return {"ok": False, "error": {"message": str(exc), **exc.details}}
        return {
            "ok": False,
            "error": {
                "code": "missing_dependency" if missing else "invalid_input",
                "path": getattr(exc, "field", None) or arguments["source"],
                "message": str(exc),
                "hint": "Install the selected Studio or remove its optional input."
                if missing
                else "Check workspace-relative inputs, the native schema and unused output path.",
            },
        }
