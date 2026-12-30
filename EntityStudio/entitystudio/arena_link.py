"""EntityStudio's read-only side of the WorldStudio placement and shared clock exchange."""

from __future__ import annotations

import math
from pathlib import Path

from . import distance_review, feedback
from ._shared import arena, combat_clock
from .geometry import sub
from .joint import SPACE, JointSampler, lens, project
from .pose import rotation, transform
from .schema import encode, number, read, require, revision
from .trace_tracks import fields, vector

FORMAT = "entitystudio.arena/1"
DISTANCES = distance_review.DISTANCES


digest = arena.digest


def _close(a, b, field, epsilon=1e-5):
    number(a, -60000000, 60000000, field)
    require(abs(a - b) <= epsilon, f"{field} mismatch: {a} vs {b}")


def _angle(a, b, field):
    number(a, -1e6, 1e6, field)
    _close((a - b + 180) % 360 - 180, 0, field, 2e-5)


def _point(a, b, field):
    require(math.dist(vector(a, field), vector(b, field)) <= 1e-5, field + " position mismatch")


def validate_pair(scene, review, *, material):
    require(
        scene.get("format") == "world-arena-placement/1" and review.get("format") == "world-arena-review/1",
        "Expected WorldStudio arena placement.json and report.json",
    )
    require(
        scene["revision"] == arena.placement_revision(scene),
        "Stale placement revision",
    )
    anchors, cams, rays = scene["anchors"], scene["cameras"], scene["rays"]
    require(scene["anchorRevision"] == arena.anchor_revision(scene), "Stale anchor revision")
    for key in ("id", "case", "group", "sourceRevision", "anchorRevision"):
        require(scene[key] == review[key], f"WorldStudio report {key} mismatch")
    require(review["placementRevision"] == scene["revision"], "Unpaired placement and report")
    require(review["status"] in ("pass", "planned"), "Failed or incomplete WorldStudio report")
    if material:
        require(
            scene["case"] == "flat" and scene["group"] == "control" and "cover" not in scene,
            "Material review requires the unmodified terrain/flat placement; use --poses-only for other cases",
        )
    require(
        scene["transform"]["space"] == "world" and scene["transform"]["units"] == "block",
        "Expected world blocks",
    )
    boss = vector(anchors["boss"], "boss")
    dx, _, dz = sub(vector(anchors["player"]), boss)
    length = math.hypot(dx, dz)
    require(length > 0, "Player and boss have the same horizontal origin")
    _angle(scene["bossYaw"], math.degrees(math.atan2(-dx, dz)), "bossYaw")
    require([c["distance"] for c in cams] == list(DISTANCES), "Expected cameras in order 5, 15, 30, 60")
    for c in cams:
        d = c["distance"]
        key = f"camera.{d}"
        view = c["camera"]
        require(
            c["id"] == key and view["mode"] == "free" and view["hud"] is False,
            key + " must be a clean free camera",
        )
        _point(c["eye"], view["worldPos"], key + ".worldPos")
        _point(c["eye"], rays[key]["start"], key + ".start")
        _point(c["target"], rays[key]["end"], key + ".end")
        _point(c["target"], anchors["focus"], key + ".focus")
        _point(
            c["eye"], [boss[0] + dx * d / length, cams[0]["eye"][1], boss[2] + dz * d / length], key + ".eye"
        )
        _point(c["observer"]["pos"], [c["eye"][0], boss[1], c["eye"][2]], key + ".observer")
        require(c["observer"]["anchor"] is False, key + " observer must not move the anchor")
        aim = arena.angles(c["eye"], c["target"], digits=None)
        _angle(view["yaw"], aim["yaw"], key + ".yaw")
        _close(view["pitch"], aim["pitch"], key + ".pitch")
        number(view["fov"], 1, 179, key + ".fov")
        require(view["fov"] == cams[0]["camera"]["fov"], "Camera FOV mismatch")
    _point(anchors["beamOrigin"], rays["beam"]["start"], "beamOrigin")
    return scene


