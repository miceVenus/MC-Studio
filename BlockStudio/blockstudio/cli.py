"""The agent interface. Every command emits exactly one UTF-8 JSON document."""

from __future__ import annotations

import argparse
import copy
import struct
import sys
import zipfile
from pathlib import Path

from . import __version__
from .build import build
from .catalog import Catalog
from .common import StudioError, dumps, integer, items, load, loads, mapping, require, save
from .compiler import compile_scene
from .config import profile, read_scene, starter
from .history import History
from .inspect import diff, inspect_scene
from .library import library, read_template
from .render import render
from .state import parse
from .templates import import_template


class Parser(argparse.ArgumentParser):
    def __init__(self, *args, **options):
        super().__init__(*args, allow_abbrev=False, **options)

    def error(self, message):
        raise StudioError("usage", message, hint=self.format_usage().strip())


def _profile(p, *, validate=False, assets=False):
    p.add_argument("--profile", help="JSON profile with catalog and assets paths relative to the profile")
    p.add_argument("--catalog", "-c", help="Registry JSON, reports/blocks.json, or a block ID list")
    if validate:
        p.add_argument("--strict", action="store_true", help="Require definitions for every used block state")
    if assets:
        p.add_argument(
            "--assets", action="append", help="Local resource root, JAR or ZIP (repeat for overlays)"
        )


def _inspect(p):
    p.add_argument(
        "--cells", action="store_true", help="Return a bounded page of placed blocks and explicit air"
    )
    p.add_argument("--offset", type=int, default=0)
    p.add_argument(
        "--world", action="store_true", help="Interpret --at, --region and --layer in world coordinates"
    )
    p.add_argument("--components", action="store_true", help="Report separate face-connected solids")
    p.add_argument("--at", type=int, nargs=3, metavar=("X", "Y", "Z"))
    p.add_argument("--layer", type=int, help="Y coordinate of an ASCII floor plan")
    p.add_argument("--region", type=int, nargs=6, metavar=("X0", "Y0", "Z0", "X1", "Y1", "Z1"))
    p.add_argument("--group", help="Only this group and its children")
    p.add_argument("--limit", type=int, default=32)


def _output(p, required=True):
    p.add_argument("--out", "-o", required=required, help="Destination file or directory")


def _java(p):
    p.add_argument("--bridge", help="BlockStudio bridge project directory")
    p.add_argument("--jdk", help="JDK 21 home")
    p.add_argument("--gradle-home")
    p.add_argument(
        "--mods",
        help="NeoForge mods directory. Runtime commands execute trusted JARs. Static scans read assets only.",
    )
    p.add_argument("--online", action="store_true", help="Allow Gradle to resolve missing dependencies")


def _runtime(args):
    return {k: getattr(args, k) for k in ("jdk", "gradle_home", "mods", "online", "bridge")}


def _legacy(p, default="none"):
    p.add_argument("--split", choices=("none", "component", "material", "layer", "island"), default=default)
    p.add_argument("--palette-index", type=int)
    p.add_argument("--assume-version", type=int, help="Only for unversioned templates")


