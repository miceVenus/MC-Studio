"""Minimal, reproducible WEB integration probes. No level design, live placement or gameplay registration."""

from __future__ import annotations

import tempfile
from pathlib import Path

from blockstudio import Catalog, Scene, assemble, request, typed
from blockstudio.common import save
from blockstudio.state import add
from blockstudio.web import project_web, web_export, web_sample, web_verify
from blockstudio.web_io import check, dependency, publish, sha256, verify_dependencies

ORIGIN = (-80, 56, -64)
SIZE = (160, 96, 128)
NORTH = (-80, 56, -94)
DIMENSION = "aoa3:gardencia"
WALL = (0, 82, -17)
HOLE = (0, 80, -24)
BRIDGE = (0, 80, -20)


def core_scene():
    """Sparse test coordinates within the specified envelope. All block choices are disposable test probes."""
    s = Scene("web:garden_core", SIZE, origin=ORIGIN, title="I-03b · 坐标与几何样件")
    s.marker("boss_center", "spawn", (80, 26, 40), uid="boss_center", role="boss", facing="south")
    g = s.group("court", (80, 26, 40), uid="court")
    for i, p in enumerate(((-2, 0, -2), (2, 0, -2), (-2, 0, 2), (2, 0, 2)), 1):
        label = f"bud_{i}"
        g.marker(label, "spawn", p, uid=label, role="backup", facing="south")
    g.marker("merchant", "spawn", (4, 0, 0), uid="merchant", role="merchant", facing="west")
    for label, a, b, role in (
        ("footing", (-2, -1, -2), (2, -1, 2), "bearing"),
        ("bridge", (-1, -1, 3), (1, -1, 5), "bridge"),
        ("ledge", (3, -1, -1), (4, -1, 1), "overhang"),
    ):
        g.box(a, b, "minecraft:stone", uid=label + "_cells")
        g.marker(label, "region", a, to=b, uid=label, purpose="foundation", role=role, maxDrop=0)
    g.marker("entrance", "region", (-1, 0, 6), to=(1, 2, 7), uid="entrance", purpose="entrance", maxStep=1)
    g.marker("bounds", "region", (-7, 0, -6), to=(7, 6, 5), uid="bounds", purpose="arena")
    g.marker("start", "trigger", (-2, 0, -2), to=(2, 2, 2), uid="start", purpose="combat")
    g.marker("canopy", "region", (-4, 1, -4), to=(-2, 2, -2), uid="canopy", purpose="cover")
    g.marker("sky_gap", "region", (0, 3, -1), to=(1, 5, 0), uid="sky_gap", purpose="opening")
    g.marker(
        "entry_view",
        "camera",
        (0, 0, 8),
        uid="entry_view",
        eyeOffset=[0.5, 1.62, 0.5],
        target="@boss_center",
        fov=65,
    )
    g.marker("side_bridge", "socket", (4, -1, 0), uid="side_bridge", facing="east", connection="bridge")
    for i in range(12):
        x, z = (-6 if i < 6 else 6), 2 * (i % 6) - 5
        label = f"chest_{i + 1:02}"
        facing = "east" if x < 0 else "west"
        g.block(
            (x, 0, z), f"minecraft:chest[facing={facing},type=single,waterlogged=false]", uid=label + "_cell"
        )
        g.block((x, 1, z), "minecraft:air", uid=label + "_clear")
        g.marker(label, "loot", (x, 0, z), uid=label, purpose="chest", lootId=label)
    g.marker(
        "patrol",
        "path",
        (-2, 0, -2),
        uid="patrol",
        purpose="patrol",
        closed=True,
        pointOffset=[0.5, 0, 0.5],
        path=[(-2, 0, -2), (2, 0, -2), (2, 0, 2), (-2, 0, 2)],
    )
    g.curve(
        [(-4, 1, -5), (-3, 6, -3), (2, 2, -6), (4, 4, -5)],
        "minecraft:green_concrete",
        uid="vine",
        kind="bezier",
    )
    g.surface(
        [[(-4, 3, -4), (-2, 3, -4)], [(-4, 3, -2), (-2, 4, -2)]],
        "minecraft:cyan_concrete",
        uid="sample_patch",
    )
    g.marker(
        "flow", "vfx", (-4, 1, -5), uid="flow", pathUid="court/@vine", effect="web:probe_flow", range=0.5
    )
    g.marker("pool", "vfx", (1, 1, -1), uid="pool", effect="web:probe_specks", range=2)
    s.marker(
        "arc_reference",
        "path",
        (0, 0, 0),
        uid="arc_reference",
        purpose="distance_test",
        path=[(0, 0, 0), (3, 0, 0), (3, 0, 4)],
    )
    return s


