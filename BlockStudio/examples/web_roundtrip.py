"""Optional end-to-end round trip in a private minimal test world using the installed sibling studios."""

from __future__ import annotations

import argparse
from pathlib import Path

from blockstudio import TerrainGrid, assemble, project_web, web_verify
from blockstudio.common import dumps, load, require, save
from blockstudio.markers import digest
from blockstudio.state import add
from blockstudio.web_io import check, dependency, publish, sha256, verify_dependencies

from .web_handoff import NORTH, ORIGIN
from .web_lab import private_lab

DIMENSION = "minecraft:overworld"


def sample(client, target, x, z, y):
    from WorldStudio.bridge import sample as world_sample

    result = world_sample(
        client,
        target,
        dimension=DIMENSION,
        seed="771",
        x0=x,
        z0=z,
        size=16,
        step=1,
        noise_y=y,
        batch=64,
        generate=False,
        retries=0,
    )
    require(
        result["complete"], "WorldStudio returned an incomplete sample", "grid_incomplete", receipt=result
    )
    grid = TerrainGrid.read(target, dimension=DIMENSION, seed="771")
    check("source.json", "session", client.meta["session"], load(target / "source.json")["session"])
    return grid


def _match_region(before, placed, restored, scene, origin):
    """Check all 98,304 sampled cells. Only explicit template records may differ."""
    info = before.summary()
    modified = {}
    for p, cell in scene.grid.items():
        modified[add(origin, p)] = cell.state.id
    written = kept = changed = 0
    for i in range(info["sampleCount"]):
        x, z = before.position(i)
        columns = [g.column(x, z, expand=True)["blocks"] for g in (before, placed, restored)]
        check("after/grid.json", f"column[{i}]", columns[0], columns[2])
        for j, (a, b) in enumerate(zip(*columns[:2], strict=True)):
            world = (x, info["minY"] + j, z)
            if world in modified:
                written += 1
            else:
                kept += 1
            changed += a != b
            check("placed/grid.json", str(world), modified.get(world, a), b)
    check("placed/grid.json", "sampled template cells", len(scene.grid), written)
    return {
        "written": written,
        "unchangedOutsideWrites": kept,
        "changedBlockIds": changed,
        "restoredCells": kept + written,
        "restoredExactly": True,
    }


def _run_layout(client, fixtures, samples, key, sub, origin, x, z, y):
    from gamebridge.layout import step

    bundle = fixtures / sub
    plan = project_web(bundle, origin, dimension=DIMENSION)
    scene = assemble(bundle)
    base = samples / key
    before = sample(client, base / "before", x, z, y)
    options = {
        "dimension": DIMENSION,
        "policy": "loaded",
        "seed": "771",
        "revision": plan["revision"],
        "batch": 2,
    }
    if list(origin) != plan["sourceOrigin"]:
        options["origin"] = list(origin)
    receipt = client.place_layout(bundle, **options)
    try:
        require(
            receipt["state"] == "complete",
            "The independent layout did not complete",
            "placement",
            receipt=receipt,
        )
        for field, target in {
            "structureId": scene.id,
            "origin": list(origin),
            "space": "world",
            "dimension": DIMENSION,
            "session": client.meta["session"],
            "markerSha256": plan["marker_sha256"],
            "layoutSha256": sha256(bundle / "layout.json"),
            "revision": plan["revision"],
        }.items():
            check(key, field, target, receipt[field])
        check(key, "resolved marker count", len(plan["markers"]), len(receipt["resolved"]))
        for path, m in plan["markers"].items():
            resolved = receipt["resolved"][path]
            for field in ("uid", "kind", "at", "feet", "facing", "to", "path"):
                if field in m:
                    check(key, path + "." + field, m[field], resolved.get(field))
        check(
            key,
            "piece coordinates",
            [p["at"] for p in plan["pieces"]],
            [p["origin"] for p in receipt["coordinates"]],
        )
        placed = sample(client, base / "placed", x, z, y)
        detail = placed.compare_nbt(bundle / "structure.nbt", origin)
        check(key, "template sample", True, detail["verified"], str(detail["issues"][:1]))
        extra = {}
        if sub == "seams":
            for label, world in (
                ("air", [-1, 15, -1]),
                ("preserved", [0, 15, -1]),
                ("stairs", [0, 16, -1]),
                ("chest", [-1, 16, 0]),
            ):
                actual = step(client, receipt, action="inspect", pos=world)
                check(key, label, placed.block(world), actual["type"])
                extra[label] = {"before": before.block(world), "observed": actual}
            check(key, "air", "minecraft:air", extra["air"]["observed"]["type"])
            check(key, "preserved", extra["preserved"]["before"], extra["preserved"]["observed"]["type"])
            check(key, "stairs.facing", True, "facing=east" in extra["stairs"]["observed"]["state"])
            check(
                key,
                "chest.blockEntity",
                True,
                "minecraft:chest" in str(extra["chest"]["observed"]["blockEntity"]),
            )
    finally:
        reset = client.reset_layout(receipt)
        check(key, "state", "restored", reset["state"])
    after = sample(client, base / "after", x, z, y)
    return {
        "case": key,
        "sample": sub,
        "receipt": receipt,
        "reset": reset,
        "readback": detail,
        "verification": _match_region(before, placed, after, scene, origin),
        "inspected": extra,
    }


