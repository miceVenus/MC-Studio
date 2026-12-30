"""Data-only adapter for the shared exchange files. No game or GUI process required."""

from __future__ import annotations

from pathlib import Path

from .exchange import checked_document, local
from .project import MB, ROOTS, StudioError, node_request, read, save

ACTIONS = {
    "vfx": {
        "beam": "Inspect or sample a vfx-beam/1 HelixBeam. Use describe for schema, ticks for ordered or fractional world-space samples.",
        "beam_preview": "Export offline beam frames and Java player. Verify compares the exported Java 21 geometry and its projected pixels.",
        "visibility": "Check vfx-sight/1 first-person warning captures, compare synchronized on/off/on frames, export interactive local evidence. Requires JDK 21.",
        "player": "Export one NeoForge 1.21.1 player for vfx/1, vfx-beam/1, compiled MC Studio beam schedules, inline catalogs or vfx-player-pack/1. Includes telegraphs and optional EntityStudio sockets.",
        "link": "Verify interface.zip. Optional clip, stage and tick yield ordered FX, sockets and world-space contacts.",
        "pack": "Bake an EntityStudio exchange package and optional editor.json into a new runtime directory.",
        "streams": "Build a vfx-flow-project/1 against verified placements. Return a new runtime directory.",
        "photon_create": "Create a native Photon 2.2.14 .fx, .fxproj or editable JSON from emitters. Omit emitters for a working burst.",
        "photon_inspect": "Inspect a native .fx or .fxproj, its emitters and revision. Optional path is a typed NBT JSON pointer.",
        "photon_patch": "Edit a .fx or .fxproj into a new file. Changes use emitterName.field (spray.speed, spray.color) or existing NBT /pointers.",
        "photon_build": "Export vfx-photon/1, vfx-photon-pack/1, .fx or .fxproj to new assets and projects folders with SHA-256 manifest.",
    },
    "world": {
        "arena": "Compile world-arena/1 placement and collision predictions. Optional cover is blockstudio.arena/1. Readback and baseline are frozen world-readback/1 indexes. Layout adds BlockStudio NBT. Offline only.",
        "atlas": "Build world-tiles/2 from NFM1, author JSON with raw uint16 data or fixed NBT. Optional metadata + raw resolve NFM templates. Writes overview.html.",
        "voxel": "Inspect an atlas revision. Use at=[x,y,z] for a world voxel or sight=ID for a registered sight line.",
        "edit": "Move, set or fill atlas cells in world coordinates. Supply edits JSON or options.patch with ops. Omit output to preview affected chunks and tests. Saving needs expect and a sibling JSON path.",
        "export_atlas": "Publish an atlas as a lossless NFM or little-endian RAW + JSON in a new directory.",
        "partition": "Partition compact map NBT into compressed 16x16 tiles. Optional settings JSON and previous tile index.",
        "window": "Read an inclusive [x0,z0,x1,z1] crop from world-tiles/1 or /2. Optional y_range and local settings. Export an offline slice viewer.",
        "diff": "Check a world-readback/1 manifest against a world-designs/1 catalog, structures, routes, liquid and occupancy rules. Optional previous diff report.",
        "fixed": "Import a compact ZXY palette .nbt, inspect 3D components, placements and anchors, export dimension data and an offline slice viewer.",
        "source": "Verify web-grid-source/1 and its grid. Reject a wrong seed, dimension or hash and preserve missing columns.",
        "site": "Recompute a web-placement/1. Return conflict cells, unknowns and optional marker or path coordinates.",
        "plan": "Audit world-site/1 against a structure bundle. Save the plan, problems, projections and offline editor.",
    },
}
# These names are top-level, operator-selected paths. Everything in options is data only.
FILES = {
    "beam": ("capture",),
    "arena": ("readback", "baseline", "cover"),
    "atlas": ("raw", "metadata", "settings", "checks"),
    "edit": ("edits", "checks"),
    "window": ("settings",),
    "link": ("editor",),
    "pack": ("editor",),
    "plan": ("structure", "terrain", "receipt"),
    "fixed": ("settings", "structure"),
}
FILES.update(partition=("settings", "previous"), diff=("design", "previous"))
DIRECTORIES = {
    "arena",
    "atlas",
    "export_atlas",
    "plan",
    "pack",
    "streams",
    "photon_build",
    "player",
    "fixed",
    "partition",
    "window",
    "diff",
    "visibility",
    "beam_preview",
}