def seam_scene():
    s = Scene("web:seams", (5, 5, 5), origin=(-2, 14, -2), title="I-03c · 跨区块和垂直分片")
    for x in (0, 4):
        for y in (0, 4):
            for z in (0, 4):
                s.block((x, y, z), "minecraft:stone")
    s.block((1, 1, 1), "minecraft:air")
    # (2,1,1) is intentionally omitted, even if a terrain sample reports solid stone there.
    s.block((2, 2, 1), "minecraft:oak_stairs[facing=east,half=bottom,shape=straight,waterlogged=false]")
    s.block(
        (1, 2, 2),
        "minecraft:chest[facing=north,type=single,waterlogged=false]",
        nbt={"id": "minecraft:chest", "Items": [], "probe": typed("long", 2**55 + 1)},
    )
    s.marker(
        "crossing",
        "path",
        (0, 1, 0),
        path=[(0, 1, 0), (1, 1, 1), (2, 2, 2), (4, 3, 4)],
        uid="crossing",
        purpose="seam",
        facing="east",
    )
    return s


def _call(args):
    result = request({"argv": [str(k) for k in args]})
    check(
        "request", "ok", True, result.get("ok"), str(result.get("error", "Check the native CLI invocation."))
    )
    return result


def _relocate(root):
    first = project_web(root, ORIGIN, dimension=DIMENSION, instance_id="core-a")
    second = project_web(root, NORTH, dimension=DIMENSION, instance_id="core-north")
    delta = (0, 0, -30)
    compared = 0

    def compare(a, b, name):
        nonlocal compared
        check("north.json", name, list(add(a, delta)), b)
        compared += 1

    for name, a in first["markers"].items():
        b = second["markers"][name]
        for key in ("uid", "kind", "data", "facing", "target", "targetUid", "pathUid"):
            check("north.json", name + "." + key, a.get(key), b.get(key))
        for key in ("at", "to", "feet", "eye", "look"):
            if key in a:
                compare(a[key], b[key], name + "." + key)
        for p, q in zip(a.get("path", []), b.get("path", []), strict=True):
            compare(p, q, name + ".path")
    for kind, field in (("paths", "points"), ("surfaces", "vertices")):
        for a, b in zip(first[kind], second[kind], strict=True):
            check("north.json", kind + ".uid", a["uid"], b["uid"])
            for p, q in zip(a[field], b[field], strict=True):
                compare(p, q, a["uid"])
            for key in ("arcLength", "closed", "triangles", "normals"):
                check("north.json", kind + "." + key, a.get(key), b.get(key))
    for a, b in zip(first["foundation"]["columns"], second["foundation"]["columns"], strict=True):
        check("north.json", "column.uid", a["uid"], b["uid"])
        compare([a["x"], a["bottom"], a["z"]], [b["x"], b["bottom"], b["z"]], a["uid"])
    for a, b in zip(first["pieces"], second["pieces"], strict=True):
        compare(a["at"], b["at"], a["id"])
    check("initial.json", "maxInclusive", [79, 151, 63], first["maxInclusive"])
    check("initial.json", "boss_center.at", [0, 82, -24], first["markers"]["boss_center"]["at"])
    check("initial.json", "boss_center.feet", [0.5, 82, -23.5], first["markers"]["boss_center"]["feet"])
    check("north.json", "boss_center.at", [0, 82, -54], second["markers"]["boss_center"]["at"])
    point = web_sample(root, "@arc_reference", 5)
    check("geometry.json", "distance=5", [3, 0, 2], point["point"])
    save(root / "initial.json", first)
    save(root / "north.json", second)
    return {
        "case": "I-03b",
        "ok": True,
        "space": "world",
        "status": "planned",
        "delta": delta,
        "comparedCoordinates": compared,
        "unchangedUidsAndDirections": True,
        "distanceCheck": point,
        "boss": {
            "local": [80, 26, 40],
            "initial": first["markers"]["boss_center"],
            "north": second["markers"]["boss_center"],
        },
        "externalSpawn": {"world": [0, 84, 80], "inTemplate": False, "owner": "WorldStudio"},
    }


