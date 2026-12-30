"""Reproduce offline arena round trips. Optional second implementation uses local vanilla classes."""

import argparse
import itertools
import math
import platform
import tempfile
from pathlib import Path

from studio_common.project import encode, fresh, read, save, staged_directory

from .arena import blocks, compile_arena
from .arena_review import build, measure
from .fixed import AIR
from .record import digest, pack_tile
from .vanilla.sample import _run_probe


def oracle(plans, cache, jdk):
    here = Path(__file__).resolve().parent
    sources = [here / "lab/src/main/java/dev/worldstudio/ArenaRays.java", here / "vanilla/ArenaCheck.java"]
    if not all(p.is_file() for p in sources):
        raise FileNotFoundError("Run the optional vanilla check from the MC Studio source checkout")
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        save(root / "in.json", plans)
        _run_probe(
            root,
            cache,
            jdk,
            sources,
            "dev.worldstudio.ArenaCheck",
            [root / "in.json", root / "out.json"],
            180,
        )
        return read(root / "out.json")


def materialize(scene, answer):
    if answer is None:
        return blocks(scene)
    if answer["revision"] != scene["revision"]:
        raise ValueError("Probe returned a different placement")
    x, y, z, u, v, w = scene["bounds"]
    order = itertools.product(range(z, w + 1), range(x, u + 1), range(y, v + 1))
    return {
        (i, j, k): answer["palette"][code] for (k, i, j), code in zip(order, answer["indices"], strict=True)
    }


def fixture(folder, scene, cells, *, answer=None, missing=()):
    """Write only synthetic data. No live session or installed game is implied."""
    low, high = scene["bounds"][1], scene["bounds"][4]
    dim = scene["dimension"]
    scope = "vanilla-offline" if answer is not None else "fixture"
    rays = answer["rays"] if answer is not None else measure(scene, cells, missing)
    doc = {
        "format": "world-readback/1",
        "seed": scene["seed"],
        "mods": [],
        "policy": "offline",
        "dimensions": {
            dim: {"minY": low, "maxY": high, "generator": "arena-fixture", "structuresEnabled": False}
        },
        "arena": {
            "scope": scope,
            "placementRevision": scene["revision"],
            "gameTime": 0,
            "dayTime": scene["dayTime"],
            "weather": scene["weather"],
            "rays": rays,
        },
        "tiles": [],
    }
    with staged_directory(folder) as out:
        for cx, cz in scene["chunks"]:
            record = {"dimension": dim, "cx": cx, "cz": cz, "gameTime": 0, "fetchNanos": 0}
            doc["tiles"].append(record)
            if [cx, cz] in missing:
                continue
            ids = {}
            rows = []
            for z in range(16 * cz, 16 * cz + 16):
                for x in range(16 * cx, 16 * cx + 16):
                    row = []
                    for y in range(low, high + 1):
                        state = cells.get((x, y, z), "minecraft:air")
                        code = ids.setdefault(state, len(ids))
                        if not row or row[-1] != code:
                            row.extend([y, code])
                        else:
                            row[-2] = y
                    rows.append(row)
            palette = [[s, s in AIR, s not in AIR, ""] for s in ids]
            data = pack_tile(
                {
                    "palette": palette,
                    "columns": rows,
                    "biomes": ["minecraft:plains"] * 256,
                    "base": [],
                    "starts": [],
                    "references": [],
                }
            )
            record["sha256"] = digest(data)
            tile = out / "tiles" / (record["sha256"] + ".json.gz")
            if not tile.exists():
                fresh(tile, data)
        save(out / "index.json", doc)
    return folder / "index.json"


def run(source, output, *, cache=None, jdk=None, layout=False, cover=None):
    if bool(cache) != bool(jdk):
        raise ValueError("Supply both --cache and --jdk, or omit both for fixture checks")
    doc = read(source)
    cover_doc = read(cover) if cover else None
    compile_arena(doc, cover=cover_doc)
    cases = ["flat", "wall", "slit", "dynamic"] if cover else ["flat", *doc["variants"]]
    if len(cases) > 12:
        raise ValueError("Use a smaller regression set (up to 12 cases per rotation)")
    rotations = [(doc["rotation"] + angle) % 360 for angle in (0, 90, 180, 270)]
    plans = [
        compile_arena({**doc, "rotation": rot}, case, cover={**cover_doc, "rotation": rot} if cover else None)
        for rot in rotations
        for case in cases
    ]
    answers = oracle(plans, cache, jdk) if jdk else [None] * len(plans)
    rows = []
    with staged_directory(output) as root:
        for scene, answer in zip(plans, answers, strict=True):
            case = scene["case"]
            angle = scene["transform"]["rotation"]
            base = root / str(angle)
            recipe = base / "arena.json"
            if case == "flat":
                save(recipe, {**doc, "rotation": angle})
                if cover:
                    save(base / "cover.json", {**cover_doc, "rotation": angle})
            cells = materialize(scene, answer)
            evidence = fixture(base / "inputs" / case, scene, cells, answer=answer)
            files = {"readback": evidence}
            if cover:
                files["cover"] = base / "cover.json"
            if case != "flat":
                files["baseline"] = base / "inputs/flat/index.json"
            result = build(recipe, base / case, files, case=case, layout=layout and angle == doc["rotation"])
            rays = result["predicted"]
            actual = read(evidence)["arena"]["rays"]
            errors = [
                math.dist(row["end"], actual[key]["end"])
                for key, row in rays.items()
                if "end" in row and "end" in actual[key]
            ]
            rows.append(
                {
                    "rotation": angle,
                    "case": case,
                    "scope": result["scope"],
                    "status": result["status"],
                    "report": f"{angle}/{case}/report.json",
                    "rays": len(rays),
                    "anchorRevision": scene["anchorRevision"],
                    "maxError": max(errors, default=None),
                }
            )
        # Deliberately contradict the expected placement, then exercise a missing target chunk.
        base = root / str(doc["rotation"])
        plan = plans[0]
        pos = tuple(map(math.floor, plan["anchors"]["aim"]))
        actual = blocks(plan)
        actual[pos] = "minecraft:stone"
        bad = fixture(root / "wrong-input", plan, actual)
        lost = fixture(root / "missing-input", plan, blocks(plan), missing=[[pos[0] // 16, pos[2] // 16]])
        failures = {}
        for key, path in (("wrong", bad), ("missing", lost)):
            inputs = {"readback": path}
            if cover:
                inputs["cover"] = base / "cover.json"
            result = build(base / "arena.json", root / key, inputs)
            failures[key] = result["status"]
        summary = {
            "format": "world-arena-regression/1",
            "scope": rows[0]["scope"],
            "python": platform.python_version(),
            "platform": platform.system(),
            "serverClipVerified": False,
            "placements": len(rows),
            "rays": sum(r["rays"] for r in rows),
            "pass": all(r["status"] == "pass" for r in rows)
            and failures == {"wrong": "failed", "missing": "incomplete"},
            "controls": failures,
        }
        save(root / "index.json", {**summary, "results": rows})
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("-o", "--output", type=Path, required=True)
    parser.add_argument("--cache", type=Path)
    parser.add_argument("--jdk", type=Path)
    parser.add_argument("--layout", action="store_true")
    parser.add_argument("--cover", type=Path)
    result = run(**vars(parser.parse_args()))
    print(encode(result))
    raise SystemExit(0 if result["pass"] else 1)