def _run_altar(client, fixtures, samples):
    root = fixtures / "altar"
    fixture = load(root / "fixture.json")
    verify_dependencies(root, fixture, "fixture.json", required=("altar.nbt", "altar.markers.json"))
    results = []
    for i, placement in enumerate(fixture["placements"]):
        client.call("reset")
        phase = "altar-" + str(i + 1)
        origin = placement["origin"]
        receipt = client.paste(
            root / "altar.nbt",
            origin,
            root / "altar.markers.json",
            revision=fixture["revision"],
            templateSha256=sha256(root / "altar.nbt"),
            markersSha256=sha256(root / "altar.markers.json"),
        )
        check(phase, "revision", fixture["revision"], receipt["revision"])
        check(phase, "actual feet", placement["worldFeet"], receipt["resolved"]["guardian"]["feet"])
        sample_grid = sample(client, samples / phase, origin[0] - 3, origin[2] - 3, 208)
        detail = sample_grid.compare_nbt(root / "altar.nbt", receipt["worldOrigin"])
        check(phase, "template sample", True, detail["verified"], str(detail["issues"][:1]))
        results.append({"case": phase, "sample": "altar", "receipt": receipt, "readback": detail})
    client.call("reset")
    return results


def run(fixtures, destination, evidence, game, *, runtime=None, jdk=None):
    fixtures = Path(fixtures).resolve()
    for name in ("core", "seams"):
        web_verify(fixtures / name)
    with publish(destination) as output:
        with private_lab(game, evidence, runtime=runtime, jdk=jdk, extended=True) as client:
            status = client.call("freeze")
            check("status", "frozen", True, status["frozen"])
            cases = _run_altar(client, fixtures, output)
            for key, sub, origin, x, z, y in (
                ("initial", "core", ORIGIN, -8, -30, 82),
                ("north", "core", NORTH, -8, -60, 82),
                ("seams", "seams", (-2, 14, -2), -8, -8, 15),
            ):
                cases.append(_run_layout(client, fixtures, output, key, sub, origin, x, z, y))
            meta = {
                k: client.meta[k]
                for k in ("id", "session", "seedText", "mods", "profile", "minecraft", "loader", "extended")
            }
            ids = {r["receipt"]["instanceId"] for r in cases}
            check("report.json", "unique instances", len(cases), len(ids))
        deps = []
        for f in sorted(output.rglob("*.json")):
            rel = f.relative_to(output).as_posix()
            doc = load(f)
            deps.append(dependency(output, rel, "blockstudio:readback/" + rel, doc.get("revision")))
        report = {
            "format": "web-blockstudio-readback/1",
            "id": "blockstudio:readback",
            "revision": digest(deps),
            "dependencies": deps,
            "environment": meta,
            "dimension": DIMENSION,
            "scope": "isolated block ID readback",
            "engine": "WorldStudio.bridge.sample",
            "cases": cases,
            "ok": True,
        }
        save(output / "report.json", report)
        verify_dependencies(output, report, "report.json")
    return {
        "ok": True,
        "samples": len(deps) // 2,
        "cases": [(c["case"], c["readback"]["matched"]) for c in cases],
        "report": str(Path(destination) / "report.json"),
    }