def parser():
    root = Parser(prog="blockstudio", description="Agent-first Minecraft Java structure studio.")
    root.add_argument("--version", action="version", version=__version__)
    root.add_argument("--pretty", action="store_true", help="Indent JSON")
    subs = root.add_subparsers(dest="command", required=True)

    def sub(name, help):
        return subs.add_parser(name, help=help, description=help)

    p = sub("guide", "Discover the scene language, workflow, and starter JSON")
    p.add_argument(
        "--topic", help="manual, commands, python, nodes, mcp, analysis, a command name or an operation"
    )
    p = sub("request", "Execute one JSON command or an ordered batch of up to 256 commands")
    p.add_argument("file", nargs="?", default="-", help="Request JSON file or - for stdin")
    p = sub("init", "Create a small editable scene")
    p.add_argument("scene")
    p.add_argument("--id", required=True)
    p.add_argument("--size", nargs=3, default=(17, 12, 17), type=int)
    p = sub("import", "Disassemble an NBT template or JAR!entry.nbt, preserving the source data version")
    p.add_argument("scene")
    p.add_argument("--id", required=True)
    p.add_argument("--title")
    _legacy(p)
    _output(p)
    p = sub(
        "library", "Index templates inside JARs, directories or NBTs. With -o, import and verify round trips."
    )
    p.add_argument("archives", nargs="+")
    p.add_argument("--match", default="*", help="Case-sensitive glob over ID or JAR entry path")
    p.add_argument("--upgrade", action="store_true", help="Run a single DataFixer batch before import")
    p.add_argument("--limit", type=int, default=20)
    p.add_argument("--offset", type=int, default=0)
    _profile(p, validate=True)
    _output(p, required=False)
    _legacy(p, "component")
    _java(p)
    p = sub("voxelize", "Convert OBJ, glTF or GLB to editable material groups")
    p.add_argument("model")
    p.add_argument("--id", required=True)
    precision = p.add_mutually_exclusive_group()
    precision.add_argument("--resolution", type=int, help="Longest dimension in blocks. Default 48")
    precision.add_argument("--voxel-size", type=float, help="Model units per block")
    p.add_argument("--up", choices=("y", "z"), default="y")
    p.add_argument("--solid", action="store_true", help="Fill enclosed cells in a closed mesh")
    p.add_argument("--partial", action="store_true", help="Fit allowed slabs and stairs from eight subvoxels")
    choices = p.add_mutually_exclusive_group()
    choices.add_argument("--palette", help="Palette JSON array of block states or {state, color?, material?}")
    choices.add_argument("--block", action="append", help="Allowed block state (repeatable)")
    _profile(p, validate=True, assets=True)
    _output(p)
    p = sub("migrate", "Apply Minecraft DataFixer to an old template in a separate GameTest process")
    p.add_argument("scene")
    p.add_argument("--assume-version", type=int)
    _output(p)
    _java(p)
    p = sub("split", "Export on world chunk boundaries and verify the reassembled geometry from disk")
    p.add_argument("scene")
    p.add_argument("--height", type=int, help="Optional Y slice height. Disabled by default")
    _profile(p, validate=True)
    _output(p)
    p = sub("join", "Verify a layout and optionally reassemble its NBT or editable JSON")
    p.add_argument("layout")
    p.add_argument("--compare", help="Also compare against an original scene file")
    _profile(p, validate=True)
    _output(p, required=False)
    p = sub(
        "pick",
        "Query a rendered PNG's visible blocks, normals and generation sources. Pixel origin is top left.",
    )
    p.add_argument("image")
    p.add_argument("pixel", nargs="*", type=int)
    p.add_argument("--radius", type=int, default=1)
    p.add_argument("--cube", action="store_true")
    p.add_argument("--rect", type=int, nargs=4)
    p.add_argument("--project", type=int, nargs=3, metavar=("X", "Y", "Z"))
    p.add_argument("--world", action="store_true", help="Interpret --project as world coordinates")
    p.add_argument("--limit", type=int, default=16)
    p = sub("compare", "Compare visible surfaces in two renders from the same fixed camera")
    p.add_argument("before")
    p.add_argument("after")
    p.add_argument("--limit", type=int, default=16)
    _output(p, required=False)
    p = sub("verify", "Test a build directory at four rotations in a disposable NeoForge GameTest world")
    p.add_argument("build")
    p.add_argument("--worldgen", action=argparse.BooleanOptionalAction, default=None)
    _java(p)
    for cmd, help in (
        ("build", "Write native resources, manifest and a standalone 3D review"),
        ("validate", "Check inputs, registry states, bounds and architectural assertions"),
        ("inspect", "Inspect a block, room, marker list or floor plan"),
        (
            "node",
            "Read a component or operation by UID, including source expressions and resolved parameters",
        ),
        ("markers", "Export logical markers separately, or query a bounded page"),
        ("analyze", "Test paths, entity collisions, light and visibility. Optionally draw PNG maps."),
        ("diff", "Compare two compiled scenes or a snapshot to the current scene"),
        ("patch", "Modify existing objects, parameters or instances transactionally"),
        ("patch-pixel", "Apply an edit to the component or operation visible in a source PNG"),
        ("patch-pixels", "Commit one transaction from multiple pixels and images of a single revision"),
        ("render", "Render review PNGs using a private, headless Chromium profile"),
        ("edit", "Append a JSON operation or operations, validate and snapshot atomically"),
    ):
        p = sub(cmd, help)
        p.add_argument("scene", help="scene.json, structure.nbt, or - for a scene on stdin")
        _profile(p, validate=True, assets=cmd in ("build", "render"))
        if cmd in ("build", "render"):
            _output(p, required=False)
        if cmd == "build":
            p.add_argument("--no-preview", action="store_true")
            p.add_argument(
                "--review",
                action="store_true",
                help="Capture eleven standard PNGs and up to ten named cameras",
            )
        elif cmd == "inspect":
            _inspect(p)
        elif cmd == "node":
            p.add_argument("uid")
            p.add_argument("--offset", type=int, default=0)
            p.add_argument("--limit", type=int, default=16)
        elif cmd == "markers":
            p.add_argument("--group")
            p.add_argument("--offset", type=int, default=0)
            p.add_argument("--limit", type=int, default=16)
            _output(p, required=False)
        elif cmd == "analyze":
            p.add_argument("request", help="JSON checks and maps, or - for stdin")
            _output(p, required=False)
        elif cmd == "diff":
            p.add_argument("other", nargs="?")
            p.add_argument("--rev", help="Compare this revision to the current file")
            p.add_argument("--limit", type=int, default=16)
        elif cmd in ("edit", "patch", "patch-pixel", "patch-pixels"):
            if cmd == "patch-pixel":
                p.add_argument("image")
                p.add_argument("x", type=int)
                p.add_argument("y", type=int)
                p.add_argument(
                    "--target", choices=("component", "node", "generated_by", "voxel"), default="component"
                )
            p.add_argument(
                "operations", help="File containing one operation or an array of operations, or - for stdin"
            )
            p.add_argument("--expect", help="Required pre-edit snapshot digest prefix")
            p.add_argument("--note", default=cmd)
            p.add_argument("--dry-run", action="store_true")
        elif cmd == "render":
            p.add_argument("--views", nargs="+", help="Named views, cameras or marker paths")
            p.add_argument("--width", type=int)
            p.add_argument("--height", type=int)
            p.add_argument("--camera", help="Replay a fixed .camera.json")
            p.add_argument("--gray", action="store_true")
            p.add_argument("--through", action="store_true", help="Pick behind translucent blocks")
            p.add_argument("--clip", nargs=6, type=int, metavar=("X0", "Y0", "Z0", "X1", "Y1", "Z1"))
            p.add_argument(
                "--ortho-height",
                type=float,
                help="Vertical field of view in blocks for an orthographic camera",
            )
            p.add_argument("--layer", type=int)
            p.add_argument("--group")
            p.add_argument("--night", action="store_true")
            p.add_argument("--grid", action="store_true")
            p.add_argument("--eye", nargs=3, type=float)
            p.add_argument("--target", nargs=3, type=float)
            p.add_argument("--zoom", type=float)
            p.add_argument("--fov", type=float)
    p = sub("catalog", "Build, search and inspect the block registry")
    catalog = p.add_subparsers(dest="action", required=True)
    p = catalog.add_parser(
        "scan", help="Scan local JARs into a reusable profile, catalog and asset coverage report"
    )
    p.add_argument("--minecraft", help="Local client JAR")
    p.add_argument("--assets", action="append", default=[], help="Resource roots, ZIPs and JARs, last wins")
    p.add_argument(
        "--language", action="append", default=[], help="Local launcher asset index or language JSON"
    )
    p.add_argument("--input", action="append", default=[], help="An existing registry file")
    p.add_argument(
        "--live", action="store_true", help="Also run the trusted mods with the NeoForge registry bridge"
    )
    p.add_argument("--discover", action="store_true", help="Include unregistered IDs inferred from assets")
    p.add_argument("--limit", type=int, default=8)
    _output(p)
    _java(p)
    p = catalog.add_parser(
        "audit", help="Check registration, translations, collision, lighting and actual model resolution"
    )
    _profile(p, assets=True)
    p.add_argument("--namespace")
    p.add_argument("--limit", type=int, default=8)
    _output(p, required=False)
    p = catalog.add_parser(
        "live", help="Query block states and collision shapes with an isolated GameTest run"
    )
    _output(p)
    _java(p)
    p = catalog.add_parser("make")
    p.add_argument(
        "--input", action="append", default=[], help="JSON, registry text or block TSV (repeatable)"
    )
    p.add_argument("--assets", action="append", default=[])
    p.add_argument("--labels", action="append", default=[], help="ID-tab-label TSV")
    p.add_argument(
        "--discover", action="store_true", help="Add unverified IDs inferred from blockstate files"
    )
    _output(p)
    for name in ("search", "get", "stats"):
        p = catalog.add_parser(name)
        _profile(p, assets=name == "get")
        if name == "search":
            p.add_argument("query", nargs="?", default="")
            p.add_argument("--namespace")
            p.add_argument("--color")
            p.add_argument("--prop")
            p.add_argument("--limit", type=int, default=20)
            p.add_argument("--offset", type=int, default=0)
        if name == "get":
            p.add_argument("block")
            p.add_argument("--faces", action="store_true", help="Include resolved geometry and UVs")
    for name in ("snapshot", "history", "undo", "redo", "restore"):
        p = sub(name, name.capitalize() + " a scene revision")
        p.add_argument("scene")
        if name == "snapshot":
            p.add_argument("--note", default="snapshot")
        if name == "history":
            p.add_argument("--limit", type=int, default=20)
        if name == "restore":
            p.add_argument("rev")
    p = sub("mcp", "Serve the local MCP tools on stdio")
    p.add_argument("--root", default=".")
    p.add_argument("--profile")
    from .live_cli import commands

    commands(sub("live", "Control an opt-in local NeoForge sandbox"), _java, _profile)
    from .web_cli import commands as web_commands

    web_commands(sub("web", "Publish and inspect WEB building exchanges and read-only terrain"), _profile)
    from .level_cli import commands as level_commands

    level_commands(sub("level", "Inspect, edit and export layered fixed maps"), _profile)
    from .route_cli import commands as route_commands

    route_commands(
        sub("routes", "Measure walking detours, enforce budgets and compare before/after paths"), _profile
    )
    from .arena_cli import commands as arena_commands
    from .audit_cli import commands as audit_commands

    arena_commands(sub("arena", "Build and verify reusable cover fixtures. See manual.arena"))
    audit_commands(sub, _profile)
    from .journey_cli import commands as journey_commands
    from .playtest_cli import commands as playtest_commands

    journey_commands(sub, _profile)
    playtest_commands(sub)
    return root