def _seams(root, source, catalog):
    with tempfile.TemporaryDirectory() as tmp:
        scratch = Path(tmp)
        opts = ["--catalog", catalog, "--strict"] if catalog else []
        parts = _call(["split", source, "--height", 16, "-o", scratch / "parts", *opts])
        for key, other in (("count", 8), ("records", 11)):
            check("layout.json", key, other, parts[key])
        check(
            "layout.json", "native split", sha256(root / "layout.json"), sha256(scratch / "parts/layout.json")
        )
        join = _call(["join", root / "layout.json", "--compare", source, "-o", scratch / "joined.nbt", *opts])
        check("layout.json", "markers", 1, join["markers"])
        check("structure.nbt", "rejoined", sha256(root / "structure.nbt"), sha256(scratch / "joined.nbt"))
        scene = assemble(root)
        check("layout.json", "air", True, scene.grid[1, 1, 1].state.air)
        check("layout.json", "untouched", False, (2, 1, 1) in scene.grid)
        check("layout.json", "facing", "east", dict(scene.grid[2, 2, 1].state.properties)["facing"])
        check("layout.json", "long", typed("long", 2**55 + 1), scene.grid[1, 2, 2].nbt["probe"])
        return {
            "case": "I-03c",
            "ok": True,
            "split": {"height": 16, "count": parts["count"], "fingerprint": parts["fingerprint"]},
            "joinCompare": {k: v for k, v in join.items() if k != "output"},
            "equalTemplateSha256": sha256(root / "structure.nbt"),
            "air": [-1, 15, -1],
            "preserved": [0, 15, -1],
            "stairs": [0, 16, -1],
            "chest": [-1, 16, 0],
            "chestLong": str(2**55 + 1),
            "marker": "@crossing",
            "space": "world",
        }


def structures(dest, catalog=None):
    """Exercise the native split/join CLI and publish one ordinary build per test."""
    profile = Catalog.read(catalog)
    result = {}
    for key, build in (("core", core_scene), ("seams", seam_scene)):
        example = build()
        scene = example.compile(catalog=profile, strict=bool(catalog))
        with publish(Path(dest) / key) as root:
            # web_export publishes to a fresh folder. Copy only verified files into this staged sample.
            with tempfile.TemporaryDirectory() as temp:
                data = Path(temp) / "data"
                web_export(scene, data)
                for file in sorted(data.rglob("*")):
                    if file.is_file():
                        save(root / file.relative_to(data), file.read_bytes())
            source = example.save(root / "scene.json")
            proof = _relocate(root) if key == "core" else _seams(root, source, catalog)
            files = ["bundle.json", "scene.json"] + (["initial.json", "north.json"] if key == "core" else [])
            evidence = {
                "format": "web-structure-test/1",
                "id": scene.id,
                "revision": scene.project_revision,
                "dependencies": [
                    dependency(root, f, scene.id + "/" + f.split(".")[0], scene.project_revision)
                    for f in files
                ],
                **proof,
                "verification": web_verify(root),
            }
            save(root / "proof.json", evidence)
            verify_dependencies(root, evidence, "proof.json", required=files)
            result[key] = evidence["verification"]
    return result


def reference_grid(*, wall=False, hole=False, step=1, seed="771"):
    """Known ground, deliberately unsupported bridge/ledge and two independent single-cell defects."""
    size = 16 // step
    x0, z0 = -8, -30
    columns = []
    for i in range(size * size):
        x = x0 + i % size * step
        z = z0 + i // size * step
        top = 80
        if -1 <= x <= 1 and -18 <= z <= -17:
            top = 81
        if (-1 <= x <= 1 and -21 <= z <= -19) or (3 <= x <= 4 and -25 <= z <= -23):
            top = 77
        if wall and (x, z) == (WALL[0], WALL[2]):
            top += 1
        if hole and (x, z) == (HOLE[0], HOLE[2]):
            top -= 1
        columns.append([top, 1, 95, 0])
    return {
        "format": "studio-grid/1",
        "source": "reference",
        "dimension": DIMENSION,
        "seed": seed,
        "x0": x0,
        "z0": z0,
        "step": step,
        "size": size,
        "minY": 72,
        "maxY": 96,
        "sea": 74,
        "noiseY": 82,
        "biomes": ["minecraft:plains"],
        "blocks": ["minecraft:air", "minecraft:stone"],
        "biome": [0] * (size**2),
        "columns": columns,
        "noise": {},
    }