def arguments(parser, verb):
    if verb == "arena":
        parser.add_argument("--case", help="flat, a terrain variant or (with --cover) wall, slit or dynamic")
        parser.add_argument("--layout", action="store_true", help="export a GameBridge-compatible layout")
    if verb in ("beam", "beam_preview"):
        parser.add_argument("--ticks", nargs="+", type=float)
        if verb == "beam":
            parser.add_argument("--describe", action="store_true")
            parser.add_argument("--detail", action="store_true")
        else:
            parser.add_argument("--verify", action="store_true")
    if verb == "voxel":
        parser.add_argument("--at", type=int, nargs=3)
        parser.add_argument("--sight")
    if verb == "edit":
        parser.add_argument("--expect")
        parser.add_argument("--layout", action="store_true")
        parser.add_argument("--trace", action="store_true")
    if verb == "export_atlas":
        parser.add_argument("--kind", choices=("nfm", "raw"))
    if verb == "window":
        parser.add_argument("--bounds", type=int, nargs=4, required=True)
        parser.add_argument("--y-range", type=int, nargs=2)
    if verb == "player":
        parser.add_argument("--package")
        parser.add_argument("--sync-track")
        parser.add_argument("--event-ticks", type=int)
        parser.add_argument("--entitystudio", action="store_true")
        parser.add_argument("--substeps", type=int)
    if verb == "photon_build":
        parser.add_argument("--id")
    if verb == "photon_inspect":
        parser.add_argument("--path")
    if verb == "photon_patch":
        parser.add_argument("--expect")
        parser.add_argument("--set", action="append", required=True, metavar="KEY=JSON")
        parser.add_argument("--dry-run", action="store_true")
    for k in FILES.get(verb, ()):
        parser.add_argument("--" + k, required=k == "structure" and verb == "plan")
    if verb == "link":
        parser.add_argument("--entity")
        parser.add_argument("--revision")
        parser.add_argument("--clip")
        parser.add_argument("--stage", type=int)
        parser.add_argument("--tick", type=float)
        for k in ("feet", "aim"):
            parser.add_argument("--" + k, nargs=3, type=float)
        parser.add_argument("--yaw", type=float)
    if verb == "pack":
        parser.add_argument("--substeps", type=int, default=3)
    if verb == "site":
        parser.add_argument("--instance")
        parser.add_argument("--uid", help="Local marker or path UID")
        parser.add_argument("--limit", type=int, default=50)
    if verb == "source":
        parser.add_argument("--dimension")
        parser.add_argument("--seed")


def _link(verb, source, output, files, options):
    if source.suffix.lower() != ".zip" or not source.is_file() or source.stat().st_size > 32 * MB:
        raise StudioError("Expected an interface.zip of at most 32 MiB", "source")
    editor = files.get("editor")
    if editor:
        checked_document(editor, "web-vfx-session/1")
    return node_request(
        ROOTS["vfx"] / "query.cjs",
        {
            "action": verb,
            "source": str(source),
            "editor": str(editor) if editor else None,
            "output": str(output) if output else None,
            "options": options,
        },
    )


def _issues(report, limit=50):
    if type(limit) is not int or not 0 <= limit <= 500:
        raise StudioError("limit must be 0–500", "limit")
    return {
        **report,
        "issueCount": len(report["issues"]),
        "unknownCount": len(report["unknown"]),
        "issues": report["issues"][:limit],
        "unknown": report["unknown"][:limit],
    }


