"""Inspect BlockStudio structures, project local points once, and audit site plans."""

from __future__ import annotations

import argparse
import json
import re
import shutil
import tempfile
from pathlib import Path

from studio_common.exchange import (
    ExchangeError,
    checked_document,
    digest,
    document,
    expect,
    local,
    record,
    verify_inputs,
)
from studio_common.project import StudioError, read, revision, run_js, save

from . import Project, bridge

ROOT = Path(__file__).resolve().parent


def load_structure(folder, *, validate=True):
    """Check the byte-level file graph before passing spatial objects to the common engine."""
    root = Path(folder).resolve()
    if root.is_file():
        root = root.parent
    file = root / "bundle.json"
    bundle = checked_document(file, "web-structure/1")
    identifier = bundle["id"]
    rev = bundle["revision"]
    files = verify_inputs(file, bundle, same_revision=True)
    for d in bundle["dependencies"]:
        if not d["id"].startswith(identifier + "/"):
            raise ExchangeError(file, d["path"] + ".id", identifier + "/...", d["id"])
    for name in ("layout.json", "markers.json"):
        if name not in files:
            raise ExchangeError(file, "dependencies", name, list(files))
    markers = checked_document(files["markers.json"], "blockstudio.markers/1")
    layout = checked_document(files["layout.json"], "blockstudio.chunks/1")
    for name, data, k in (("layout.json", layout, "marker_sha256"), ("markers.json", markers, "sha256")):
        expect(files[name], k, data.get(k), bundle["marker_sha256"])
        if "markers" in data:
            expect(files[name], "markers.sha256", revision(data["markers"]), bundle["marker_sha256"])
        expect(files[name], "id", data.get("id"), identifier)
    if "manifest.json" in files:
        manifest = checked_document(files["manifest.json"], "blockstudio.build/1")
        expect(files["manifest.json"], "project_revision", manifest["project_revision"], rev)
        expect(files["manifest.json"], "id", manifest["id"], identifier)
        for path, checksum in manifest["files"].items():
            expect(files["manifest.json"], "files." + path, digest(local(root, path)), checksum)
    recorded = 0
    seen = set()
    for i, piece in enumerate(layout["chunks"]):
        p = piece["path"]
        field = f"chunks[{i}]"
        if p in seen:
            raise ExchangeError(files["layout.json"], field + ".path", "唯一的 NBT 分片", p)
        seen.add(p)
        expect(
            files["layout.json"],
            field + ".sha256",
            digest(local(root, p)),
            piece["sha256"],
            "请恢复原始 NBT 分片 " + p,
        )
        recorded += piece.get("blocks", 0) + piece.get("air", 0)
    if "records" in layout:
        expect(files["layout.json"], "records", recorded, layout["records"])
    geometry = None
    if "geometry.json" in files:
        path = files["geometry.json"]
        geometry = checked_document(path, "web-geometry/1")
        expect(path, "revision", geometry["revision"], rev)
        for dep in verify_inputs(path, geometry, same_revision=True):
            if dep not in files:
                raise ExchangeError(path, "dependencies", "经过校验的结构依赖", dep)
    data = {"bundle": bundle, "markers": markers, "layout": layout, "geometry": geometry}
    if validate:
        run_js("world", "structure", data)
    return data


def structure_files(folder, structure):
    paths = {
        "bundle.json",
        *(v["path"] for v in structure["bundle"]["dependencies"]),
        *(p["path"] for p in structure["layout"]["chunks"]),
    }
    if "manifest.json" in paths:
        paths.update(read(local(folder, "manifest.json"))["files"])
    return sorted(paths)


def copy_structure(source, dest):
    source = Path(source).resolve()
    if source.is_file():
        source = source.parent
    structure = load_structure(source)
    for path in structure_files(source, structure):
        target = Path(dest) / path
        target.parent.mkdir(parents=True, exist_ok=True)
        with local(source, path).open("rb") as src, target.open("xb") as dst:
            shutil.copyfileobj(src, dst)
    return load_structure(dest)


