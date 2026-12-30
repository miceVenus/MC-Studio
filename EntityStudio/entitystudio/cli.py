"""An agent can author a rig in Python or modify only the checked JSON intermediate form."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from . import asset_cli, compiler, motion_check, review_cli, workspace
from .schema import require, validate


def command(argv=None):
    p = argparse.ArgumentParser(
        prog="entitystudio", description="Design and build Minecraft Java entities"
    )
    sub = p.add_subparsers(dest="command", required=True)
    review_cli.register(sub)
    motion_check.register(sub)
    from . import benchmark, combat_trace, combat_view, material_cli

    combat_view.register(sub)
    combat_trace.register(sub)
    material_cli.register(sub)
    benchmark.register(sub)
    asset_cli.register(sub)
    sub.add_parser("list", help="List source entities and revisions")
    inspect_zip = sub.add_parser(
        "handoff-check", help="Verify a standalone interface.zip before importing"
    )
    inspect_zip.add_argument("file", type=Path)
    inspect_zip.add_argument("--expect", help="Pin the expected entity revision")
    inspect_zip.add_argument("--entity", help="Pin the expected entity ID")
    inspect_zip.add_argument("--require-baked", action="store_true")
    new = sub.add_parser(
        "new",
        help="Create a starter or clone without taking over the original spawn rules",
    )
    new.add_argument("id")
    new.add_argument("--from-id")
    new.add_argument("--zh")
    new.add_argument("--en")
    new.add_argument(
        "--boss",
        action="store_true",
        help="Include an always-on boss bar and a second combat stage",
    )
    for key, help in (
        ("validate", "Verify sources, UV packing and floor contacts"),
        ("inspect", "Print source properties"),
        ("pose", "Measure model-space bounds at a tick"),
        ("preview", "Create an offline 3D preview"),
        ("patch", "Change existing fields"),
        ("restore", "Restore a saved source revision"),
        ("retime", "Resample the attack and preserve contact at the new impact tick"),
    ):
        c = sub.add_parser(key, help=help)
        if key == "validate":
            c.add_argument("id", nargs="?")
            c.add_argument("--strict", action="store_true")
        else:
            c.add_argument("id")
        if key == "inspect":
            c.add_argument("--full", action="store_true")
        if key == "pose":
            c.add_argument("clip")
            c.add_argument("tick", type=float)
            c.add_argument("--bone")
        if key == "preview":
            c.add_argument("--out", type=Path)
            c.add_argument("--motion", type=Path)
            c.add_argument(
                "--source",
                type=Path,
                help="Preview a source JSON without importing it into the project",
            )
            c.add_argument(
                "--camera", choices=["entity", "range", "fixed"], default="entity"
            )
            c.add_argument(
                "--fixed",
                type=Path,
                help="Camera JSON from EntityStudio.state().camera",
            )
        if key in ("patch", "restore", "retime"):
            c.add_argument("--expect", required=True, help="Exact previous revision")
        if key == "patch":
            c.add_argument(
                "--set",
                action="append",
                dest="changes",
                required=True,
                metavar="path=value",
            )
        if key == "restore":
            c.add_argument("revision")
        if key == "retime":
            c.add_argument("--impact", type=int, required=True)
            c.add_argument("--duration", type=int, required=True)
    runtime = sub.add_parser(
        "export-runtime",
        help="Export a NeoForge renderer or a standalone creature project",
    )
    target = runtime.add_mutually_exclusive_group(required=True)
    target.add_argument("id", nargs="?")
    target.add_argument("--bundle", type=Path)
    runtime.add_argument(
        "--strategy", choices=["full", "resources-only", "runtime-only"], default="full"
    )
    runtime.add_argument("--update", action="store_true")
    runtime.add_argument(
        "--optimize",
        action="store_true",
        help="Apply the default LOD preset for one model",
    )
    runtime.add_argument("--performance", type=Path)
    runtime.add_argument("--groups", type=Path)
    runtime.add_argument("--source", type=Path)
    runtime.add_argument("--namespace", required=True)
    runtime.add_argument("--package", required=True)
    runtime.add_argument(
        "--mode", choices=["embedded", "standalone", "replace"], default="embedded"
    )
    runtime.add_argument("--target", help="Existing LivingEntity type for replace mode")
    runtime.add_argument("--motion", type=Path)
    runtime.add_argument("--out", type=Path)
    runtime.add_argument("--build", action="store_true")
    runtime.add_argument("--online", action="store_true")
    sub.add_parser("compile", help="Generate checked runtime resources")
    build = sub.add_parser("build", help="Build the standalone NeoForge mod")
    build.add_argument("--online", action="store_true")
    a = p.parse_args(argv)
    op = a.command
    if op in material_cli.COMMANDS:
        return material_cli.execute(a, argv)
    if op == "benchmark":
        return benchmark.execute(a)
    if op == "combat-view":
        return combat_view.execute(a)
    if op == "combat-trace":
        return combat_trace.execute(a)
    if op == "motion-check":
        return motion_check.execute(a)
    if op == "export-runtime":
        from .runtime_export import export_runtime
        from .schema import read

        if a.bundle:
            from .bundle import export_bundle

            require(
                a.mode == "embedded"
                and not any(
                    (a.source, a.motion, a.target, a.groups, a.optimize, a.performance)
                ),
                "Set per-model options inside the embedded bundle",
            )
            return export_bundle(
                a.bundle,
                a.namespace,
                a.package,
                a.out,
                strategy=a.strategy,
                update=a.update,
                build=a.build,
                offline=not a.online,
            )
        require(
            a.strategy == "full" and not a.update, "Use --bundle for selective updates"
        )
        require(not (a.performance and a.optimize), "Choose one performance preset")
        data = read(a.source) if a.source else workspace.source(a.id)
        require(
            data["id"].split(":")[-1] == a.id.removeprefix("entitystudio:"),
            "Source id does not match requested entity",
        )
        return export_runtime(
            data,
            a.namespace,
            a.package,
            a.mode,
            a.out,
            target=a.target,
            motion=read(a.motion) if a.motion else None,
            groups=read(a.groups) if a.groups else None,
            performance=read(a.performance) if a.performance else a.optimize,
            build=a.build,
            offline=not a.online,
        )
    if op == "handoff-check":
        from .exchange import inspect_package

        return inspect_package(
            a.file, expected=a.expect, entity=a.entity, require_baked=a.require_baked
        )
    if op in review_cli.COMMANDS:
        return review_cli.execute(a)
    if op in asset_cli.COMMANDS:
        return asset_cli.execute(a)
    if op == "list":
        return {"entities": workspace.catalog()}
    if op == "new":
        return workspace.create(a.id, a.from_id, a.zh, a.en, a.boss)
    if op == "validate":
        names = [a.id] if a.id else [x["id"] for x in workspace.catalog()]
        require(names, "No sources")
        checks = [workspace.lint(workspace.source(name)) for name in names]
        return {
            "ok": not a.strict or all(not c["warnings"] for c in checks),
            "entities": checks,
        }
    if op == "compile":
        return compiler.compile_all()
    if op == "build":
        import zipfile

        from .toolchain import build

        os.environ["ENTITYSTUDIO_PYTHON"] = sys.executable
        jar = build(compiler.home() / "runtime", offline=not a.online)
        entities = workspace.catalog()
        with zipfile.ZipFile(jar) as z:
            ids = sorted(e["id"].split(":")[1] for e in entities)
            require(
                sorted(json.loads(z.read("entitystudio/creatures.json"))) == ids,
                "JAR catalog differs from sources",
            )
            for item in entities:
                name = item["id"].split(":")[1]
                for entry in ("entitystudio/catalog/", "data/entitystudio/timelines/"):
                    compiled = json.loads(z.read(entry + name + ".json"))
                    require(
                        compiled["revision"] == item["revision"],
                        "Stale resource " + name,
                    )
        if len(ids) == 1:
            release = (
                compiler.home()
                / "out"
                / ids[0]
                / ("entitystudio-" + ids[0].replace("_", "-") + "-1.21.1.jar")
            )
        else:
            release = compiler.home() / "out" / "entitystudio-catalog-1.21.1.jar"
        compiler.save_atomic(release, Path(jar).read_bytes())
        return {"jar": str(jar), "release": str(release), "entities": entities}
    if op == "patch":
        return workspace.patch(a.id, a.expect, a.changes)
    if op == "restore":
        return workspace.restore(a.id, a.expect, a.revision)
    if op == "retime":
        return workspace.retime(a.id, a.expect, a.impact, a.duration)
    if op == "preview" and a.source:
        from .schema import read

        data = read(a.source)
        require(
            data["id"] == "entitystudio:" + a.id.removeprefix("entitystudio:"),
            "Source id mismatch",
        )
    else:
        data = workspace.source(a.id)
    if op == "inspect":
        return {
            "summary": validate(data),
            "source": data
            if a.full
            else {
                k: v
                for k, v in data.items()
                if k not in ("clips", "bones", "palette", "skins", "imported")
            },
            "importWarnings": data.get("imported", {}).get("warnings", []),
            "bones": [b["name"] for b in data["bones"]],
        }
    if op == "pose":
        result = workspace.inspect_pose(data, a.clip, a.tick)
        if a.bone:
            result["bones"] = {a.bone: result["bones"][a.bone]}
        return result
    if op == "preview":
        from .preview import export
        from .schema import read

        return export(
            data,
            a.out,
            motion=read(a.motion) if a.motion else None,
            camera=a.camera,
            fixed=read(a.fixed) if a.fixed else None,
        )
    raise ValueError(op)


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    try:
        out = {"ok": True, **command()}
        print(json.dumps(out, ensure_ascii=False, allow_nan=False))
        return 0 if out["ok"] else 1
    except Exception as err:  # noqa: BLE001 - serialize failures at the CLI boundary
        print(
            json.dumps(
                {"ok": False, "error": f"{type(err).__name__}: {err}"},
                ensure_ascii=False,
            )
        )
        return 2