def _site(source, instance=None, uid=None, limit=50):
    from WorldStudio.placement import open_placement

    _, result = open_placement(source)
    doc = read(source)
    plans = [p for p in result["projections"] if instance is None or p["instanceId"] == instance]
    if not plans:
        raise StudioError("Unknown structure instance", "instance")
    out = {
        **_issues(result["report"], limit),
        "placementRevision": doc["revision"],
        "instances": [v for v in doc["instances"] if instance is None or v["instanceId"] == instance],
    }
    if uid:
        selected = []
        for p in plans:
            for group in ("markers", "paths"):
                items = p.get(group, [])
                if isinstance(items, dict):
                    items = items.values()
                for m in items:
                    if m.get("uid") == uid:
                        selected.append({"instanceId": p["instanceId"], "collection": group, **m})
        if not selected:
            raise StudioError("No marker or path matched the supplied UID", "uid")
        out["matches"] = selected
    return out


def dispatch(studio, verb, source, output, options, files):
    from .options import check_options

    check_options(studio, verb, options)
    if set(files) - set(FILES.get(verb, ())):
        raise StudioError("Unexpected exchange path")
    source = Path(source).resolve() if source else None
    output = Path(output).resolve() if output else None
    paths = {k: Path(v).resolve() for k, v in files.items()}
    if verb in DIRECTORIES and not output:
        raise StudioError("Select a new output directory")
    if output and output.exists():
        raise FileExistsError(output)
    if verb in ("beam", "beam_preview"):
        from VFXStudio.beam_preview import dispatch as beam

        return beam(verb, source, output, **paths, **options)
    if verb == "visibility":
        from VFXStudio.sight import evaluate

        return evaluate(source, output)
    if verb == "arena":
        from WorldStudio.arena_review import build

        return build(source, output, paths, **options)
    if verb == "atlas":
        from WorldStudio.atlas import create

        return create(source, output, paths)
    if verb == "edit":
        from WorldStudio.atlas_edit import edit

        return edit(source, output, paths, **options)
    if verb == "export_atlas":
        from WorldStudio.atlas import Atlas

        return Atlas(source).export(output, **options)
    if verb == "partition":
        from WorldStudio.regions import partition

        return partition(source, output, paths)
    if verb == "window":
        from WorldStudio.regions import window

        return window(source, output, **options, settings_file=paths.get("settings"))
    if verb == "diff":
        from WorldStudio.readback import audit

        return audit(source, output, paths)
    if verb == "fixed":
        from WorldStudio.fixed import build

        return build(source, output, paths)
    if verb == "player":
        from VFXStudio.player import build

        return build(source, output, **options)
    if verb.startswith("photon_"):
        from VFXStudio.photon import dispatch as photon

        return photon(verb, source, output, options)
    if verb == "voxel":
        from WorldStudio.atlas import Atlas

        result = Atlas(source).inspect(**options)
    elif verb in {"link", "pack"}:
        result = _link(verb, source, output, paths, options)
    elif verb == "streams":
        from VFXStudio.paths import build

        doc = checked_document(source, "vfx-flow-project/1")
        root = source.parent
        lines = [
            (local(root, v["placement"]), local(root, v["effect"]), v["activation"]) for v in doc["streams"]
        ]
        manifest = build(lines, output)
        result = {"revision": manifest["revision"], "lines": len(manifest["dependencies"])}
    elif verb == "plan":
        from WorldStudio.placement import pack

        if "structure" not in paths:
            raise StudioError("A verified structure folder or bundle.json is required", "structure")
        result = _issues(pack(paths.pop("structure"), source, output, **paths))
    elif verb == "source":
        from WorldStudio.bridge import verify

        result = verify(source, **options)
    elif verb == "site":
        result = _site(source, **options)
    else:
        raise StudioError("Unsupported exchange")
    if not output:
        return result
    if verb in DIRECTORIES:
        return {**result, "directory": str(output)}
    save(output, result)
    return {"output": str(output), "revision": result.get("revision", result.get("placementRevision"))}