def verify_readback(fixtures, samples):
    """Offline replay of all assertions against the saved GameBridge receipts and WorldStudio columns."""
    from blockstudio.web_io import read_doc

    root = Path(samples)
    fixtures = Path(fixtures)
    report = read_doc(root / "report.json", "web-blockstudio-readback/1")
    pins = verify_dependencies(root, report, "report.json")
    check("report.json", "revision", digest(report["dependencies"]), report["revision"])
    check("report.json", "dimension", DIMENSION, report["dimension"])
    check("report.json", "ok", True, report["ok"])
    expect = ["altar-1", "altar-2", "initial", "north", "seams"]
    check("report.json", "cases", expect, [row["case"] for row in report["cases"]])
    check(
        "report.json", "distinctInstances", 5, len({row["receipt"]["instanceId"] for row in report["cases"]})
    )
    environment = report["environment"]
    session = environment["session"]
    matched = restored = 0

    def read_grid(path):
        for name in ("source.json", "grid.json"):
            check("report.json", path + "/" + name, True, path + "/" + name in pins)
        src = read_doc(root / path / "source.json", "web-grid-source/1")
        check(path, "session", session, src["session"])
        check(path, "policy", "loaded", src["policy"])
        return TerrainGrid.read(root / path, dimension=DIMENSION, seed=environment["seedText"])

    for i, row in enumerate(report["cases"]):
        key = row["case"]
        sub = "altar" if i < 2 else "core" if i < 4 else "seams"
        check(key, "sample", sub, row["sample"])
        bundle = fixtures / sub
        receipt = row["receipt"]
        check(key, "session", session, receipt["context"]["session"])
        check(key, "dimension", DIMENSION, receipt["dimension"])
        if sub == "altar":
            template = bundle / "altar.nbt"
            fixture = load(bundle / "fixture.json")
            verify_dependencies(bundle, fixture, "fixture.json", required=("altar.nbt", "altar.markers.json"))
            origin = receipt["worldOrigin"]
            check(key, "arena", fixture["placements"][i]["origin"], receipt["origin"])
            check(key, "feet", fixture["placements"][i]["worldFeet"], receipt["resolved"]["guardian"]["feet"])
            check(key, "revision", fixture["revision"], receipt["revision"])
            check(key, "sha256", sha256(template), receipt["sha256"])
            placed = read_grid(key)
        else:
            template = bundle / "structure.nbt"
            origin = receipt["origin"]
            expected = {"initial": ORIGIN, "north": NORTH, "seams": (-2, 14, -2)}[key]
            check(key, "origin", list(expected), origin)
            plan = project_web(bundle, origin, dimension=DIMENSION)
            check(key, "layoutSha256", sha256(bundle / "layout.json"), receipt["layoutSha256"])
            check(key, "revision", plan["revision"], receipt["revision"])
            check(key, "markerSha256", plan["marker_sha256"], receipt["markerSha256"])
            check(key, "state", "complete", receipt["state"])
            check(key, "reset.state", "restored", row["reset"]["state"])
            check(key, "reset.instanceId", receipt["instanceId"], row["reset"]["instanceId"])
            for path, m in plan["markers"].items():
                for field in ("uid", "kind", "at", "feet", "facing", "to", "path"):
                    if field in m:
                        check(key, path + "." + field, m[field], receipt["resolved"][path][field])
            before, placed, after = [read_grid(key + "/" + stage) for stage in ("before", "placed", "after")]
            result = _match_region(before, placed, after, assemble(bundle), origin)
            check(key, "verification", result, row["verification"])
            restored += result["restoredCells"]
        detail = placed.compare_nbt(template, origin)
        check(key, "readback", detail, row["readback"])
        check(key, "verified", True, detail["verified"])
        matched += detail["matched"]
    return {
        "ok": True,
        "session": session,
        "dimension": DIMENSION,
        "instances": len(expect),
        "samples": len(pins) // 2,
        "matched": matched,
        "restored": restored,
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("fixtures", type=Path)
    cli.add_argument("-o", "--out", type=Path, help="New folder for the portable report and sampled columns")
    cli.add_argument("--evidence", type=Path, help="New private folder for the disposable game world")
    cli.add_argument("--game", type=Path, default=Path(__file__).resolve().parents[2])
    cli.add_argument("--runtime", type=Path)
    cli.add_argument("--jdk", type=Path)
    cli.add_argument("--verify", type=Path, help="Only read an existing report and sample directory")
    args = cli.parse_args()
    if args.verify:
        print(dumps(verify_readback(args.fixtures, args.verify)))
    elif not args.out or not args.evidence:
        cli.error("Launching a fresh test requires --out and --evidence")
    else:
        print(
            dumps(run(args.fixtures, args.out, args.evidence, args.game, runtime=args.runtime, jdk=args.jdk))
        )