def grids(dest):
    cases = {
        "clear": {},
        "wall": {"wall": True},
        "hole": {"hole": True},
        "obstructed": {"wall": True, "hole": True},
        "coarse": {"step": 2},
    }
    with publish(Path(dest) / "terrain") as root:
        for name, options in cases.items():
            save(root / (name + ".json"), reference_grid(**options))
    return list(cases)


def validation_examples(source):
    """Compare an edited copy. All corruption tests use disposable temp files."""
    import copy
    import shutil

    from blockstudio import StudioError, compile_scene, validate_web
    from blockstudio.common import load

    raw = load(source / "scene.json")
    before = sha256(source / "bundle.json")
    edited = copy.deepcopy(raw)
    group = next(node for node in edited["nodes"] if node.get("uid") == "court")
    group["nodes"] = [row for row in group["nodes"] if row.get("uid") != "bud_2"]
    next(row for row in group["nodes"] if row.get("uid") == "bud_1")["name"] = "renamed"
    report = validate_web(compile_scene(edited), previous=source)
    check("changes", "invalidated", ["court/@bud_2"], [r["uid"] for r in report["invalidated"]])
    check("changes", "renamed", ["court/@bud_1"], [r["uid"] for r in report["renamed"]])
    failed = {}
    with tempfile.TemporaryDirectory() as tmp:
        temp = Path(tmp)
        candidate = temp / "unpublished"
        broken = copy.deepcopy(raw)
        for group in broken["nodes"]:
            for node in group.get("nodes", []):
                if node.get("uid") == "flow":
                    node["data"]["pathUid"] = "court/@removed"

        def reject(test, code, fn, *args):
            try:
                fn(*args)
            except StudioError as exc:
                check("negative.json", test, code, exc.code)
                failed[test] = exc.as_dict()
            else:
                raise AssertionError(f"Expected {code} for {test}")

        reject("danglingVfx", "web_marker", web_export, compile_scene(broken), candidate)
        check("negative.json", "failedPublish", False, candidate.exists())
        release = shutil.copytree(source, temp / "modified")
        original = (release / "markers.json").read_bytes()
        save(release / "markers.json", original + b" ")
        reject("staleDigest", "dependency_hash", web_verify, release)
        save(release / "markers.json", original)
        save(release / "bundle.json", {**load(release / "bundle.json"), "format": "web-structure/9"})
        reject("unknownMajor", "version", web_verify, release)
        outside = copy.deepcopy(raw)
        outside["nodes"][0]["at"] = [80, 28, 144]
        out = request([{"command": "web validate", "args": ["-"], "stdin": outside}])["results"][0]
        check("negative.json", "outOfBounds", False, out["ok"])
        check("negative.json", "outsideWorld", [0, 84, 80], list(out["error"]["world"]))
        failed["externalSpawn"] = out["error"]
    check("bundle.json", "unchanged", before, sha256(source / "bundle.json"))
    web_verify(source)
    return {
        "renamed": report["renamed"],
        "invalidated": report["invalidated"],
        "rejections": failed,
        "previousIntact": True,
    }