def _catalog(args):
    if args.action == "scan":
        from .resources import scan

        runtime = _runtime(args)
        return scan(
            args.out,
            minecraft=args.minecraft,
            mods=runtime.pop("mods"),
            assets=args.assets,
            language=args.language,
            inputs=args.input,
            live=args.live,
            discover=args.discover,
            limit=args.limit,
            runtime=runtime,
        )
    if args.action == "live":
        from .runtime import run_probe

        result = run_probe(snapshot=args.out, **_runtime(args))
        return {**Catalog.read(args.out).stats(), "log": result["log"], "output": args.out}
    if args.action == "make":
        catalog = Catalog()
        for path in args.input:
            catalog.merge(Catalog.read(path))
        for path in args.assets:
            catalog.add_assets(path, discover=args.discover)
        for path in args.labels:
            catalog.add_labels(path)
        require(catalog.blocks, "No blocks. Provide --input or --assets with --discover", "catalog")
        save(args.out, catalog.as_dict())
        return {**catalog.stats(), "output": args.out}
    catalog, sources = profile(args.profile, catalog=args.catalog, assets=getattr(args, "assets", None))
    require(catalog.blocks, "Use --catalog or --profile", "catalog")
    if args.action == "audit":
        from .resources import audit_resources

        return audit_resources(catalog, sources, namespace=args.namespace, limit=args.limit, output=args.out)
    if args.action == "stats":
        return catalog.stats()
    if args.action == "get":
        state = parse(args.block)
        verified = catalog.check(state)
        info = catalog.physical(state)
        if sources:
            from .assets import Assets

            with Assets(sources) as packs:
                try:
                    faces = packs.resolve(state.id, info["state"])
                    info["mesh_faces"] = len(faces)
                    if args.faces:
                        info["faces"] = faces
                    info["static_adapter"] = state.id in packs.special
                    info["textures"] = list(packs.indices)
                except (KeyError, ValueError, IndexError, AttributeError, TypeError, OSError) as exc:
                    info["model_error"] = str(exc)
        return {"id": state.id, **info, "state_verified": verified}
    return catalog.search(
        args.query,
        namespace=args.namespace,
        color=args.color,
        prop=args.prop,
        limit=integer(args.limit, 1, 256),
        offset=integer(args.offset, 0),
    )


