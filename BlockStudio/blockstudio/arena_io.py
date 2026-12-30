"""Portable arena deliveries. Build from declarative inputs, then verify the bytes and patch semantics."""

from __future__ import annotations

from pathlib import Path

from .arena import AIR, STATIC, VARIANTS, Arena, _box
from .arena_check import required_ticks
from .common import GAME, VERSION, dumps, require, save
from .compiler import compile_scene
from .markers import digest, export_markers
from .preview import html
from .state import add, scale
from .templates import export_template, import_template
from .web import web_export, web_verify
from .web_io import check, checked_path, context, publish, read_doc, sha256, verify_hash

INDEX = "blockstudio.arena-pack/1"
PATCHES = ("insert", "clear")


def _site(a, key):
    """Use translation-only WorldStudio placements. The structure already contains the requested yaw."""
    scene = a.scenes[key]
    cfg = a.spec
    return {
        "format": "world-site/1",
        "id": scene.id + "/site",
        "dimension": cfg["dimension"],
        "seed": str(cfg["seed"]),
        "bounds": {k: [a.origin[i], a.origin[i] + a.size[i] - 1] for i, k in ((0, "x"), (2, "z"))},
        "spawn": a.anchors["player"]["cell"],
        "instances": [
            {
                "instanceId": key,
                "structureId": scene.id,
                "structureRevision": scene.project_revision,
                "origin": list(a.origin),
                "rotation": 0,
                "mirror": "none",
                "status": "planned",
            }
        ],
    }


def _cells(a):
    # Only the slot and the optional ground layer are ever written. Air is an explicit state.
    cells = []
    for p, cell in sorted(a.scenes["empty"].grid.items()):
        point = a.world(p)
        cells.append(
            {
                "cell": point,
                "local": list(p),
                "node": cell.node,
                "bounds": _box(point, point),
                "states": {k: str(s.grid[p].state) for k, s in a.scenes.items()},
            }
        )
    return {"format": "blockstudio.arena-cells/1", "revision": a.revision, "cells": cells}


def _expectations(a):
    return {
        "format": "blockstudio.arena-predictions/1",
        "evidence": "prediction",
        "revision": a.revision,
        "space": "world",
        "units": "block",
        "clock": "cast_tick",
        "ray_ticks": a.spec.get("ray_ticks", "all_locked_samples"),
        "static": a.predictions,
        "frames": {k: [a.frame(k, t) for t in required_ticks(a, k)] for k in VARIANTS},
    }


def _schedule(a):
    cfg = a.spec
    operations = []
    for name, tick in (("insert", cfg["wall_tick"]), ("clear", cfg.get("remove_tick"))):
        if tick is None:
            continue
        operations.append(
            {
                "tick": tick,
                "patch": f"patches/{name}.nbt",
                "origin": a.world(a.low),
                "requires": "empty" if name == "insert" else "wall",
                "expected": "wall" if name == "insert" else "empty",
            }
        )
    return {
        "base": "empty",
        "clock": "cast_tick",
        "operations": operations,
        "evidence": "planned",
        "required_ticks": required_ticks(a, "dynamic"),
    }


def _geometry(a):
    cfg = a.spec
    return {
        "format": "blockstudio.arena-geometry/1",
        "revision": a.revision,
        "units": "block",
        "space": "world",
        "origin": list(a.origin),
        "size": list(a.size),
        "rotation": cfg["rotation"],
        "facing": a.facing,
        "template_rotation": 0,
        "ground_y": a.origin[1] + 1,
        "feet_offset": [0.5, 0, 0.5],
        "center_offset": [0.5, 0.5, 0.5],
        "anchors": a.anchors,
        "slot": [
            {"local": list(p), "cell": a.world(p), "gap": gap, "node": a.scenes["wall"].grid[p].node}
            for p, gap in a.slot
        ],
        "rollback": {
            "snapshot_before_placement": "cells.json",
            "unlisted": "preserve",
            "reset_insert_to_empty": "patches/clear.nbt",
            "reset_origin": a.world(a.low),
            "slot_bounds": a.anchors["slot"]["bounds"],
        },
    }


def _checks(a):
    issues = []
    for key, data in a.predictions.items():
        wall = key == "wall"
        for field, got, want in (
            ("ray.wall_hit", data["ray"]["wall_hit"], wall),
            ("ray.reaches_player_plane", data["ray"]["reaches_player_plane"], not wall),
            ("center_clear", data["center_clear"], not wall),
        ):
            if got != want:
                issues.append(
                    {
                        "variant": key,
                        "field": field,
                        "expected": want,
                        "actual": got,
                        "endpoint": data["ray"]["endpoint"],
                        "first": data["ray"]["first"],
                        "hint": "Check the wall height and distance, aim height and ray range.",
                    }
                )
    return {"passed": not issues, "issues": issues, "live_status": "not_tested"}


def _documents(a):
    docs = {
        "case.json": a.spec,
        "geometry.json": _geometry(a),
        "cells.json": _cells(a),
        "expected.json": _expectations(a),
        "dynamic.json": _schedule(a),
        "checks.json": _checks(a),
    }
    for k, scene in a.scenes.items():
        docs[f"sources/{k}.json"] = scene.source
        docs[f"sites/{k}.json"] = _site(a, k)
    for k in PATCHES:
        docs[f"sources/{k}.json"] = a.patch(k == "insert").source
    return docs