def site_evidence(fixtures):
    from blockstudio import TerrainGrid, assess_site

    root = Path(fixtures)
    source = root / "core"
    plan = project_web(source, ORIGIN, dimension=DIMENSION, instance_id="core-a")
    ids = {
        "clear": {},
        "wall": {"blocked_entrance": WALL},
        "hole": {"missing_support": HOLE},
        "obstructed": {"blocked_entrance": WALL, "missing_support": HOLE},
        "coarse": {"unknown": None},
    }
    proof = {}
    for key, expected in ids.items():
        grid = TerrainGrid.read(root / "terrain" / (key + ".json"), dimension=DIMENSION, seed="771")
        report = assess_site(source, grid, ORIGIN, dimension=DIMENSION, seed="771", instance_id="core-a")
        check(key, "issues", len(expected), report["total"])
        check(
            key,
            "coordinates",
            expected,
            {row["rule"]: tuple(row["world"]) if row["world"] else None for row in report["issues"]},
        )
        if key != "coarse":
            check(key, "bridge.air", "minecraft:air", grid.block(BRIDGE))
            check(key, "ignored", 15, report["skippedColumns"])
        proof[key] = report
    proof["missing"] = assess_site(
        source, None, ORIGIN, dimension=DIMENSION, seed="771", instance_id="core-a"
    )
    check("missing", "status", "unknown", proof["missing"]["status"])
    return proof, plan


def _evidence(root, filename, kind, paths, info):
    from blockstudio.common import load
    from blockstudio.markers import digest

    deps = []
    for name in paths:
        doc = load(root / name) if name.endswith(".json") else {}
        rev = doc.get("revision", doc.get("project_revision"))
        deps.append(dependency(root, name, "blockstudio:handoff/" + name, rev))
    record = {
        "format": kind,
        "id": "blockstudio:handoff/" + filename.split(".")[0],
        "revision": digest({"dependencies": deps, **info}),
        "dependencies": deps,
        **info,
    }
    verify_dependencies(root, record, filename, required=paths)
    save(root / filename, record)
    return record


def reports(fixtures, *, cross=None):
    from blockstudio import TerrainGrid
    from blockstudio.common import load

    root = Path(fixtures)
    diagnostics = validation_examples(root / "core")
    _evidence(
        root, "negative.json", "web-validation-test/1", ["core/scene.json", "core/bundle.json"], diagnostics
    )
    proof, plan = site_evidence(root)
    terrain = ["core/bundle.json", "seams/bundle.json"]
    before = sha256(root / "seams/structure.nbt")
    maps = {}
    for k in ("clear", "wall", "hole", "obstructed", "coarse"):
        name = f"terrain/{k}.json"
        terrain.append(name)
        sample = TerrainGrid.read(root / name)
        if k in ("obstructed", "coarse", "clear"):
            image = f"terrain/{k}.png"
            overlay = sample.map(root / image, projection=plan, report=proof[k])
            maps[k] = {**overlay, "output": image}
            terrain.append(image)
    # Rebuild from the editable source while the terrain layer is still in memory.
    scene = seam_scene().compile()
    with tempfile.TemporaryDirectory() as temp:
        web_export(scene, Path(temp) / "struct")
        check("seams/structure.nbt", "terrainExclusion", before, sha256(Path(temp) / "struct/structure.nbt"))
        check("seams/structure.nbt", "untouched", None, scene.grid.get((2, 1, 1)))
    _evidence(
        root,
        "site.json",
        "web-site-test/1",
        terrain,
        {
            "case": "I-04a",
            "ok": True,
            "evidence": "synthetic",
            "authority": "BlockStudio offline checks",
            "dimension": DIMENSION,
            "space": "world",
            "neverExportTerrain": True,
            "seamsSha256": before,
            "results": proof,
            "maps": maps,
            "openBridge": list(BRIDGE),
        },
    )
    if cross:
        report = load(cross) if isinstance(cross, (Path, str)) else cross
        for row in report["reference"]:
            check(
                "grid-check.json", row["name"], sha256(root / "terrain" / row["name"]), row["grid"]["sha256"]
            )
        _evidence(
            root,
            "grid-check.json",
            "web-grid-test/1",
            [p for p in terrain if p.endswith(".json") and p.startswith("terrain/")],
            report,
        )