def sample_project(structure, *, dimension="studio:demo", seed="771", origin=None, instance="core-a"):
    b = structure["bundle"]
    return {
        "format": "world-site/1",
        "id": "worldstudio:site",
        "dimension": dimension,
        "seed": str(seed),
        "bounds": {"x": [-144, 143], "z": [-144, 143]},
        "spawn": [0, 84, 80],
        "maxRelief": 1,
        "instances": [
            {
                "instanceId": instance,
                "structureId": b["id"],
                "structureRevision": b["revision"],
                "origin": list(origin if origin is not None else b["origin"]),
                "rotation": 0,
                "mirror": "none",
            }
        ],
        "predictions": [],
    }


def load_terrain(path, project):
    if path is None:
        return {"grid": None, "source": None, "gridSha256": None}
    path = Path(path)
    if path.is_dir():
        path = path / "source.json"
    raw = read(path)
    if raw["format"] == "studio-grid/1" and raw["source"] != "external":
        Project(raw).validate()
        for k in ("dimension", "seed"):
            expect(path, k, raw[k], project[k], "请使用同维度、同种子的地形")
        return {"grid": raw, "source": None, "gridSha256": digest(path)}
    if raw["format"] == "studio-grid/1":
        expect(path, "filename", path.name, "grid.json", "请与同次采样的 source.json 放在一起")
        path = path.with_name("source.json")
    summary = bridge.verify(path, dimension=project["dimension"], seed=project["seed"])
    return {
        "source": read(path),
        "grid": read(summary["grid"]) if summary["complete"] else None,
        "gridSha256": summary.get("gridSha256"),
    }


def build_input(structure, project, terrain=None, receipt=None):
    data = load_terrain(terrain, project)
    receipts = [read(receipt)] if receipt else []
    return {"structure": structure, "project": project, **data, "receipts": receipts}


def survey(data):
    return run_js("world", "site", data)


def create_placement(data, projections, dependencies):
    fields = [
        "instanceId",
        "structureId",
        "dimension",
        "structureRevision",
        "origin",
        "rotation",
        "mirror",
        "size",
        "maxInclusive",
        "markerSha256",
        "status",
        "receipt",
    ]
    instances = [{k: p[k] for k in fields if k in p} for p in projections]
    d = data["project"]
    return document(
        "web-placement/1",
        d["id"] + "/placement",
        dependencies,
        dimension=d["dimension"],
        seed=d["seed"],
        space="world",
        units="block",
        instances=instances,
    )


def open_placement(path):
    file = Path(path).resolve()
    doc = checked_document(file, "web-placement/1")
    expect(file, "revision", doc.get("revision"), revision({k: v for k, v in doc.items() if k != "revision"}))
    files = verify_inputs(file, doc)
    keyed = {}
    for dep in doc["dependencies"]:
        role = dep.get("role")
        if not role or role in keyed:
            raise ExchangeError(file, "dependencies.role", "唯一输入角色", role)
        keyed[role] = files[dep["path"]]
    if not {"structure", "project"}.issubset(keyed):
        raise ExchangeError(file, "dependencies", "structure 和 project", list(keyed))
    structure = load_structure(keyed["structure"])
    project = checked_document(keyed["project"], "world-site/1")
    data = build_input(structure, project, keyed.get("source") or keyed.get("grid"), keyed.get("receipt"))
    for dep in doc["dependencies"]:
        if dep["role"] in ("structure", "layout", "markers", "geometry"):
            expect(file, dep["role"] + ".revision", dep["revision"], structure["bundle"]["revision"])
    result = survey(data)
    regenerated = create_placement(data, result["projections"], doc["dependencies"])
    expect(file, "instances", doc["instances"], regenerated["instances"])
    expect(file, "revision", doc["revision"], regenerated["revision"])
    return data, result


def dependency(root, file, role, identifier, rev=None):
    return {
        "role": role,
        **record(file, identifier, rev, Path(file).resolve().relative_to(Path(root).resolve()).as_posix()),
    }


