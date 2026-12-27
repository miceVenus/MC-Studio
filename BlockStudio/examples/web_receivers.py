"""Check first-round WEB evidence offline, or exercise trusted sibling readers against that delivery."""

from __future__ import annotations

import argparse
import json
import math
import subprocess
import sys
from pathlib import Path

from blockstudio import project_web, read_placement, sample_path
from blockstudio.common import dumps, load, require
from blockstudio.markers import digest
from blockstudio.web_io import check, checked_path, dependency, read_doc, sha256, verify_dependencies

from .web_handoff import verify_index
from .web_roundtrip import verify_readback

FORMAT = "web-blockstudio-receivers/1"
RECORD = "receivers.json"
PINS = ("fixtures/index.json", "readback/report.json")
SOURCES = (
    "studio_common/exchange.py",
    "studio_common/geometry.js",
    "studio_common/dispatch.cjs",
    "studio_common/project.py",
    "GameBridge/gamebridge/layout.py",
    "GameBridge/gamebridge/placements.py",
    "WorldStudio/bridge.py",
    "WorldStudio/engine.js",
    "WorldStudio/placement.py",
    "WorldStudio/site.js",
)
SAMPLE = """
const fs = require('fs'), api = require(process.argv[1]);
const data = JSON.parse(fs.readFileSync(0, 'utf8'));
process.stdout.write(JSON.stringify(data.map(({path,distances}) => {
  api.pathCheck(path);
  return distances.map(d => api.along(path,d).position);
})));
"""


def _sample(game, paths):
    work = []
    for path in paths:
        arc = path["arcLength"]
        distances = sorted({-1, *arc, 5, arc[-1] + 1, *(n * arc[-1] / 32 for n in range(33))})
        work.append({"path": path, "distances": distances})
    result = subprocess.run(
        ["node", "-e", SAMPLE, str(game / "studio_common/geometry.js")],
        input=dumps(work).encode(),
        capture_output=True,
        check=True,
        timeout=30,
    )
    totals = {}
    for query, answers in zip(work, json.loads(result.stdout), strict=True):
        path = query["path"]
        for d, xyz in zip(query["distances"], answers, strict=True):
            expected = sample_path(path, d)
            if math.dist(xyz, expected) > 1e-8:
                check("geometry.js", f"along({path['uid']}, {d})", expected, xyz)
        totals[path["uid"]] = len(answers)
    return totals


def _coordinates(folder, plan, received):
    """Compare every shared coordinate including per-piece minima. Ignore receiver-only display metadata."""
    for field in (
        "structureId",
        "origin",
        "size",
        "maxInclusive",
        "space",
        "units",
        "paths",
        "surfaces",
        "entrances",
        "foundation",
    ):
        check(folder.name, field, plan[field], received[field])
    check(folder.name, "structureRevision", plan["revision"], received["structureRevision"])
    check(folder.name, "markerSha256", plan["marker_sha256"], received["markerSha256"])
    check(folder.name, "markers", sorted(plan["markers"]), sorted(received["markers"]))
    for name, marker in plan["markers"].items():
        for key in ("uid", "kind", "facing", "at", "to", "path", "data", "eye", "look", "feet"):
            check(folder.name, name + "." + key, marker.get(key), received["markers"][name].get(key))
    expected = {item["id"]: (item["at"], item["size"]) for item in plan["pieces"]}
    actual = {item["id"]: (item["origin"], item["size"]) for item in received["pieces"]}
    check(folder.name, "pieces", expected, actual)


def _survey(ws, folder, project, terrain, receipt=None):
    template = ws.load_structure(folder)
    data = ws.build_input(template, project, terrain)
    if receipt:
        data["receipts"] = [receipt]
    survey = ws.survey(data)
    projected = survey["projections"][0]
    report = survey["report"]
    plan = project_web(folder, project["instances"][0]["origin"])
    _coordinates(folder, plan, projected)
    check(folder.name, "status", "placed" if receipt else "planned", projected["status"])
    return {
        "status": projected["status"],
        "origin": projected["origin"],
        "summary": report["summary"],
        "verdict": report["verdict"],
        "stats": report["stats"],
        "issues": report["issues"],
        "unknown": report["unknown"],
    }