def _preview(a, key):
    def local(point):
        return add(point, scale(a.origin, -1))

    end = local(a.predictions[key]["ray"]["endpoint"])
    # Clip the overlay only. A range endpoint outside the template remains exact in JSON.
    length = 1.0
    for x, y, n in zip(a.root, end, a.size):
        if y < 0 or y > n:
            length = min(length, ((0 if y < 0 else n) - x) / (y - x))
    tip = [max(0, min(n, x + (y - x) * length)) for x, y, n in zip(a.root, end, a.size)]
    return html(
        a.scenes[key],
        trace={
            "beam": [a.root, tip],
            "sight": [a.root, local(a.predictions[key]["center_sight"]["endpoint"])],
            "boss": [local(a.anchors["boss"]["feet"]), a.root],
            "shift": [local(a.anchors[k]["center"]) for k in ("player", "side")],
        },
    )


def _index(a, files):
    from . import __version__

    return {
        "format": INDEX,
        "id": a.spec["id"],
        "revision": a.revision,
        "version": __version__,
        "minecraft": GAME,
        "data_version": VERSION,
        "source": "case.json",
        "space": "world",
        "units": "block",
        "entries": {
            k: {
                "bundle": f"structures/{k}/bundle.json",
                "site": f"sites/{k}.json",
                "template": f"structures/{k}/structure.nbt",
                "preview": f"views/{k}.html",
                "revision": s.project_revision,
            }
            for k, s in a.scenes.items()
        },
        "dynamic": "dynamic.json",
        "files": files,
    }


def _roundtrip(a, read):
    grid = {k: {p: str(c.state) for p, c in scene.grid.items()} for k, scene in a.scenes.items()}
    result = {}
    for k, s in a.scenes.items():
        path = f"structures/{k}"
        verified = web_verify(read(path + "/bundle.json"), worldstudio=True)
        check(path, "revision", s.project_revision, verified["revision"])
        check(path, "marker_sha256", export_markers(s)["sha256"], verified["marker_sha256"])
        data = read(path + "/structure.nbt").read_bytes()
        require(
            data == export_template(s), "Native template differs from arena case", "arena_template", variant=k
        )
        result[k] = {
            "blocks": sum(v != AIR for v in grid[k].values()),
            "air": sum(v == AIR for v in grid[k].values()),
            "chunks": verified["chunks"],
            "verified_states": verified["verifiedStates"],
        }
    state = grid["empty"].copy()
    for name, target in zip(PATCHES, ("wall", "empty")):
        raw = read(f"patches/{name}.nbt").read_bytes()
        require(
            raw == export_template(a.patch(name == "insert")),
            "Patch differs from arena case",
            "arena_patch",
            patch=name,
        )
        patch = compile_scene(import_template(raw, "arena:check"))
        updates = {add(p, a.low): str(c.state) for p, c in patch.grid.items()}
        require(
            set(updates) == {p for p, _ in a.slot},
            "Patch writes outside the slot or leaves holes",
            "arena_slot",
        )
        state.update(updates)
        require(
            state == grid[target],
            "Applying the exported patch does not reproduce its target",
            "arena_patch",
            patch=name,
        )
    return result


def verify_arena(folder):
    """Verify a fresh delivery, re-evaluate all predictions and round-trip insert and clear NBT offline."""
    root = Path(folder)
    if root.is_file():
        require(root.name == "arena.json", "Select the delivery directory or its arena.json", "arena_path")
        root = root.parent

    def read(name):
        return checked_path(root, name, "arena.json", name)

    index = read_doc(read("arena.json"), INDEX)
    with context("arena.json"):
        a = Arena(read("case.json"))
        docs = _documents(a)
        files = index["files"]
        expected = (
            set(docs)
            | {f"patches/{k}.nbt" for k in PATCHES}
            | {f"views/{k}.html" for k in STATIC}
            | {"index.html"}
        )
        expected.update(f"structures/{k}/bundle.json" for k in STATIC)
        check("arena.json", "files", sorted(expected), sorted(files))
        for name in sorted(expected):
            verify_hash(root, name, files[name], "arena.json", name)
        check("arena.json", "index", _index(a, files), index)
        for name, doc in docs.items():
            check(name, "contents.sha256", digest(doc), digest(read_doc(read(name))))
        results = _roundtrip(a, read)
    return {
        "format": "blockstudio.arena-verification/1",
        "verified": True,
        "id": a.spec["id"],
        "revision": a.revision,
        "structures": results,
        "patch_roundtrip": True,
        **docs["checks.json"],
    }


def export_arena(source, output):
    """Export three verified WEB bundles, separate timed wall patches and a portable inspection page."""
    a = Arena(source)
    with publish(output) as root:
        files = set()

        def write(path, data):
            save(root / path, data)
            files.add(path)

        docs = _documents(a)
        for name, doc in docs.items():
            write(name, doc)
        for key, scene in a.scenes.items():
            web_export(scene, root / "structures" / key, worldstudio=True)
            files.add(f"structures/{key}/bundle.json")
            write(f"views/{key}.html", _preview(a, key))
        for key in PATCHES:
            write(f"patches/{key}.nbt", export_template(a.patch(key == "insert")))
        info = {
            "spec": a.spec,
            "geometry": docs["geometry.json"],
            "states": a.predictions,
            "checks": docs["checks.json"],
        }
        text = (Path(__file__).parent / "view" / "arena.html").read_text("utf8")
        write("index.html", text.replace("@@ARENA@@", dumps(info).replace("<", "\\u003c")))
        write("arena.json", _index(a, {k: sha256(root / k) for k in sorted(files)}))
        report = verify_arena(root)
    return {**report, "output": str(output), "preview": "index.html", "manifest": "arena.json"}
