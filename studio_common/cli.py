"""Agent-facing commands. Each invocation writes one UTF-8 JSON response."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

from . import handoff
from .options import check_options
from .project import StudioError, loads, read, save


def guide(studio):
    shared = {
        "guide": "list commands, units and preset IDs",
        "init": "create an editable source from a preset",
        "validate": "validate and return the exact revision",
        "inspect": "query a tick or world position",
        "patch": "edit fields by dotted path or JSON pointer, dry-run first",
        "restore": "recover a previous version",
        "history": "list revision ids",
        "analyze": "structured diagnostics for the entire project",
        "render": "PNG plus a JSON sidecar with camera and evidence",
        "probe": "trace one original render pixel to effect tracks or terrain",
        "compare": "matched-camera side-by-side review and pixel differences",
        "preview": "self-contained offline HTML editor",
        "build": "new folder with source, editor, analysis and integrity manifest",
        "request": "read a request object from stdin or JSON",
        "mcp": "local, rooted MCP server over stdio",
    }
    extras = (
        {
            "storyboard": "render selected ticks into a contact sheet",
            "frame": "sample a full motion frame",
            "markers": "return events in (after, through]",
            "bake": "write a camera-independent binary clip for the Java 21 reader",
        }
        if studio == "vfx"
        else {
            "survey": "batch reference seeds, keep all failures",
            "layers": "list observable layers",
            "grid": "export or inspect sampled columns",
            "review": "wrap a read-only grid with an editable camera, environment and view",
            "looks": "render a contact sheet of environment settings",
        }
    )
    return {
        "studio": studio,
        "actions": {**shared, **extras, **handoff.ACTIONS[studio]},
        "presets": ["garden", "sword", "portal"] if studio == "vfx" else ["ridge", "sky", "caves", "arches"],
        "edit": {"vfx": "tracks.vines.count=8", "world": "terrain.erosion=0.75"}[studio],
        "units": "1 block, Y up, 20 ticks/second",
        "source": "UTF-8 JSON. --set uses JSON values. Write to a fresh path or supply --expect for in-place edits.",
        **(
            {
                "photon": {
                    "version": "Photon 2.2.14 / NBT 10",
                    "source": "Native .fx / .fxproj, new outputs only",
                    "create": {
                        "id": "web:reef/spray",
                        "emitters": [
                            {
                                "name": "spray",
                                "shape": "cone",
                                "count": 64,
                                "speed": [3, 7],
                                "color": "#80ffff",
                            }
                        ],
                    },
                    "patch": {"changes": {"spray.speed": [4, 9], "spray.color": "#ffa663"}, "dry_run": True},
                    "units": "duration, delay, lifetime in ticks, rate per tick, speed in blocks/s, orbit in rad/s",
                }
            }
            if studio == "vfx"
            else {}
        ),
        "display": "The preview runs locally in a WebGL 2 browser. Automatic capture uses Node + Playwright.",
    }


def parser(studio):
    effects = studio == "vfx"
    name = "VFXStudio" if effects else "WorldStudio"
    cli = argparse.ArgumentParser(prog="python -m " + name)
    cli.add_argument("--pretty", action="store_true", help="indent the JSON reply")
    commands = cli.add_subparsers(dest="action", required=True)
    commands.add_parser("guide", help="list commands, units and preset IDs")
    commands.add_parser("mcp", help="start MCP over stdio").add_argument("--root", required=True)
    req = commands.add_parser("request")
    req.add_argument("payload", nargs="?", default="-", help="JSON file or stdin")
    init = commands.add_parser("init")
    init.add_argument("output", help="new source file")
    init.add_argument("--preset", choices=guide(studio)["presets"])
    init.add_argument("--id")
    init.add_argument("--seed")
    if effects:
        photon = commands.add_parser("photon_create", help=guide(studio)["actions"]["photon_create"])
        photon.add_argument("output")
        photon.add_argument("--id")
        photon.add_argument("--emitters", help="JSON array of Photon emitter descriptions")
    actions = list(guide(studio)["actions"])
    for verb in actions:
        if verb in ("guide", "request", "mcp", "init", "photon_create"):
            continue
        p = commands.add_parser(verb, help=guide(studio)["actions"][verb])
        p.add_argument("source", nargs="?" if verb == "beam" else None)
        if verb in handoff.ACTIONS[studio]:
            p.add_argument("--out", "-o", dest="output", required=verb in handoff.DIRECTORIES)
            handoff.arguments(p, verb)
            continue
        if verb == "compare":
            p.add_argument("reference", help="candidate B. The first source supplies the camera.")
        if verb in ("patch", "restore"):
            p.add_argument("--expect", help="current revision or an unambiguous prefix")
            p.add_argument("--dry-run", action="store_true")
        if verb == "patch":
            p.add_argument("--set", action="append", required=True, metavar="PATH=JSON")
        if verb == "restore":
            p.add_argument("revision")
        if verb == "probe":
            p.add_argument("--image", required=True)
            p.add_argument("--pixel", required=True, type=int, nargs=2, metavar=("X", "Y"))
            p.add_argument("--radius", type=int, default=5)
        if verb not in ("validate", "history", "probe"):
            p.add_argument(
                "--out",
                "-o",
                dest="output",
                required=verb
                in ("build", "preview", "render", "storyboard", "compare", "looks", "grid", "review", "bake"),
            )
        if verb == "bake":
            p.add_argument("--substeps", type=int, default=1)
        if effects and verb in ("frame", "inspect", "render", "compare"):
            p.add_argument("--tick", type=float)
        if effects and verb in ("frame", "inspect", "render", "analyze", "storyboard", "compare"):
            p.add_argument("--solo")
            p.add_argument("--mute", nargs="+")
        if effects and verb in ("frame", "inspect"):
            p.add_argument("--anchors", help="JSON file containing runtime anchor coordinates")
        if effects and verb == "inspect":
            p.add_argument("--count", type=int, default=3)
        if effects and verb == "analyze":
            p.add_argument("--stride", type=int)
        if verb == "markers":
            p.add_argument("--after", type=float)
            p.add_argument("--through", type=float)
        if verb == "storyboard":
            p.add_argument("--ticks", nargs="+", type=float)
            p.add_argument("--frames", type=int, help="evenly spaced frames")
        if verb in ("storyboard", "render", "compare", "looks"):
            for key in ("width", "height", "columns"):
                p.add_argument("--" + key, type=int)
            p.add_argument("--camera", help="camera JSON or an earlier render sidecar")
            if effects:
                p.add_argument("--stage", choices=["altar", "grid", "empty"])
                p.add_argument("--bloom", type=float)
            else:
                p.add_argument("--mode", choices=["terrain", "map", "slice", "noise"])
                p.add_argument("--layer", dest="primary")
                p.add_argument("--overlay")
                p.add_argument("--amount", type=float)
                p.add_argument("--cut", type=float)
                p.add_argument("--cap", type=int)
                p.add_argument("--vertical", type=float)
                p.add_argument("--axis", choices=["x", "z"])
                p.add_argument("--slice", type=int, help="cross-section index, starting at 0")
                for key in ("shade", "contours", "structures", "reach", "pins", "trees", "raw"):
                    p.add_argument("--" + key, action=argparse.BooleanOptionalAction)
        if not effects and verb == "inspect":
            p.add_argument("--pos", nargs=2, type=int, help="X Z")
            p.add_argument("--y", type=int)
        if verb == "looks":
            p.add_argument("--environments", required=True, help="JSON array of environment overrides")
        if verb == "survey":
            p.add_argument("--count", type=int, default=50)
            p.add_argument("--seeds", nargs="+")
    return cli


def arguments(args):
    opts = {
        k: v
        for k, v in vars(args).items()
        if v is not None and k not in {"action", "pretty", "source", "output"}
    }
    if "emitters" in opts:
        opts["emitters"] = loads(opts["emitters"])
    if "set" in opts:
        fields = {}
        for item in opts.pop("set"):
            k, sep, raw = item.partition("=")
            if not sep or k in fields:
                raise StudioError("Expected unique --set PATH=JSON")
            fields[k] = loads(raw)
        opts["changes"] = fields
    for k in ("camera", "anchors", "environments"):
        if k in opts:
            data = read(opts[k])
            opts[k] = data["camera"] if k == "camera" and "camera" in data else data
    view = {}
    for k in (
        "primary",
        "overlay",
        "amount",
        "cut",
        "cap",
        "axis",
        "slice",
        "shade",
        "contours",
        "structures",
        "pins",
        "trees",
        "vertical",
        "reach",
    ):
        if k in opts:
            view[k] = opts.pop(k)
    if view:
        opts["view"] = view
    paths = {k: opts.pop(k) for k in handoff.FILES.get(args.action, ()) if k in opts}
    return {
        "action": args.action,
        "source": getattr(args, "source", None),
        **paths,
        "output": getattr(args, "output", None),
        "options": opts,
    }


def dispatch(project, request):
    if not isinstance(request, dict) or not isinstance(request.get("action"), str):
        raise StudioError("Expected a request with a string action")
    if set(request) - {"source", "action", "options", "output", *handoff.FILES.get(request["action"], ())}:
        raise StudioError("Expected action, source, options, output")
    verb = request.get("action")
    if verb not in guide(project.studio)["actions"] or verb in ("request", "mcp"):
        raise StudioError("Unknown request action")
    if not isinstance(request.get("options", {}), dict):
        raise StudioError("Expected an object", "options")
    opts = dict(request.get("options", {}))
    source = request.get("source")
    output = request.get("output")
    if verb == "guide":
        return guide(project.studio)
    if verb in handoff.ACTIONS[project.studio]:
        if not source and verb != "photon_create" and not (verb == "beam" and opts.get("describe")):
            raise StudioError("An exchange source is required", "source")
        files = {k: request[k] for k in handoff.FILES.get(verb, ()) if k in request}
        return handoff.dispatch(project.studio, verb, source, output, opts, files)
    if verb not in ("patch", "probe", "restore"):
        fields = {k: v for k, v in opts.items() if not (verb == "compare" and k == "reference")}
        check_options(project.studio, verb, fields)
    if verb == "init":
        value = project.example(**opts)
        return value.write(output) if output else value.doc
    if not source:
        raise StudioError("Expected a source document")
    if (
        verb in ("preview", "render", "looks", "compare", "storyboard", "build", "review", "bake")
        and not output
    ):
        raise StudioError(f"{verb} requires an output path")
    p = project(source)
    if verb == "review":
        return p.review().write(output)
    if verb == "bake":
        return p.bake(output, **opts)
    if verb in {"validate", "history", "probe"}:
        return getattr(p, verb)(**opts)
    if verb in {"patch", "restore", "build", "preview"}:
        if verb in {"patch", "restore"}:
            if verb == "restore":
                opts["prefix"] = opts.pop("revision")
            return getattr(p, verb)(output=output, **opts)
        return getattr(p, verb)(output)
    if verb in {"render", "looks", "compare", "storyboard"}:
        if verb == "compare":
            opts["reference"] = project(opts["reference"])
        if verb == "storyboard":
            n = opts.pop("frames", 12)
            if not 2 <= n <= 48:
                raise StudioError("Use 2 to 48 frames")
            length = p.doc["duration"]
            opts.setdefault("ticks", [round(i * length / (n - 1), 2) for i in range(n)])
        if verb == "looks":
            opts["mode"] = "terrain"
            if "environments" not in opts:
                raise StudioError("Expected a list of environments")
        return p.render(output, **opts)
    result = p.request(verb, **opts)
    if not output:
        return result
    save(output, result)
    return {
        "output": str(Path(output).absolute()),
        "revision": p.revision,
        "summary": result.get("summary") if isinstance(result, dict) else None,
    }


def main(project):
    for stream in (sys.stdout, sys.stdin):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    args = parser(project.studio).parse_args()
    try:
        if args.action == "mcp":
            from .mcp import serve

            return serve(project, Path(args.root))
        if args.action == "request":
            req = loads(sys.stdin.read()) if args.payload == "-" else read(args.payload)
        else:
            req = arguments(args)
        result = dispatch(project, req)
        print(
            json.dumps(
                {"ok": True, "result": result},
                ensure_ascii=False,
                allow_nan=False,
                indent=2 if args.pretty else None,
            )
        )
    except (
        ValueError,
        TypeError,
        KeyError,
        OverflowError,
        OSError,
        RecursionError,
        subprocess.TimeoutExpired,
    ) as exc:
        print(
            json.dumps(
                {
                    "ok": False,
                    "error": str(exc),
                    "field": getattr(exc, "field", None),
                    "details": getattr(exc, "details", None),
                },
                ensure_ascii=False,
                default=str,
            )
        )
        raise SystemExit(2) from exc