def capture(root, game):
    """Run only on explicitly selected, trusted checkouts. No server and no files in sibling repositories."""
    sys.dont_write_bytecode = True
    sys.path[:0] = [str(game / "GameBridge"), str(game)]
    from gamebridge.layout import read_layout
    from gamebridge.placements import translate
    from studio_common.exchange import verify_inputs
    from WorldStudio import placement as ws
    from WorldStudio.bridge import verify

    readers = {k: sha256(game / k) for k in SOURCES}
    fixtures = root / "fixtures"
    live = root / "readback"
    pins = {}
    for file in sorted(fixtures.rglob("*.json")):
        doc = load(file)
        if doc.get("format", "").startswith("web-"):
            same = doc["format"] in ("web-structure/1", "web-geometry/1", "web-marker-index/1")
            pins[file.relative_to(root).as_posix()] = len(verify_inputs(file, doc, same_revision=same))
    core = fixtures / "core"
    template = ws.load_structure(core)
    moves = {}
    for name in ("initial", "north"):
        origin = load(core / (name + ".json"))["origin"]
        plan = project_web(core, origin)
        placed = read_layout(core, revision=plan["revision"])
        shifted = translate(placed["doc"]["markers"], origin, size=plan["size"])
        check(name, "markerNames", sorted(plan["markers"]), sorted(shifted))
        for k, v in shifted.items():
            for field in ("at", "to", "uid", "path", "facing"):
                check(name, k + "." + field, plan["markers"][k].get(field), v.get(field))
        raw = ws.sample_project(template, origin=origin)
        projected = ws.survey(ws.build_input(template, raw))["projections"][0]
        _coordinates(core, plan, projected)
        moves[name] = {
            "markers": len(shifted),
            "origin": origin,
            "boss": projected["markers"]["boss_center"]["at"],
        }
    samples = _sample(game, template["geometry"]["paths"])
    project = ws.sample_project(template)
    terrain = {}
    for case in ("clear", "wall", "hole", "obstructed", "coarse", "missing"):
        path = fixtures / f"terrain/{case}.json" if case != "missing" else None
        terrain[case] = _survey(ws, core, project, path)
    grids = {}
    for source in sorted(live.rglob("source.json")):
        summary = verify(source, dimension="minecraft:overworld", seed="771")
        check(source.name, "complete", True, summary["complete"])
        check(source.name, "columns", 256, summary["columns"])
        grids[source.parent.relative_to(live).as_posix()] = summary["gridSha256"]
    actual = {}
    for row in load(live / "report.json")["cases"][2:]:
        folder = fixtures / row["sample"]
        receipt = row["receipt"]
        key = row["case"]
        parsed = read_layout(folder, revision=receipt["revision"])
        check(key, "fragments", len(parsed["files"]), receipt["total"])
        options = ws.sample_project(
            ws.load_structure(folder),
            dimension=receipt["dimension"],
            origin=receipt["origin"],
            instance=receipt["instanceId"],
        )
        actual[key] = _survey(ws, folder, options, live / key / "placed", receipt)
    check(RECORD, "readers", readers, {k: sha256(game / k) for k in SOURCES})
    deps = [dependency(root, p, *[load(root / p)[k] for k in ("id", "revision")]) for p in PINS]
    record = {
        "format": FORMAT,
        "id": "blockstudio:receivers",
        "dependencies": deps,
        "readers": readers,
        "scope": "Isolated overworld placements and synthetic site controls only. No actual target dimension.",
        "checkedDocuments": pins,
        "translations": moves,
        "pathSamples": samples,
        "grids": grids,
        "synthetic": terrain,
        "real": actual,
    }
    return {**record, "revision": digest(record)}


