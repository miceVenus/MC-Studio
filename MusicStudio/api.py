"""One operation catalog for direct calls, the CLI, the guide and MC Studio's MCP server."""

import math
import re
from pathlib import Path

from studio_common.project import loads
from studio_common.tool_help import argument_error

from . import engine, media

FIELDS = {
    "source": {"type": "string", "description": "Project ID or workspace-relative .muser.json file"},
    "reference": {"type": "string", "description": "Optional A mix. The source becomes B."},
    "output": {"type": "string", "description": "New workspace-relative destination. No overwrite."},
    "document": {
        "type": "object",
        "description": "Native muser JSON. Clip files are relative to the new score.",
    },
    "full": {"type": "boolean", "description": "Include the native document for editing"},
    "tempo": {"type": "number", "minimum": 30, "maximum": 240, "description": "Initial BPM (default 90)"},
    "audio": {"type": "boolean", "description": "Measure each section's audio in addition to note analysis"},
    "tail": {
        "type": "number",
        "minimum": 0,
        "maximum": 30,
        "description": "Extra tail in seconds (default 0)",
    },
    "event": {"type": "string", "description": "Sound event namespace:key (default mcstudio:<project>)"},
    "kind": {"type": "string", "enum": ["instruments", "effects"]},
    "item": {"type": "string", "description": "Optional built-in name for a detailed parameter schema"},
}

TOOLS = []
EXAMPLES = {}


def operation(name, description, example, required=(), optional=(), *, writes=False):
    tool = "music_" + name
    EXAMPLES[tool] = example
    TOOLS.append(
        {
            "name": tool,
            "description": description,
            "annotations": {"readOnlyHint": not writes, "destructiveHint": False, "openWorldHint": False},
            "inputSchema": {
                "type": "object",
                "additionalProperties": False,
                "required": list(required),
                "properties": {field: FIELDS[field] for field in (*required, *optional)},
            },
        }
    )


operation("doctor", "Check the local muser and FFmpeg installation.", {})
operation(
    "catalog",
    "List built-ins or inspect one instrument/effect.",
    {"kind": "effects", "item": "reverb"},
    ("kind",),
    ("item",),
)
operation(
    "new",
    "Create a one-bar sound check. Output accepts an ID or new .muser.json path.",
    {"output": "cue", "tempo": 90},
    ("output",),
    ("tempo",),
    writes=True,
)
operation(
    "inspect",
    "Read score metadata and verify local audio references without running muser.",
    {"source": "cue", "full": True},
    ("source",),
    ("full",),
)
operation(
    "write",
    "Validate an edited native score and save a new version. Output accepts an ID or a file.",
    {"output": "cue-v2", "document": engine.starter("cue-v2", 75)},
    ("output", "document"),
    writes=True,
)
operation("validate", "Check the score and its audio assets with muser.", {"source": "cue"}, ("source",))
operation(
    "analyze",
    "Inspect musical sections, with optional audio analysis.",
    {"source": "cue", "audio": True},
    ("source",),
    ("audio",),
)
operation(
    "mix_report",
    "Measure LUFS, peaks and mix warnings across tracks, buses and master.",
    {"source": "cue"},
    ("source",),
    ("tail",),
)
operation(
    "render",
    "Render 48 kHz stereo. Output accepts WAV, MP3, FLAC or OGG. Defaults to out/music/<id>.wav.",
    {"source": "cue", "output": "out/music/cue.wav"},
    ("source",),
    ("output", "tail"),
    writes=True,
)
operation(
    "preview",
    "Write a self-contained HTML player, optionally with an A/B reference.",
    {"source": "cue", "output": "out/music/cue.html"},
    ("source",),
    ("output", "reference", "tail"),
    writes=True,
)
operation(
    "export",
    "Stage a Minecraft assets directory with streaming Vorbis and sounds.json.",
    {"source": "cue", "event": "demo:house", "output": "out/music/house-assets"},
    ("source",),
    ("output", "event", "tail"),
    writes=True,
)
SCHEMAS = {tool["name"]: tool["inputSchema"] for tool in TOOLS}


def _execute(root, action, args):
    if action == "doctor":
        version = engine.command(engine.binary(), "--version", timeout=10)
        ffmpeg = engine.command(media.ffmpeg(), "-version", timeout=10).splitlines()[0]
        return {"muser": version, "ffmpeg": ffmpeg, "sampleRate": engine.RATE}
    if action == "catalog":
        item = args.get("item")
        if item is not None and not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]*", item):
            raise ValueError("Use a built-in name, e.g. synth.fm")
        if item:
            return {"item": loads(engine.muser(args["kind"], item, "--json"))}
        entries = loads(engine.muser(args["kind"], "--json"))
        return {"kind": args["kind"], "names": [entry["name"] for entry in entries]}
    if action in ("new", "write"):
        return engine.create(root, **args)

    score = engine.load(root, args.pop("source"))
    path, doc, info = score
    if action == "inspect":
        return {**info, **({"document": doc} if args.get("full") else {})}
    if action == "validate":
        return {**info, "validation": engine.muser("validate", path)}
    if action == "analyze":
        flags = ["--audio"] if args.get("audio") else []
        return {"source": info["source"], "analysis": engine.report("analyze", path, *flags)}
    if action == "mix_report":
        mix = engine.report(
            "mix-report", path, "--sample-rate", str(engine.RATE), "--tail", str(args.get("tail", 0))
        )
        return {"source": info["source"], "report": mix}
    return media.produce(root, action, score, **args)


def run(root, name, arguments):
    if name not in SCHEMAS or not isinstance(arguments, dict):
        return {
            "ok": False,
            "error": {"code": "invalid_arguments", "message": "Unknown tool or invalid arguments"},
        }
    if error := argument_error(name, SCHEMAS[name], arguments):
        return {"ok": False, "error": {**error, "example": EXAMPLES[name]}}
    try:
        if not all(math.isfinite(arguments.get(k, 0)) for k in ("tail", "tempo")):
            raise ValueError("Numeric arguments must be finite")
        root = Path(root).resolve(strict=True)
        if not root.is_dir():
            raise ValueError("Expected an existing workspace directory")
        return {"ok": True, **_execute(root, name.removeprefix("music_"), dict(arguments))}
    except (ImportError, OSError, ValueError, TypeError, KeyError, RuntimeError, OverflowError) as exc:
        return {"ok": False, "error": {"code": "music_error", "tool": name, "message": str(exc)}}