def _bind(scene, clock, plan):
    fields(
        plan,
        "mouthSocket segments windows lockEvent stop shots neighbors size lod skin protect watch",
        "arena plan",
    )
    require(
        clock.get("format") == "mcstudio.schedule/1"
        and clock["unit"] == "tick"
        and clock["interval"] == "[start,end)",
        "Expected a resolved half-open MC Studio schedule",
    )
    combat_clock.validate_schedule(clock)
    ident = clock["instance"]
    require(
        ident["dimension"] == scene["dimension"] and str(clock["seed"]) == scene["seed"],
        "Schedule and arena require the same dimension and seed",
    )
    require(
        all(str(ident.get(k, "")) for k in ("actor", "cast", "startGameTime")) and clock["revision"],
        "Missing schedule instance or revision",
    )
    a = scene["anchors"]
    root = {"tick": 0, "position": a["boss"], "yaw": scene["bossYaw"], "aim": a["aim"]}
    offset = transform(rotation([0, scene["bossYaw"], 0]), sub(a["beamOrigin"], a["boss"]))
    ray = scene["rays"]["beam"]
    return {
        "segments": plan["segments"],
        "events": clock["events"],
        "clockRevision": clock["revision"],
        "identity": {**ident, "scene": scene["id"], "skill": clock["skill"]},
        "movement": [root],
        "windows": plan.get("windows", {}),
        "lock": {"event": plan["lockEvent"], "offset": offset, "range": math.dist(ray["start"], ray["end"])},
    }


def _sampler(data, arena, *, material):
    scene = validate_pair(arena["placement"], arena["review"], material=material)
    cfg = arena["bindings"]
    require(cfg["mouthSocket"] in data.get("sockets", {}), "Unknown mouthSocket; select a real source socket")
    sampler = JointSampler(data, _bind(scene, arena["schedule"], cfg))
    lock = sampler.lock
    _point(lock["origin"], scene["anchors"]["beamOrigin"], "lock")
    _point(
        [a + lock["range"] * b for a, b in zip(lock["origin"], lock["direction"])],
        scene["rays"]["beam"]["end"],
        "locked beam end",
    )
    return sampler


def material_sampler(data, cfg):
    """Also called when replaying the saved plan with distance-review --baseline."""
    arena = cfg["arena"]
    scene = arena["placement"]
    sampler = _sampler(data, arena, material=True)
    require(not cfg["movement"] and "identity" not in cfg, "Arena controls the actor and movement")
    require(
        cfg["fov"] == scene["cameras"][0]["camera"]["fov"] and cfg["seed"] == int(scene["seed"]),
        "Camera or seed drift",
    )
    return sampler


def _timeline(sampler, arena):
    cfg = arena["bindings"]
    scene = arena["placement"]
    mouth = cfg["mouthSocket"]
    size = feedback.parse_size(cfg.get("size", "960x540"))
    stop = sampler.resolve(cfg["stop"]) if "stop" in cfg else sampler.length
    require(0 < stop <= sampler.length, "Bad exclusive stop")
    shots = cfg.get("shots", "all")
    if shots == "all":
        chosen = set(range(stop))
    else:
        require(isinstance(shots, list) and shots, "Supply a list of shot ticks or event names")
        radius = cfg.get("neighbors", 0)
        number(radius, 0, 20, "neighbors", integer=True)
        chosen = set()
        for x in shots:
            t = sampler.resolve(x) if isinstance(x, str) else x
            number(t, 0, stop, "shot")
            require(t < stop, "Shot outside half-open track")
            chosen.update(t + i for i in range(-radius, radius + 1) if 0 <= t + i < stop)
    views = {}
    for c in scene["cameras"]:
        camera = {"eye": c["eye"], "target": c["target"], "fov": c["camera"]["fov"]}
        views[c["id"]] = lens(camera, scene["anchors"]["boss"], scene["bossYaw"], size)
    rows = []
    clips = {}
    for t in sorted(set(range(stop)) | chosen):
        s = sampler.sample(t)
        socket = s["sockets"][mouth]
        row = {
            k: s[k]
            for k in (
                "skillTick",
                "sceneTick",
                "gameTime",
                "partial",
                "clip",
                "clipTick",
                "poseTick",
                "active",
                "events",
            )
        }
        row["mouth"] = {
            "socket": mouth,
            "bone": sampler.data["sockets"][mouth]["bone"],
            "modelPx": socket["modelPx"],
            "world": socket["pos"],
            "forward": socket["forward"],
            "deltaToBeamOrigin": sub(socket["pos"], scene["anchors"]["beamOrigin"]),
            "screen": {k: project(v, socket["pos"]) for k, v in views.items()},
        }
        if t in chosen:
            clips.setdefault(s["clip"], []).append(s["clipTick"])
        rows.append(row)
    return rows, views, clips