def verify_report(root, doc):
    verify_dependencies(root, doc, RECORD, required=PINS)
    check(RECORD, "revision", digest({k: v for k, v in doc.items() if k != "revision"}), doc["revision"])
    for row in doc["dependencies"]:
        input_doc = load(root / row["path"])
        for k in ("id", "revision"):
            check(RECORD, row["path"] + "." + k, input_doc[k], row[k])
    check(RECORD, "translations", ["initial", "north"], sorted(doc["translations"]))
    for name, move in doc["translations"].items():
        check(RECORD, name + ".markers", 32, move["markers"])
        check(RECORD, name + ".boss", [0, 82, -24 if name == "initial" else -54], move["boss"])
    for name, hash_value in doc["grids"].items():
        check(
            RECORD,
            name,
            sha256(checked_path(root / "readback", name + "/grid.json", RECORD, "grids")),
            hash_value,
        )
    check(RECORD, "sampleCount", 11, len(doc["grids"]))
    wall = ("entrance", (0, 82, -17))
    hole = ("support", (0, 80, -24))
    expected = {
        "clear": [],
        "wall": [wall],
        "hole": [hole],
        "obstructed": [wall, hole],
        "coarse": [],
        "missing": [],
    }
    for name, want in expected.items():
        survey = doc["synthetic"][name]
        check(RECORD, name + ".status", "planned", survey["status"])
        got = [(item["rule"], tuple(item["world"])) for item in survey["issues"]]
        check(RECORD, name + ".issues", sorted(want), sorted(got))
        if name in ("coarse", "missing"):
            check(RECORD, name + ".verdict", "unknown", survey["verdict"])
    cases = load(root / "readback/report.json")["cases"][2:]
    for row in cases:
        name, receipt = row["case"], row["receipt"]
        survey = doc["real"][name]
        check(RECORD, name + ".status", "placed", survey["status"])
        check(RECORD, name + ".session", receipt["session"], survey["summary"]["session"])
        check(RECORD, name + ".origin", receipt["origin"], survey["origin"])
        check(RECORD, name + ".grid", doc["grids"][name + "/placed"], survey["summary"]["gridSha256"])
    return {
        "ok": True,
        "documents": len(doc["checkedDocuments"]),
        "dependencies": sum(doc["checkedDocuments"].values()),
        "pathSamples": sum(doc["pathSamples"].values()),
        "translations": doc["translations"],
        "grids": len(doc["grids"]),
        "controls": len(expected),
        "realSiteVerdicts": {k: v["verdict"] for k, v in doc["real"].items()},
    }


def compare_placements(root, folder):
    """Recompute each projected instance with BlockStudio and compare WorldStudio's independent coordinates."""
    summary = {"files": 0, "planned": 0, "placed": 0, "markers": 0}
    revision = load(root / "fixtures/core/bundle.json")["revision"]
    for path in sorted(folder.glob("*placement.json")):
        record = read_doc(path, "web-placement/1")
        projected = read_doc(
            path.with_name(path.name.removesuffix("placement.json") + "projection.json"), "world-projection/1"
        )
        check(path.name, "placementRevision", record["revision"], projected["placementRevision"])
        check(path.name, "instances", len(record["instances"]), len(projected["instances"]))
        summary["files"] += 1
        for raw, world in zip(record["instances"], projected["instances"], strict=True):
            plan = read_placement(path, instance_id=raw["instanceId"])
            check(path.name, "revision", revision, plan["revision"])
            _coordinates(path, plan, world)
            for field in ("instanceId", "status", "dimension", "receipt"):
                check(path.name, field, plan.get(field), world.get(field))
            summary[plan["status"]] += 1
            summary["markers"] += len(plan["markers"])
    require(summary["files"] > 0, "Expected at least one placement and projection pair")
    return summary


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("directory", type=Path)
    p.add_argument(
        "--placements", type=Path, help="Also compare a WorldStudio delivery folder against its projections."
    )
    p.add_argument(
        "--run-readers",
        action="store_true",
        help="Run trusted GameBridge, WorldStudio and studio_common locally.",
    )
    p.add_argument("--game", type=Path, default=Path(__file__).resolve().parents[2])
    p.add_argument(
        "--record", action="store_true", help="Create receivers.json once beside fixtures/ and readback/."
    )
    options = p.parse_args()
    root = options.directory.resolve()
    verify_index(root / "fixtures")
    verify_readback(root / "fixtures", root / "readback")
    file = root / RECORD
    require(
        not options.record or (options.run_readers and not file.exists()),
        "Use --run-readers with a fresh destination for --record",
    )
    doc = capture(root, options.game.resolve()) if options.run_readers else read_doc(file, FORMAT)
    result = verify_report(root, doc)
    if options.placements:
        result["placements"] = compare_placements(root, options.placements)
    if options.record:
        with file.open("xb") as output:
            output.write((json.dumps(doc, ensure_ascii=False, indent=2) + "\n").encode())
    print(dumps({**result, "mode": "readers" if options.run_readers else "offline"}))


if __name__ == "__main__":
    main()
