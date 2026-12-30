"""Workspace-confined MCP surface. No code execution, build invocation or game control."""

from __future__ import annotations

import base64
import json
from pathlib import Path

from studio_common.tool_help import error_result

from .catalog import compare
from .examples import PRESETS, example
from .project import Project, save_bytes
from .validation import FORMAT, dump, inside, read_json, require

TEXT = {"type": "string"}
FLAG = {"type": "boolean"}


def tool(action, description, required, extras=None, *, read_only=False):
    properties = {k: TEXT for k in required.split()}
    properties.update(extras or {})
    return {
        "name": "prop_" + action,
        "description": description,
        "annotations": {
            "readOnlyHint": read_only,
            "destructiveHint": action in ("write", "export", "patch", "restore"),
            "openWorldHint": False,
        },
        "inputSchema": {
            "type": "object",
            "properties": properties,
            "required": required.split(),
            "additionalProperties": False,
        },
    }


POINT = {"type": "array", "items": {"type": "number"}, "minItems": 3, "maxItems": 3}
EDIT_OPTIONS = {
    "expect": TEXT,
    "dry_run": {"type": "boolean", "default": True},
    "strict": FLAG,
    "output": TEXT,
}
TOOLS = [
    tool(
        "extract",
        "Write one portable JSON. Select exactly one block or family. Inspect dependencies and verified states, poses and PNG digests. dry_run performs all checks without writing.",
        "source output",
        {"block": TEXT, "family": TEXT, "strict": FLAG, "dry_run": FLAG},
    ),
    tool(
        "inspect",
        "List blocks, inspect a compiled state or read a single source path. Use revision for patch.",
        "source",
        {
            "block": TEXT,
            "path": TEXT,
            "state": {"type": "object"},
            "offset": {"type": "integer", "minimum": 0},
            "limit": {"type": "integer", "minimum": 1, "maximum": 128},
        },
        read_only=True,
    ),
    tool(
        "probe",
        "Sample sockets, regions and use rays offline. Motion collision bindings also return state, modelRay and collisionRay predictions. No world checks.",
        "source block",
        {
            "clip": TEXT,
            "schedule": {"type": "string", "description": "Workspace-relative mcstudio.schedule/1"},
            "event": {"type": "string", "description": "Anchor event in the schedule"},
            "offset": {"type": "integer", "description": "Action start relative to the anchor event"},
            "direction": {
                "type": "string",
                "enum": ["open", "close"],
                "default": "open",
                "description": "Ticks elapsed while opening or closing a toggle from its opposite endpoint.",
            },
            "ticks": {
                "type": "array",
                "items": {"type": "number", "minimum": 0},
                "minItems": 1,
                "maxItems": 32,
            },
            "origin": POINT,
            "state": {"type": "object"},
            "ray": {"type": "array", "items": POINT, "minItems": 2, "maxItems": 2},
        },
        read_only=True,
    ),
    tool(
        "patch",
        "Set existing paths or add final fields, append and remove. Dotted paths or pointers support list IDs. To write use dry_run=false and expect or a new output.",
        "source",
        {
            **EDIT_OPTIONS,
            "changes": {"type": "object"},
            "append": {"type": "object"},
            "remove": {"type": "array", "items": TEXT},
        },
    ),
    tool("history", "List earlier document revisions saved beside this source.", "source", read_only=True),
    tool(
        "restore",
        "Validate a saved revision. To restore in place use dry_run=false and expect=current revision.",
        "source revision",
        EDIT_OPTIONS,
    ),
    tool("preview", "Write a self-contained, editable HTML preview.", "source output", {"block": TEXT}),
    tool(
        "render",
        "Save a local PNG with optional model, collision, outline, regions and sockets layers.",
        "source output",
        {
            "block": TEXT,
            "state": {"type": "object"},
            "tick": {"type": "number", "minimum": 0},
            "clip": TEXT,
            "layers": {"type": "array", "items": TEXT},
            "editor": FLAG,
            "image": FLAG,
        },
    ),
    tool(
        "init",
        "Create a new PropStudio JSON document from a starter project.",
        "output",
        {"namespace": TEXT, "preset": {"type": "string", "enum": list(PRESETS)}},
    ),
    tool(
        "read",
        "Read editable source and its revision. Paths are workspace relative.",
        "source",
        read_only=True,
    ),
    tool(
        "write",
        "Validate and create a document. Updating a PropStudio source requires the last revision returned by prop_read.",
        "output document",
        {"document": {"type": "object"}, "expected": TEXT, "dry_run": FLAG},
    ),
    tool(
        "validate",
        "Compile and report per-block states, moving parts and idle cost.",
        "source",
        {"strict": FLAG},
        read_only=True,
    ),
    tool(
        "catalog",
        "Write a BlockStudio catalog with every state's collision, outline and light.",
        "source output",
    ),
    tool(
        "compare",
        "Compare compiled states with a local 1.21.1 BlockStudio registry snapshot.",
        "source snapshot",
        read_only=True,
    ),
    tool(
        "bundle",
        "Create a new ZIP with project sources and generated files. Never runs a build.",
        "source output",
        {
            "mode": {"type": "string", "enum": ["standalone", "embedded", "resources"]},
            "package": TEXT,
            "strict": FLAG,
        },
    ),
    tool(
        "export",
        "Write a mod or host source tree. update + dry_run may save a review diff to patch_out. Enable timeline only for an isolated development output. Never executes Gradle.",
        "source output",
        {
            "mode": {"type": "string", "enum": ["standalone", "embedded", "resources"]},
            "package": TEXT,
            "strict": FLAG,
            "update": FLAG,
            "dry_run": FLAG,
            "patch_out": TEXT,
            "timeline": FLAG,
        },
    ),
]


