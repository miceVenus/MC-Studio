"""Compare placement geometry, recorded world columns and optional independent game clips."""

import math
from pathlib import Path

from studio_common.project import read, revision, save, staged_directory

from .arena import blocks, compile_arena, require
from .arena_shapes import boxes, trace
from .atlas_checks import point, ray
from .atlas_edit import make_layout
from .fixed import xyz
from .readback import Snapshot, agrees
from .record import Capture

EPS = 1e-5


def capture(bridge, source, output, *, case="flat", cover=None, instance=None):
    """Only read an already placed, frozen arena. No game launch, teleport, writes or generation."""
    scene = compile_arena(read(source), case, cover=read(cover) if cover is not None else None)
    dim = scene["dimension"]
    require(
        bridge.meta.get("profile") == "minimal",
        "/profile",
        "isolated minimal session",
        bridge.meta.get("profile"),
    )
    with staged_directory(output) as folder:
        snapshot = Capture(bridge, folder / "readback")
        require(snapshot.index["seed"] == scene["seed"], "/seed", scene["seed"], snapshot.index["seed"])
        a = snapshot.call(dim, "arena", rays=scene["rays"])
        stamp = {k: a[k] for k in ("weather", "dayTime", "gameTime", "rays")}
        stamp.update(scope="worldprobe", placementRevision=scene["revision"])
        if instance is not None:
            require(
                isinstance(instance, dict)
                and instance.get("dimension") == dim
                and all(isinstance(instance.get(k), str) and instance[k] for k in ("actor", "cast"))
                and type(instance.get("startGameTime")) is int
                and 0 <= instance["startGameTime"] <= a["gameTime"],
                "/instance",
                "actor, cast, matching dimension and startGameTime",
                instance,
            )
            stamp.update(instance=instance, skillTick=a["gameTime"] - instance["startGameTime"])
        for cx, cz in scene["chunks"]:
            snapshot.tile(dim, cx, cz, base=False)
        ticks = {r["gameTime"] for r in snapshot.index["tiles"]}
        require(ticks == {a["gameTime"]}, "/gameTime", "one frozen server tick", sorted(ticks))
        snapshot.index["arena"] = stamp
        snapshot.finish()
    return Path(output) / "readback/index.json"


def recorded(source, scene):
    s = Snapshot(Path(source))
    dim = scene["dimension"]
    m = s.meta
    require(m["seed"] == scene["seed"], "/readback/seed", scene["seed"], m["seed"])
    require(dim in m["dimensions"], "/readback/dimension", dim, list(m["dimensions"]))
    stamp = m.get("arena", {})
    require(isinstance(stamp, dict), "/readback/arena", "object", type(stamp).__name__)
    if stamp:
        require(
            stamp.get("placementRevision") == scene["revision"],
            "/readback/arena/placementRevision",
            scene["revision"],
            stamp.get("placementRevision"),
            "arena.stale",
        )
        require(
            stamp.get("scope") in ("worldprobe", "fixture", "vanilla-offline"),
            "/readback/arena/scope",
            "worldprobe, fixture or vanilla-offline",
            stamp.get("scope"),
        )
    coords = {tuple(k) for k in scene["chunks"]}
    ticks = {r.get("gameTime") for r in m["tiles"] if r["dimension"] == dim and (r["cx"], r["cz"]) in coords}
    if stamp:
        require(
            type(stamp.get("gameTime")) is int and ticks <= {stamp["gameTime"]},
            "/readback/gameTime",
            "one frozen tick",
            list(ticks),
        )
        if stamp["scope"] == "worldprobe":
            require(m.get("policy") == "loaded", "/readback/policy", "loaded", m.get("policy"))
        if "instance" in stamp:
            who = stamp["instance"]
            require(
                isinstance(who, dict)
                and who.get("dimension") == dim
                and all(isinstance(who.get(k), str) and who[k] for k in ("actor", "cast"))
                and type(who.get("startGameTime")) is int
                and type(stamp.get("skillTick")) is int
                and stamp["skillTick"] == stamp["gameTime"] - who["startGameTime"] >= 0,
                "/readback/arena/instance",
                "cast, actor, dimension and matching cast clock",
                who,
            )
    info = m["dimensions"][dim]
    x0, y0, z0, x1, y1, z1 = scene["bounds"]
    require(
        info["minY"] <= y0 <= y1 <= info["maxY"], "/readback/dimensions", "arena within build height", info
    )
    missing = [k for k in scene["chunks"] if s.catalog.get((dim, *k)) is None]
    result = {}
    for x in range(x0, x1 + 1):
        for z in range(z0, z1 + 1):
            col = s.column(dim, x, z)
            if col is not None:
                for y in range(y0, y1 + 1):
                    result[x, y, z] = col[y - info["minY"]][0]
    return (
        result,
        missing,
        stamp,
        {
            "indexRevision": revision(m),
            "mods": revision(m.get("mods")),
            "dimension": info,
            "policy": m.get("policy"),
        },
    )


