"""Commands to import, split and recombine local entity resources."""

from __future__ import annotations

from pathlib import Path

from . import assets, imports, parts, workspace
from .schema import read, require

COMMANDS = {
    "java-motion",
    "capture-clip",
    "repair-molang",
    "scan",
    "import",
    "extract",
    "attach",
    "add-clip",
    "export-gecko",
    "edit",
}


def register(sub):
    for command in ("java-motion", "capture-clip", "repair-molang"):
        p = sub.add_parser(
            command,
            help={
                "java-motion": "Translate simple Java helper calls to a motion graph",
                "capture-clip": "Convert a PoseRecorder capture to a clip",
                "repair-molang": "Restore skipped dynamic axes in a separate source copy",
            }[command],
        )
        p.add_argument("id")
        if command != "repair-molang":
            p.add_argument("input", type=Path)
        p.add_argument("--out", type=Path)
        if command == "java-motion":
            p.add_argument("--clip", default="idle")
            p.add_argument("--map", action="append")
            p.add_argument("--strict", action="store_true")
        elif command == "capture-clip":
            p.add_argument("--loop", action="store_true")
    p = sub.add_parser(
        "edit", help="Apply clip, key, socket, volume, combat and cue edits together"
    )
    p.add_argument("id")
    p.add_argument("file", type=Path)
    p.add_argument("--expect", required=True)
    p = sub.add_parser(
        "scan", help="List local Mod models, animation files and textures"
    )
    p.add_argument("input", type=Path)
    p = sub.add_parser(
        "import",
        help="Import from an authorized resource directory, JAR, ZIP, model source or class",
    )
    p.add_argument("input", type=Path)
    p.add_argument("id")
    for flag in ("model", "texture", "glow", "animation", "geometry", "method"):
        p.add_argument("--" + flag)
    p.add_argument("--strict", action="store_true")
    p.add_argument("--dry-run", action="store_true")
    p = sub.add_parser(
        "extract", help="Save a bone subtree or a selection of cubes to *.part.json"
    )
    p.add_argument("id")
    p.add_argument("bone")
    p.add_argument("--boxes", type=int, nargs="+")
    p.add_argument("--single", action="store_true")
    p.add_argument("--out", type=Path)
    p = sub.add_parser("attach", help="Attach a portable subtree to another rig")
    p.add_argument("id")
    p.add_argument("part", type=Path)
    p.add_argument("--parent")
    p.add_argument("--prefix", default="")
    p.add_argument("--pivot", nargs=3, type=float)
    p.add_argument("--map", action="append", help="source=target animation")
    p.add_argument("--new-clips", action="store_true")
    p.add_argument("--signals", action="store_true")
    p.add_argument("--expect", required=True)
    p = sub.add_parser(
        "add-clip",
        help="Append a new clip without replacing existing tracks or geometry",
    )
    p.add_argument("id")
    p.add_argument("label")
    p.add_argument("file", type=Path)
    p.add_argument("--events", type=Path)
    p.add_argument("--expect", required=True)
    p = sub.add_parser(
        "export-gecko",
        help="Repackage original model and texture with additional animations",
    )
    p.add_argument("id")
    p.add_argument(
        "--clip", action="append", required=True, help="local=animation.model.move"
    )
    p.add_argument("--out", type=Path)


def mapping(items):
    result = {}
    for pair in items or []:
        k, eq, v = pair.partition("=")
        require(eq and k and v and k not in result, "Use one source=target per mapping")
        result[k] = v
    return result


def execute(a):
    op = a.command
    if op == "edit":
        from . import edits

        return edits.apply(a.id, a.expect, read(a.file))
    if op in ("java-motion", "capture-clip", "repair-molang"):
        from . import java_motion
        from .schema import encode, validate

        data = workspace.source(a.id)
        if op == "java-motion":
            doc, summary = java_motion.translate(
                data,
                java_motion.read_java(a.input),
                mapping=mapping(a.map),
                clip=a.clip,
                strict=a.strict,
            )
        elif op == "capture-clip":
            doc = java_motion.captured_clip(data, read(a.input), loop=a.loop)
            key = "captured"
            while key in data["clips"]:
                key += "_"
            validate({**data, "clips": {**data["clips"], key: doc}})
            summary = {"length": doc["length"], "bones": list(doc["tracks"])}
        else:
            doc, summary = imports.recover_molang(data)
        if a.out:
            a.out.parent.mkdir(parents=True, exist_ok=True)
            with a.out.open("xb") as f:
                f.write(encode(doc))
        return {**summary, "file": str(a.out) if a.out else None}
    if op == "scan":
        return assets.scan(a.input)
    if op == "import":
        return imports.create(
            a.input,
            a.id,
            model=a.model,
            texture=a.texture,
            animation=a.animation,
            glow=a.glow,
            geometry=a.geometry,
            method=a.method,
            strict=a.strict,
            dry_run=a.dry_run,
        )
    if op == "extract":
        return parts.export(
            workspace.source(a.id), a.bone, out=a.out, single=a.single, boxes=a.boxes
        )
    if op == "attach":
        return parts.insert(
            a.id,
            a.expect,
            read(a.part),
            a.parent,
            prefix=a.prefix,
            pivot=a.pivot,
            clip_map=mapping(a.map),
            new_clips=a.new_clips,
            signals=a.signals,
        )
    if op == "add-clip":
        return imports.append_clip(
            a.id, a.expect, a.label, read(a.file), read(a.events) if a.events else None
        )
    if op == "export-gecko":
        return imports.export_gecko(workspace.source(a.id), mapping(a.clip), out=a.out)
    raise ValueError(op)