def dispatch(root, action, args):
    options = args.copy()
    root = Path(root).resolve()
    output = None
    if "output" in options:
        output = inside(root, options.pop("output"))
        require(output != root, "Choose an output below the workspace")
        if action in ("write", "init", "catalog", "patch", "restore"):
            require(output.suffix.lower() == ".json", "Use a .json output")
    if action in ("init", "write"):
        expected = options.get("expected")
        if action == "init":
            project = example(options.get("preset", "chocolate"), options.get("namespace", "workshop"))
        else:
            project = Project.from_dict(options["document"], base=output.parent)
            if expected is not None:
                old = Project.read(output)
                require(
                    isinstance(old.document, dict) and old.document.get("format") == FORMAT,
                    "Not a PropStudio document",
                )
                require(old.revision == expected, "Revision conflict. Read the current project first")
            if options.get("dry_run"):
                return project.validate()
        project.save(output, expected=expected)
        return {"ok": True, "path": str(output), "revision": project.revision}
    path = inside(root, options.pop("source"))
    require(path.suffix.lower() == ".json", "Use a .json source")
    item = Project.read(path)
    if action == "extract":
        return item.extract(output, **options)
    if action == "inspect":
        return item.inspect(**options)
    if action == "probe":
        if "schedule" in options:
            options["schedule"] = read_json(inside(root, options["schedule"]))
        return item.probe(**options)
    if action == "history":
        return item.history()
    if action == "patch":
        return item.patch(**options, output=output)
    if action == "restore":
        return item.restore(**options, output=output)
    if action == "read":
        require(
            isinstance(item.document, dict) and item.document.get("format") == FORMAT,
            "Not a PropStudio document",
        )
        return {"ok": True, "revision": item.revision, "document": item.document}
    if action == "validate":
        return item.validate(**options)
    if action in ("preview", "render"):
        from .editor import preview, render

        function = preview if action == "preview" else render
        options.pop("image", None)
        return function(item, output, selected=options.pop("block", None), **options)
    if action == "export":
        if "patch_out" in options:
            options["patch_out"] = inside(root, options["patch_out"])
        return item.export(output, **options)
    if action == "bundle":
        from .export import bundle

        return bundle(item.compile(strict=options.pop("strict", False)), output, **options)
    if action == "catalog":
        data = item.catalog()
        save_bytes(output, dump(data.as_dict()))
        return {"ok": True, "path": str(output), "stats": data.stats()}
    if action == "compare":
        return compare(item.catalog(), inside(root, options["snapshot"]))
    raise ValueError(f"Unknown PropStudio action {action}")


def call(root, name, args):
    try:
        value = dispatch(root, name.removeprefix("prop_"), args)
        body = json.dumps(value, ensure_ascii=False)
        if len(body.encode()) > 512 * 1024 and name in (
            "prop_read",
            "prop_inspect",
            "prop_probe",
            "prop_validate",
        ):
            raise ValueError(
                "Reply exceeds 512 KiB. Use prop_inspect with block, limit or path, or request fewer ticks."
            )
        content = [{"type": "text", "text": body}]
        if (
            name == "prop_render"
            and args.get("image")
            and Path(value["path"]).stat().st_size <= 3 * 1024 * 1024
        ):
            content.append(
                {
                    "type": "image",
                    "mimeType": "image/png",
                    "data": base64.b64encode(Path(value["path"]).read_bytes()).decode("ascii"),
                }
            )
        return {
            "isError": not value["ok"],
            "structuredContent": value,
            "content": content,
        }
    except (OSError, ValueError, RuntimeError) as exc:
        return error_result({"code": "propstudio", "tool": name, "message": str(exc)})
