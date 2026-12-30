"""Local MCP stdio adapter for one Studio and one operator-selected project root."""

from __future__ import annotations

import base64
from pathlib import Path, PureWindowsPath

from . import handoff
from . import mcp_transport as transport
from .cli import dispatch, guide
from .options import INT, items, number, options, validate
from .project import MB, StudioError, encode, revision
from .tool_help import argument_error

PATH = {"type": "string", "description": "A relative path inside the opened project root"}
OBJECT = {"type": "object"}
BOOL = {"type": "boolean"}
STR = {"type": "string"}


def tools(studio):
    available = guide(studio)["actions"]
    descriptions = {
        **available,
        "read": "Read a document or one track by ID. Large replies should use inspect, layers or analyze.",
        "write": "Save a validated data-only project as a new JSON file. Never replaces existing files.",
    }
    out = []
    for action in [*available, "read", "write"]:
        if action in {"mcp", "request"}:
            continue
        args, required = {}, []
        simple = action in {"validate", "history", "read", "guide", "probe"}
        if action == "probe":
            args["image"] = PATH
            args["pixel"] = items(INT, 2, 2)
            args["radius"] = number(0, 100)
            required.extend(["image", "pixel"])
        if action not in ("init", "guide", "write", "photon_create"):
            args["source"] = PATH
            if action != "beam":
                required.append("source")
        if action == "write":
            args["document"] = OBJECT
            required.append("document")
        if action == "read" and studio == "vfx":
            args["track"] = STR
        if not simple:
            args["output"] = PATH
            if action in (
                "build",
                "grid",
                "review",
                "compare",
                "preview",
                "init",
                "render",
                "write",
                "storyboard",
                "looks",
                "frame",
                "survey",
                "bake",
                "photon_create",
                *handoff.DIRECTORIES,
            ):
                required.append("output")
        for key in handoff.FILES.get(action, ()):
            args[key] = PATH
            if key == "structure" and action == "plan":
                required.append(key)
        if action == "compare":
            args["reference"] = PATH
            required.append("reference")
        if action in ("render", "storyboard", "compare", "looks"):
            args["image"] = {"type": "boolean", "description": "Include a PNG content block, up to 3 MiB."}
        if action in {"patch", "restore"}:
            p = "changes" if action == "patch" else "revision"
            args.update({"expect": STR, "dry_run": BOOL, p: OBJECT if p == "changes" else STR})
            required.append(p)
        option_schema = options(studio, action)
        if option_schema["properties"]:
            args["options"] = option_schema
            if option_schema["required"]:
                required.append("options")
        out.append(
            {
                "name": studio + "_" + action,
                "description": descriptions[action],
                "inputSchema": {
                    "type": "object",
                    "properties": args,
                    "required": required,
                    "additionalProperties": False,
                },
                "annotations": {
                    "readOnlyHint": simple,
                    "destructiveHint": action in {"patch", "restore"},
                    "openWorldHint": False,
                },
            }
        )
    return out


def resolve(root, name):
    if not isinstance(name, str) or not name or ":" in name or "\0" in name or PureWindowsPath(name).drive:
        raise StudioError("Expected a project-relative path")
    name = Path(name)
    if name.is_absolute() or ".." in name.parts:
        raise StudioError("Path outside the project root")
    path = (root / name).resolve()
    if path == root or root not in path.parents:
        raise StudioError("Path outside the project root")
    return path


def call(project, root, name, args):
    defs = {item["name"]: item["inputSchema"] for item in tools(project.studio)}
    if not isinstance(name, str) or name not in defs:
        raise StudioError("No such tool")
    spec = defs[name]
    try:
        validate(args, spec)
    except StudioError as exc:
        if error := argument_error(name, spec, args):
            raise StudioError(error["message"], exc.field) from exc
        raise
    verb = name[len(project.studio) + 1 :]
    opts = dict(args.get("options", {}))
    inputs = {}
    for key in ("source", "output", "reference", *handoff.FILES.get(verb, ())):
        if key not in args:
            continue
        path = resolve(root, args[key])
        ext = ".zip" if key == "source" and verb in ("link", "pack") else ".json"
        if verb == "atlas" and key == "raw":
            ext = ".raw"
        if verb == "atlas" and key == "source":
            if path.suffix.lower() not in (".json", ".nbt", ".nfm"):
                raise StudioError("Expected .nfm, .nbt or .json", key)
            ext = None
        if (verb == "fixed" and key in ("source", "structure")) or (verb == "partition" and key == "source"):
            ext = ".nbt"
        if key == "output":
            if verb in {"render", "looks", "compare", "storyboard"}:
                ext = ".png"
            if verb == "preview":
                ext = ".html"
            if verb == "bake":
                ext = ".vfxclip"
            if verb == "build" or verb in handoff.DIRECTORIES:
                ext = None
        if verb.startswith("photon_") and ext is not None:
            allowed = (".fx", ".fxproj")
            if verb in ("photon_build", "photon_create") or key == "output" and verb == "photon_inspect":
                allowed = (".json",) if verb == "photon_inspect" else (*allowed, ".json")
            if path.suffix.lower() not in allowed:
                raise StudioError("Expected " + " or ".join(allowed), key)
            ext = None
        if ext is not None and path.suffix.lower() != ext:
            raise StudioError("Expected " + ext + " path", key)
        inputs[key] = path
    if "reference" in opts or "source" in opts or "output" in opts:
        raise StudioError("File paths go in top-level arguments")
    if verb == "probe":
        path = resolve(root, args["image"])
        if path.suffix.lower() != ".png":
            raise StudioError("Expected PNG")
        result = project(inputs["source"]).probe(path, args["pixel"], args.get("radius", 5))
    elif verb == "read":
        src = project(inputs["source"])
        src.validate()
        doc = src.doc
        result = {"revision": revision(doc)}
        if "track" in args:
            result["track"] = next((t for t in doc["tracks"] if t["id"] == args["track"]), None)
            if result["track"] is None:
                raise StudioError("No track with that ID", "track")
        else:
            result["document"] = doc
    elif verb == "write":
        result = project(args["document"]).write(inputs["output"])
    else:
        if verb in {"patch", "restore"}:
            opts = {k: v for k, v in args.items() if k not in inputs}
            opts.setdefault("dry_run", True)
        if "reference" in inputs:
            opts["reference"] = inputs.pop("reference")
        result = dispatch(project, {"action": verb, "options": opts, **inputs})
    body = encode(result)
    if len(body.encode()) > 512 * 1024:
        raise StudioError("Reply exceeds 512 KiB. Request a smaller sample or use an output path.")
    content = [{"type": "text", "text": body}]
    if args.get("image") is True and inputs["output"].stat().st_size <= 3 * MB:
        content.append(
            {
                "type": "image",
                "data": base64.b64encode(inputs["output"].read_bytes()).decode(),
                "mimeType": "image/png",
            }
        )
    return {"isError": False, "content": content}


def serve(project, root):
    root = root.resolve()
    if not root.is_dir():
        raise StudioError("MCP root must be an existing directory")
    catalog = tools(project.studio)

    def call_tool(req):
        params = req.get("params", {})
        result = call(project, root, params["name"], params.get("arguments", {}))
        return transport.success(req["id"], result)

    def receive(req):
        return transport.respond(req, server=project.studio + "studio", tools=catalog, call_tool=call_tool)

    transport.serve_stdio(receive)