def export(folder, project_file, bundle_folder, terrain=None, receipt=None, prefix=""):
    """All dependencies must live inside folder. A planned instance never infers placement from terrain."""
    root = Path(folder).resolve()
    if not re.fullmatch(r"[a-z0-9_.-]*", prefix):
        raise StudioError("Invalid output prefix")
    d = checked_document(project_file, "world-site/1")
    structure = load_structure(bundle_folder)
    data = build_input(structure, d, terrain, receipt)
    result = survey(data)
    b = structure["bundle"]
    deps = [dependency(root, project_file, "project", d["id"])]
    for file, role in [
        ("bundle", "structure"),
        ("layout", "layout"),
        ("markers", "markers"),
        ("geometry", "geometry"),
    ]:
        if role == "geometry" and structure["geometry"] is None:
            continue
        deps.append(
            dependency(
                root,
                Path(bundle_folder) / (file + ".json"),
                role,
                b["id"] if role == "structure" else b["id"] + "/" + file,
                b["revision"],
            )
        )
    if terrain:
        path = Path(terrain)
        if data["source"]:
            path = path if path.is_dir() else path.parent
            meta = data["source"]
            deps.append(dependency(root, path / "source.json", "source", meta["id"], meta["revision"]))
            if data["grid"]:
                row = meta["dependencies"][0]
                deps.append(dependency(root, path / "grid.json", "grid", row["id"], row["revision"]))
        else:
            deps.append(dependency(root, path, "grid", d["id"] + "/terrain"))
    if receipt:
        deps.append(dependency(root, receipt, "receipt", d["id"] + "/receipt"))
    placement = create_placement(data, result["projections"], deps)
    placement_file = root / (prefix + "placement.json")
    projection_file = root / (prefix + "projection.json")
    report_file = root / (prefix + "report.json")
    for p in (placement_file, projection_file, report_file):
        if p.exists():
            raise FileExistsError(p)
    save(placement_file, placement)
    save(
        projection_file,
        {
            "format": "world-projection/1",
            "placementRevision": placement["revision"],
            "instances": result["projections"],
        },
    )
    save(
        report_file,
        {
            **result["report"],
            "placementRevision": placement["revision"],
            "inputs": [dependency(root, placement_file, "placement", placement["id"], placement["revision"])],
        },
    )
    return {"data": data, "result": result, "placement": placement}


def pack(structure, project, output, terrain=None, receipt=None, *, preview=True):
    """Copy only declared structure inputs and the selected terrain into a portable directory."""
    out = Path(output).resolve()
    if out.exists():
        raise FileExistsError(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as temp:
        folder = Path(temp) / "site"
        core = folder / "core"
        template = copy_structure(structure, core)
        data = read(project) if project else sample_project(template)
        f = folder / "project.json"
        save(f, data)
        t = r = None
        if terrain:
            verified = load_terrain(terrain, data)
            src = Path(terrain)
            if verified["source"]:
                base = src if src.is_dir() else src.parent
                t = folder / "terrain"
                t.mkdir()
                for name in ["source.json"] + (["grid.json"] if verified["grid"] else []):
                    shutil.copyfile(local(base, name), t / name)
            else:
                t = folder / "terrain.json"
                shutil.copyfile(src, t)
        if receipt:
            r = folder / "receipt.json"
            shutil.copyfile(receipt, r)
        artifact = export(folder, f, core, t, r)
        open_placement(folder / "placement.json")
        if preview:
            from .bundle_site import build

            build([("site", "选址检查", folder / "placement.json")], folder / "plan.html")
        folder.rename(out)
    return artifact["result"]["report"]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    cmd = p.add_subparsers(dest="command", required=True)
    x = cmd.add_parser("plan")
    x.add_argument("--structure", type=Path, required=True)
    x.add_argument("--project", type=Path)
    x.add_argument("--terrain", type=Path)
    x.add_argument("--receipt", type=Path)
    x.add_argument("-o", "--output", required=True, type=Path)
    v = cmd.add_parser("verify")
    v.add_argument("file", type=Path)
    a = vars(p.parse_args())
    if a.pop("command") == "plan":
        report = pack(**a)
    else:
        _, result = open_placement(a["file"])
        report = result["report"]
    return {
        "ok": True,
        "verdict": report["verdict"],
        "summary": report["summary"],
        "issues": len(report["issues"]),
        "unknown": len(report["unknown"]),
        "stats": report["stats"],
    }


if __name__ == "__main__":
    try:
        print(json.dumps(main(), ensure_ascii=False))
    except (OSError, ValueError, RuntimeError, KeyError, TypeError) as exc:
        print(
            json.dumps(
                {"ok": False, "error": str(exc), "details": getattr(exc, "details", None)}, ensure_ascii=False
            )
        )
        raise SystemExit(2) from exc