def index(fixtures):
    from blockstudio.common import load
    from blockstudio.web_io import read_doc

    root = Path(fixtures)
    for sub in ("core", "seams"):
        web_verify(root / sub)
        proof = load(root / sub / "proof.json")
        verify_dependencies(root / sub, proof, "proof.json")
    altar = read_doc(root / "altar/fixture.json", "web-altar-fixture/1")
    verify_dependencies(
        root / "altar",
        altar,
        "fixture.json",
        required=["altar.markers.json", "altar.nbt", "manifest.json", "battle.json"],
    )
    for name in ("proof", "receipt"):
        if (root / f"altar/{name}.json").exists():
            record = read_doc(root / f"altar/{name}.json", "web-altar-test/1")
            verify_dependencies(root / "altar", record, name + ".json", required=["fixture.json"])
            check(name, "fixtureSha256", sha256(root / "altar/fixture.json"), record["fixtureSha256"])
            check(name, "ok", True, record["ok"])
    files = sorted(
        p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file() and p != root / "index.json"
    )
    return _evidence(
        root,
        "index.json",
        "web-blockstudio-handoff/1",
        files,
        {
            "scope": ["BS-01", "BS-02", "BS-03", "BS-04", "BS-05"],
            "cases": {
                "I-03a": {
                    "fixture": "altar/fixture.json",
                    "replay": "altar/battle.json",
                    "evidence": [s for s in ("altar/proof.json", "altar/receipt.json") if s in files],
                },
                "I-03b": {
                    "fixture": "core/bundle.json",
                    "evidence": "core/proof.json",
                    "coordinates": ["core/initial.json", "core/north.json"],
                    "status": "planned",
                },
                "I-03c": {"fixture": "seams/bundle.json", "evidence": "seams/proof.json"},
                "I-04a": {"evidence": "site.json", "source": "reference", "targetWorld": "unverified"},
            },
            "negativeTests": "negative.json",
            "readerParity": "grid-check.json" if "grid-check.json" in files else None,
        },
    )


def verify_index(fixtures):
    from blockstudio.markers import digest
    from blockstudio.web_io import read_doc

    root = Path(fixtures)
    record = read_doc(root / "index.json", "web-blockstudio-handoff/1")
    pins = verify_dependencies(
        root,
        record,
        "index.json",
        required=[
            "altar/fixture.json",
            "core/bundle.json",
            "seams/bundle.json",
            "site.json",
            "negative.json",
            "core/geometry.json",
        ],
    )
    check(
        "index.json",
        "revision",
        record["revision"],
        digest({k: v for k, v in record.items() if k not in ("format", "id", "revision")}),
    )
    for key in ("core", "seams"):
        web_verify(root / key)
    for rel in pins:
        if not rel.endswith(".json"):
            continue
        page = read_doc(root / rel)
        if str(page.get("format", "")).startswith("web-"):
            verify_dependencies((root / rel).parent, page, rel)
    return {"verified": True, "revision": record["revision"], "files": len(pins), "cases": record["cases"]}


def main():
    import argparse

    from blockstudio.common import dumps

    from .web_altar import attach_evidence, baseline

    p = argparse.ArgumentParser(description=__doc__)
    mode = p.add_mutually_exclusive_group(required=True)
    mode.add_argument("-o", "--out", type=Path, help="New output directory for the fixtures")
    mode.add_argument(
        "--verify", type=Path, help="Verify an existing fixtures directory without other studios"
    )
    p.add_argument(
        "--game",
        type=Path,
        default=Path(__file__).resolve().parents[2],
        help="Trusted workspace with sibling studios",
    )
    p.add_argument("--catalog", help="Optional 1.21.1 block catalogue for strict verification")
    p.add_argument("--evidence", help="Matching CRAB-15 result from examples.web_altar")
    p.add_argument("--receipt", help="Matching second result including GameBridge.resolved")
    p.add_argument(
        "--cross-check", action="store_true", help="Also run the trusted WorldStudio engine through Node.js"
    )
    args = p.parse_args()
    if args.verify:
        print(dumps(verify_index(args.verify)))
        return
    with publish(args.out) as dest:
        baseline(args.game / "BattleStudio", dest / "altar")
        if args.evidence:
            attach_evidence(dest / "altar", args.evidence)
        if args.receipt:
            attach_evidence(dest / "altar", args.receipt, receipt=True)
        structures(dest, args.catalog)
        grids(dest)
        cross = None
        if args.cross_check:
            from .web_world_check import cross_check

            cross = cross_check(args.game, dest)
        reports(dest, cross=cross)
        index(dest)
        result = verify_index(dest)
    print(dumps(result))


if __name__ == "__main__":
    main()