def run(args, *, stdin=None):
    stdin = sys.stdin if stdin is None else stdin
    cmd = args.command
    if cmd == "guide":
        from .interface import guide_topic

        return guide_topic(args.topic)
    if cmd == "request":
        from .interface import request

        return request(loads(stdin.read()) if args.file == "-" else load(args.file))
    if cmd == "arena":
        from .arena_cli import command

        return command(args, stdin=stdin)
    if cmd in ("integrity", "states", "structure"):
        from .audit_cli import command

        return command(args, stdin=stdin)
    if cmd in ("playtest", "playtest-suite", "playtest-check", "playtest-compare"):
        from .playtest_cli import command

        return command(args, stdin=stdin)
    if cmd in ("journey", "journey-run", "journey-check"):
        from .journey_cli import command

        return command(args, stdin=stdin)
    if cmd == "level":
        from .level_cli import command

        return command(args, stdin=stdin)
    if cmd == "routes":
        from .route_cli import command

        return command(args, stdin=stdin)
    if cmd == "web":
        from .web_cli import command

        return command(args, stdin=stdin)
    if cmd == "live":
        from .live_cli import command

        return command(args, _runtime, stdin=stdin)
    if cmd == "catalog":
        return _catalog(args)
    if cmd == "library":
        require(args.out or not args.upgrade, "--upgrade requires --out")
        catalog, _ = profile(args.profile, catalog=args.catalog)
        return library(
            args.archives,
            match=args.match,
            output=args.out,
            split=args.split,
            upgrade=args.upgrade,
            assume_version=args.assume_version,
            palette_index=args.palette_index,
            runtime=_runtime(args),
            catalog=catalog,
            strict=args.strict,
            limit=integer(args.limit, 0, 256),
            offset=integer(args.offset, 0),
        )
    if cmd == "voxelize":
        from .voxelize import voxelize

        require(not Path(args.out).exists(), "Output already exists", "output_conflict", path=args.out)
        catalog, sources = profile(args.profile, catalog=args.catalog, assets=args.assets)
        doc, report = voxelize(
            args.model,
            args.id,
            resolution=args.resolution,
            voxel_size=args.voxel_size,
            up=args.up,
            solid=args.solid,
            partial=args.partial,
            palette=load(args.palette) if args.palette else args.block,
            assets=sources,
            catalog=catalog,
            strict=args.strict,
        )
        scene = compile_scene(doc, catalog=catalog, strict=args.strict)
        save(args.out, doc)
        return {**scene.summary(), "conversion": report, "output": args.out}
    if cmd == "migrate":
        from .nbt import decode
        from .runtime import migrate

        require(not Path(args.out).exists(), "Destination exists", "output_conflict", path=args.out)
        blob = read_template(args.scene)
        fixed = migrate([blob], assume_version=args.assume_version, **_runtime(args))[0]
        save(args.out, fixed)
        return {
            "from": decode(blob).get("DataVersion"),
            "to": decode(fixed)["DataVersion"],
            "output": args.out,
        }
    if cmd == "compare":
        from .review import compare_views

        return compare_views(args.before, args.after, args.out, limit=args.limit)
    if cmd == "verify":
        from .runtime import verify

        return verify(args.build, worldgen=args.worldgen, **_runtime(args))
    if cmd == "join":
        from .chunks import assemble, fingerprint
        from .templates import export_template

        scene = assemble(args.layout)
        fingerprint_value = fingerprint(scene)
        if args.compare:
            cat, _ = profile(args.profile, catalog=args.catalog)
            original = compile_scene(read_scene(args.compare), catalog=cat, strict=args.strict)
            require(
                fingerprint_value == fingerprint(original),
                "Reference structure differs from the chunk layout",
                "chunk_mismatch",
                hint="Use the same profile for split and join when expanding default directional states.",
            )
            if Path(args.compare).suffix.lower() != ".nbt":
                from .markers import digest as marker_digest

                require(
                    marker_digest(scene.markers) == marker_digest(original.markers),
                    "Reference markers differ from the chunk layout",
                    "chunk_mismatch",
                )
        if args.out:
            require(not Path(args.out).exists(), "Output already exists", "output_conflict")
            suffix = Path(args.out).suffix.lower()
            require(suffix in (".json", ".nbt"), "Choose .json or .nbt")
            save(args.out, scene.source if suffix == ".json" else export_template(scene))
        return {
            "id": scene.id,
            "records": len(scene.grid),
            "markers": len(scene.markers),
            "verified": True,
            "output": args.out,
            "fingerprint": fingerprint_value,
        }
    if cmd == "pick":
        from .picking import PickMap

        require(
            sum(map(bool, (args.pixel, args.rect, args.project))) == 1, "Supply a pixel, --project or --rect"
        )
        require(not args.world or args.project, "--world requires --project")
        with PickMap(args.image) as index:
            if args.rect:
                return index.region(*args.rect, limit=args.limit)
            if args.project:
                return index.project(args.project, world=args.world)
            require(
                2 <= len(args.pixel) <= 512 and len(args.pixel) % 2 == 0,
                "Provide one or more x y pixel pairs",
            )
            result = [
                index.pick(x, y, radius=args.radius, cube=args.cube)
                for x, y in zip(args.pixel[::2], args.pixel[1::2])
            ]
            return result[0] if len(result) == 1 else {"results": result}
    if cmd == "init" or cmd == "import":
        destination = args.scene if cmd == "init" else args.out
        require(not Path(destination).exists(), "Destination exists", "output_conflict", path=destination)
        src = (
            starter(args.id, args.size)
            if cmd == "init"
            else import_template(
                read_template(args.scene),
                args.id,
                title=args.title,
                split=args.split,
                assume_version=args.assume_version,
                palette_index=args.palette_index,
            )
        )
        compiled = compile_scene(src)
        save(destination, src)
        return {"scene": destination, **compiled.summary()}
    if cmd in ("snapshot", "history", "restore", "undo", "redo"):
        store = History(args.scene)
        if cmd == "history":
            return store.list(integer(args.limit, 1, 256))
        if cmd == "snapshot":
            return store.snapshot(args.note)
        if cmd == "restore":
            return store.restore(args.rev)
        return store.step(-1 if cmd == "undo" else 1)
    catalog, assets = profile(args.profile, catalog=args.catalog, assets=getattr(args, "assets", None))
    src = read_scene(args.scene, stdin=stdin)
    opts = {"catalog": catalog, "strict": args.strict}
    if cmd in ("patch", "patch-pixel", "patch-pixels"):
        from .project import Project

        require(
            args.scene != "-" and Path(args.scene).suffix.lower() == ".json",
            "Patch expects a scene JSON file",
        )
        changes = loads(stdin.read()) if args.operations == "-" else load(args.operations)
        project = Project(args.scene, **opts)
        edit_opts = dict(dry_run=args.dry_run, note=args.note, expect=args.expect)
        if cmd == "patch-pixel":
            return project.patch_pixel(args.image, args.x, args.y, changes, target=args.target, **edit_opts)
        if cmd == "patch-pixels":
            return project.patch_pixels(changes, **edit_opts)
        return project.patch(changes, **edit_opts)
    if cmd == "build":
        return build(src, args.out, **opts, preview=not args.no_preview, assets=assets, review=args.review)
    if cmd == "edit":
        require(args.scene != "-" and Path(args.scene).suffix.lower() == ".json", "Edit a scene JSON file")
        nodes = loads(stdin.read()) if args.operations == "-" else load(args.operations)
        nodes = nodes if isinstance(nodes, list) else [mapping(nodes)]
        require(nodes, "Expected at least one edit")
        before = History.digest(src)
        require(
            args.expect is None or (len(args.expect) >= 8 and before.startswith(args.expect)),
            "Scene changed since last read",
            "stale_revision",
            actual=before,
        )
        new_doc = copy.deepcopy(src)
        items(new_doc.get("nodes")).extend(nodes)
        updated = compile_scene(new_doc, **opts)
        previous = History(args.scene)
        result = {
            "before": before,
            "after": History.digest(new_doc),
            "dry_run": args.dry_run,
            **updated.summary(),
        }
        if not args.dry_run:
            result.update(previous.replace(new_doc, args.note, before))
        return result
    scene = compile_scene(src, **opts)
    if cmd == "split":
        from .chunks import split

        return split(scene, args.out, height=args.height)
    if cmd == "validate":
        return {
            **scene.summary(),
            "revision": History.digest(src),
            "project_revision": scene.project_revision,
            "dependencies": scene.dependencies,
            "verified_states": not scene.unverified,
        }
    if cmd == "analyze":
        from .analysis import analyze

        request = loads(stdin.read()) if args.request == "-" else load(args.request)
        return analyze(scene, request, args.out)
    if cmd == "markers":
        from .markers import export_markers

        return export_markers(scene, args.out, group=args.group, offset=args.offset, limit=args.limit)
    if cmd == "node":
        from .inspect import describe_node

        return describe_node(scene, args.uid, offset=args.offset, limit=args.limit)
    if cmd == "inspect":
        if args.components:
            from .checks import components

            return components(scene, args.group, integer(args.limit, 1, 256))
        return {
            "revision": History.digest(src),
            **inspect_scene(
                scene,
                at=args.at,
                layer=args.layer,
                region=args.region,
                group=args.group,
                world=args.world,
                cells=args.cells,
                offset=args.offset,
                limit=integer(args.limit, 1, 256),
            ),
        }
    if cmd == "diff":
        require(bool(args.rev) ^ bool(args.other), "Provide another scene or --rev")
        a = History(args.scene).read(args.rev) if args.rev else src
        if args.rev and hasattr(src, "context"):
            a = src.context(a)
        b = src if args.rev else read_scene(args.other, stdin=stdin)
        return diff(
            compile_scene(a, **opts) if args.rev else scene,
            scene if args.rev else compile_scene(b, **opts),
            limit=integer(args.limit, 0, 256),
        )
    if cmd == "render":
        output = args.out or Path("out") / scene.id.replace(":", "/") / "shots"
        return render(
            scene,
            output,
            assets=assets,
            camera=load(args.camera) if args.camera else None,
            **{
                k: getattr(args, k)
                for k in (
                    "views",
                    "width",
                    "height",
                    "layer",
                    "group",
                    "night",
                    "grid",
                    "eye",
                    "target",
                    "zoom",
                    "fov",
                    "gray",
                    "through",
                    "clip",
                    "ortho_height",
                )
            },
        )
    raise StudioError("usage", "Unknown command")


def execute(argv):
    args = parser().parse_args(argv)
    return {"ok": True, **run(args)}


def error_json(exc):
    if isinstance(exc, StudioError):
        return {"ok": False, "error": exc.as_dict()}
    return {
        "ok": False,
        "error": {"code": "io" if isinstance(exc, OSError) else "invalid_input", "message": str(exc)},
    }


INPUT_ERRORS = (
    ValueError,
    OSError,
    TypeError,
    KeyError,
    ArithmeticError,
    RecursionError,
    IndexError,
    AttributeError,
    EOFError,
    struct.error,
    zipfile.BadZipFile,
)


def main():
    for stream in (sys.stdin, sys.stdout):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf8")
    try:
        args = parser().parse_args()
        if args.command == "mcp":
            from .mcp import serve

            return serve(args.root, args.profile)
        result = {"ok": True, **run(args)}
        print(dumps(result, pretty=args.pretty))
        return 0 if result["ok"] else 2
    except INPUT_ERRORS as exc:
        print(dumps(error_json(exc)))
        return 2