def prepare(data, scene, review, clock, bindings, *, poses_only=False):
    arena = {"placement": scene, "review": review, "schedule": clock, "bindings": bindings}
    sampler = _sampler(data, arena, material=not poses_only)
    rows, views, clips = _timeline(sampler, arena)
    first = scene["cameras"][0]
    root = scene["anchors"]["boss"]
    params = {
        "arena": arena,
        "clips": clips,
        "fov": first["camera"]["fov"],
        "eyeHeight": first["eye"][1] - root[1],
        "targetHeight": first["target"][1] - root[1],
        "seed": int(scene["seed"]),
        "lod": bindings.get("lod", "auto"),
        **{k: bindings[k] for k in ("skin", "size", "protect", "watch") if k in bindings},
    }
    report = {
        "format": FORMAT,
        "entity": data["id"],
        "sourceRevision": revision(data),
        "placementRevision": scene["revision"],
        "arenaSourceRevision": scene["sourceRevision"],
        "anchorRevision": scene["anchorRevision"],
        "clockRevision": sampler.clock,
        "scheduleHash": digest(clock),
        "space": SPACE,
        "identity": sampler.identity,
        "scope": "offline",
        "case": scene["case"],
        "scene": {
            "seed": scene["seed"],
            "dayTime": scene["dayTime"],
            "weather": scene["weather"],
            "bossYaw": scene["bossYaw"],
            "anchors": scene["anchors"],
            "cameras": scene["cameras"],
        },
        "worldReport": {"status": review["status"], "scope": review["scope"]},
        "views": views,
        "lock": sampler.lock,
        "windows": sampler.windows,
        "events": sampler.timeline,
        "mouthSocket": bindings["mouthSocket"],
        "frames": rows,
        "materialReview": None,
        "clientDraws": [],
    }
    return report, params, sampler.plan


def _attach(report, result):
    by_tick = {f["skillTick"]: f for f in report["frames"]}
    for row in result["frames"]:
        frame = by_tick[row["skillTick"]]
        require(
            (row["clip"], row["tick"], row["poseTick"])
            == (frame["clip"], frame["clipTick"], frame["poseTick"]),
            "Rendered pose drift",
        )
        key = f"camera.{row['distance']}"
        require(row["view"] == report["views"][key], key + " changed during review")
        out = frame.setdefault("draws", {}).setdefault(key, {})
        for v, entry in row["versions"].items():
            out[v] = {
                "level": entry["lod"]["level"],
                "submitted": entry["lod"]["submitted"],
                "visiblePixels": entry["coverage"]["pixels"],
                "image": "material/" + entry["image"],
                "metadata": "material/" + entry["metadata"],
            }
    report["materialReview"] = {
        "index": "material/index.json",
        "viewer": "material/index.html",
        "sources": result["sources"],
        "aaMaxChannel": result["summary"]["aaMaxChannel"],
        "drawScope": "offline WebGL 2, model only",
    }


def handoff(data, args, command):
    scene = read(args.arena / "placement.json")
    review = read(args.arena / "report.json")
    report, plan, track = prepare(
        data, scene, review, read(args.schedule), read(args.plan), poses_only=args.poses_only
    )
    require(
        not args.poses_only or not (args.variant or args.recipes), "Terrain/pose exports do not accept A/B"
    )
    report.update(command=command, environment=distance_review.environment())
    with distance_review.staging(args.out) as work:
        if not args.poses_only:
            b = args.variant
            if b and b.suffix.lower() != ".png":
                b = read(b)
            result = distance_review.run(
                data,
                work / "material",
                plan=plan,
                variant=b,
                recipes=read(args.recipes) if args.recipes else None,
                command=command,
            )
            _attach(report, result)
        if args.readback:
            from .arena_readback import observations

            report["clientDraws"] = observations(report, read(args.readback))
        far = [
            {
                **{k: f[k] for k in ("skillTick", "clip", "clipTick", "poseTick")},
                "versions": f["draws"]["camera.60"],
            }
            for f in report["frames"]
            if "draws" in f
        ]
        actual = [x for x in report["clientDraws"] if x["distance"] == 60]
        lod = {
            "placementRevision": scene["revision"],
            "sourceRevision": report["sourceRevision"],
            "clockRevision": report["clockRevision"],
            "camera": report["views"]["camera.60"],
            "offlineDraws": far,
            "gameDraws": actual,
            "gameStatus": "observed" if actual else "unverified",
        }
        report["lod60"] = "lod60.json"
        for key, obj in (
            ("index", report),
            ("lod60", lod),
            ("joint", track),
            ("placement", scene),
            ("report", review),
            ("schedule", plan["arena"]["schedule"]),
            ("bindings", plan["arena"]["bindings"]),
        ):
            (work / (key + ".json")).write_bytes(encode(obj))
    return {
        "index": str(Path(args.out).resolve() / "index.json"),
        "frames": len(report["frames"]),
        "offline60Frames": len(far),
        "game60Frames": len(actual),
        "placementRevision": scene["revision"],
        "clockRevision": report["clockRevision"],
    }