def measure(scene, cells, missing=()):
    missing = {tuple(k) for k in missing}
    result = {}
    for k, r in scene["rays"].items():
        path = sorted({(x // 16, z // 16) for x, _, z in ray(r["start"], r["end"])})
        hit = trace(cells.get, **r)
        if k == "beam":
            aim = math.dist(r["start"], scene["anchors"]["aim"])
            hit["beforeAim"] = hit["distance"] < aim - EPS if "distance" in hit else None
        result[k] = {**hit, "chunks": path, "unloaded": [c for c in path if c in missing]}
    return result


def same(a, b):
    return (
        a["status"] == b["status"]
        and a.get("at") == b.get("at")
        and "end" in a
        and "end" in b
        and math.dist(a["end"], b["end"]) <= EPS
    )


def differences(before, after):
    """The nearer endpoint identifies the added obstruction or the block that was removed."""
    changes = []
    for k, a in before.items():
        b = after[k]
        if "unknown" in (a["status"], b["status"]) or same(a, b):
            continue
        near = min((h for h in (a, b) if "at" in h), key=lambda h: h["distance"], default=None)
        changes.append(
            {
                "ray": k,
                "column": [near["at"][0], near["at"][2]] if near else None,
                "from": a.get("at"),
                "to": b.get("at"),
                "fromEnd": a["end"],
                "toEnd": b["end"],
            }
        )
    return changes


def compare_rays(predicted, recorded_rays):
    require(isinstance(recorded_rays, dict), "/readback/arena/rays", "ray map", type(recorded_rays).__name__)
    issues = []
    for key, expected in predicted.items():
        r = recorded_rays.get(key)
        require(r is None or isinstance(r, dict), "/readback/arena/rays/" + key, "ray object", r)
        if not r or r.get("status") == "unknown" or expected["status"] == "unknown":
            issues.append({"ray": key, "code": "unobserved"})
            continue
        require(
            r.get("status") in ("clear", "blocked")
            and point(r.get("end"))
            and (xyz(r.get("at")) if r["status"] == "blocked" else "at" not in r),
            "/readback/arena/rays/" + key,
            "clip result with end and optional block",
            r,
        )
        length = r.get("distance")
        if (
            not same(expected, r)
            or type(length) not in (float, int)
            or abs(length - expected["distance"]) > EPS
            or ("state" in expected and not agrees(expected["state"], str(r.get("state"))))
        ):
            issues.append(
                {
                    "ray": key,
                    "code": "endpoint",
                    "expected": expected["end"],
                    "actual": r["end"],
                    "expectedBlock": expected.get("at"),
                    "actualBlock": r.get("at"),
                    "expectedDistance": expected["distance"],
                    "actualDistance": length,
                    "error": math.dist(r["end"], expected["end"]),
                }
            )
    return issues


def columns(scene, expected, observed):
    x0, y0, z0, x1, y1, z1 = scene["bounds"]
    table = []
    wrong = []
    for z in range(z0, z1 + 1):
        for x in range(x0, x1 + 1):
            row = {"xz": [x, z]}
            for name, cells in (("design", expected), ("readback", observed)):
                if cells is None:
                    continue
                if (x, y0, z) not in cells:
                    row[name] = None
                    continue
                top = None
                surface = None
                clear = 0
                unknown = False
                for y in range(y0, y1 + 1):
                    p = x, y, z
                    state = cells[p]
                    if name == "readback" and not agrees(expected[p], state):
                        wrong.append({"at": list(p), "expected": expected[p], "actual": state})
                    shape = boxes(state)
                    unknown |= shape is None
                    if shape:
                        top = y
                        surface = y + max(part[4] for part in shape)
                    if y > y0 and shape == () and clear == y - y0 - 1:
                        clear += 1
                row[name] = {
                    "ground": y0 if boxes(cells[x, y0, z]) else None,
                    "top": None if unknown else top,
                    "surfaceY": None if unknown else surface,
                    "clearLayers": clear,
                    "unknownShape": unknown,
                }
            table.append(row)
    return table, wrong


def check_anchors(scene, cells):
    checks = []
    for name in ("boss", "player", "sidestep"):
        x, y, z = scene["anchors"][name]
        feet = tuple(map(math.floor, (x, y, z)))
        below = (feet[0], feet[1] - 1, feet[2])
        # Feet and two blocks of headroom. Actor-specific hitboxes belong to BattleStudio.
        support = boxes(cells.get(below))
        if support is not None and not any(
            a <= x - feet[0] < u and c <= z - feet[2] < w and abs(below[1] + v - y) < EPS
            for a, _, c, u, v, w in support
        ):
            checks.append({"id": name, "code": "no_support", "at": list(below)})
        for j in (0, 1):
            p = feet[0], feet[1] + j, feet[2]
            if boxes(cells.get(p)):
                checks.append({"id": name, "code": "occupied", "at": list(p)})
    return checks


def review(scene, flat, files):
    design = blocks(scene)
    predicted = measure(scene, design)
    reference = measure(flat, blocks(flat))
    problems = check_anchors(scene, design)
    unresolved = [k for k, h in predicted.items() if h["status"] == "unknown"]
    report = {
        "format": "world-arena-review/1",
        "id": scene["id"],
        "case": scene["case"],
        "group": scene["group"],
        "sourceRevision": scene["sourceRevision"],
        "placementRevision": scene["revision"],
        "anchorRevision": scene["anchorRevision"],
        "scope": "plan",
        "status": "planned",
        "serverClipVerified": False,
        "tolerance": EPS,
        "predicted": predicted,
        "changesFromFlat": differences(reference, predicted),
        "anchorIssues": problems,
        "unresolved": unresolved,
    }
    if "cover" in scene:
        expected = scene["cover"]["expected"]
        hit = predicted["beam"]
        # A template's apron can be shorter than the arena. Compare beyond the player only
        # when both projections still have floor coverage there.
        err = math.dist(hit["end"], expected["endpoint"]) if "end" in hit else None
        before = hit.get("beforeAim")
        comparable = before or not expected["reaches_player_plane"] or bool(expected["first"])
        report["cover"] = {
            "base": scene["cover"]["base"],
            "revision": scene["cover"]["placedRevision"],
            "beforeAim": before,
            "endpointError": err if comparable else None,
            "agrees": before is not None
            and before != expected["reaches_player_plane"]
            and (not comparable or err <= EPS),
        }
        if not report["cover"]["agrees"]:
            problems.append({"id": "cover", "code": "cover_disagreement", "at": hit.get("at")})
    observed = None
    require(
        "baseline" not in files or "readback" in files, "/baseline", "also supply a variant readback", None
    )
    if "readback" in files:
        observed, missing, stamp, provenance = recorded(files["readback"], scene)
        actual = measure(scene, observed, missing)
        scope = stamp.get("scope", "snapshot")
        environment = [
            {"field": k, "expected": scene[k], "actual": stamp.get(k)}
            for k in ("weather", "dayTime")
            if stamp.get(k) != scene[k]
        ]
        clip_issues = compare_rays(predicted, stamp.get("rays", {}))
        report.update(
            scope=scope,
            readback=provenance,
            observed=stamp,
            missingChunks=missing,
            environmentIssues=environment,
            fromColumns=actual,
            clipIssues=clip_issues,
            differences=differences(predicted, actual),
            readbackAnchorIssues=check_anchors(scene, observed),
        )
        if "baseline" in files:
            control, lost, prior, meta = recorded(files["baseline"], flat)
            require(
                scope == prior.get("scope", "snapshot")
                and all(provenance[k] == meta[k] for k in ("mods", "dimension"))
                and all(prior.get(k) == stamp.get(k) for k in ("dayTime", "weather")),
                "/baseline",
                "same evidence scope, dimension, mods, time and weather as variant",
                meta,
            )
            baseline = measure(flat, control, lost)
            _, mismatches = columns(flat, blocks(flat), control)
            baseline_issues = compare_rays(reference, prior.get("rays", {}))
            report["baseline"] = {
                "readback": meta,
                "missingChunks": lost,
                "mismatches": len(mismatches),
                "clipIssues": baseline_issues,
                "placementRevision": flat["revision"],
            }
            if not (lost or mismatches or missing or baseline_issues):
                report["changesFromBaseline"] = differences(baseline, actual)
    table, wrong = columns(scene, design, observed)
    report["mismatchCount"] = len(wrong)
    report["examples"] = wrong[:16]
    baseline = report.get("baseline", {})
    clips = report.get("clipIssues", []) + baseline.get("clipIssues", [])
    bad_clip = next((c for c in clips if c["code"] == "endpoint"), None)
    wrong_env = next((v for v in report.get("environmentIssues", []) if v["actual"] is not None), None)
    failures = [*problems, *report.get("readbackAnchorIssues", [])]
    if wrong or failures or bad_clip or wrong_env or baseline.get("mismatches"):
        report["status"] = "failed"
        if wrong:
            report["firstFailure"] = {
                "code": "state_mismatch",
                **wrong[0],
                "hint": "核对布局修订、原点和方块状态。",
            }
        elif failures:
            report["firstFailure"] = failures[0]
        elif bad_clip:
            report["firstFailure"] = bad_clip
        elif wrong_env:
            report["firstFailure"] = {"code": "environment_mismatch", **wrong_env}
        else:
            report["firstFailure"] = {"code": "baseline_mismatch", "count": baseline["mismatches"]}
    elif (
        unresolved
        or clips
        or report.get("missingChunks")
        or baseline.get("missingChunks")
        or report.get("environmentIssues")
    ):
        report["status"] = "incomplete"
    elif observed is not None:
        report.update(status="pass", serverClipVerified=report["scope"] == "worldprobe")
    return report, table, wrong


def build(source, output, files, *, case="flat", layout=False):
    doc = read(source)
    cover = read(files["cover"]) if "cover" in files else None
    scene = compile_arena(doc, case, cover=cover)
    flat = compile_arena(doc, cover=cover) if case != "flat" else scene
    report, table, wrong = review(scene, flat, files)
    with staged_directory(output) as folder:
        if layout:
            require(
                not report["anchorIssues"] and not report["unresolved"],
                "/layout",
                "safe anchors and fully resolved rays",
                report["anchorIssues"] + report["unresolved"],
            )
            delta = [{"at": list(p), "after": state} for p, state in blocks(scene).items()]
            report["layout"] = make_layout(folder / "layout", delta)
        if "cover" in scene:
            save(folder / "cover.json", scene["cover"]["placedCase"])
        save(folder / "placement.json", scene)
        save(folder / "columns.json", {"columns": table, "mismatches": wrong})
        save(folder / "report.json", report)
    return {
        k: v for k, v in report.items() if k not in ("observed", "fromColumns", "readback", "baseline")
    } | {
        "directory": str(output),
        "chunks": len(scene["chunks"]),
        "columns": len(table),
        "files": ["placement.json", "columns.json", "report.json"]
        + (["layout/layout.json"] if layout else [])
        + (["cover.json"] if cover is not None else []),
    }
