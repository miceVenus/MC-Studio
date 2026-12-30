"""First-person QA in block units. Sample solid animated boxes, never the attack radius as a framing target."""

from __future__ import annotations

import csv
import json
from collections import Counter
from math import atan2, ceil, cos, hypot, radians, sin, tan
from pathlib import Path
from urllib.parse import urlencode

from .geometry import sample
from .motion_check import _cross, _dot, _obb
from .pose import matrices
from .schema import number, require
from .timeline import schedule

DIRECTIONS = {
    "front": (0, 1),
    "left": (-1, 0),
    "right": (1, 0),
    "back": (0, -1),
    "below": (0, 0),
}
EYES = {"standing": 1.62, "crouching": 1.27, "swimming": 0.4}
NEAR = 0.05


def subtract(p, q):
    return (p[0] - q[0], p[1] - q[1], p[2] - q[2])


def unit(v):
    n = hypot(*v)
    return tuple(x / n for x in v)


def camera(data, direction, distance, fov, eye, aim, edge=False):
    x, z = DIRECTIONS[direction]
    if edge and direction != "below":
        distance += data["body"]["width"] * 0.5
    origin = (
        distance * x,
        eye - distance if direction == "below" else eye,
        distance * z,
    )
    visual, basis = perspective(origin, aim, fov)
    return {
        "direction": direction,
        "distance": distance,
        "fov": fov,
        "eye": list(origin),
        "camera": visual,
    }, basis


def perspective(origin, aim, fov):
    """WebGL lens and matching CPU ray basis in the same local block coordinates."""
    offset = subtract(origin, aim)
    length = hypot(*offset)
    require(length > 1e-5, "Camera coincides with focus")
    yaw = atan2(offset[0], offset[2])
    pitch = atan2(offset[1], hypot(offset[0], offset[2]))
    v = tan(radians(fov) * 0.5)
    visual = {
        "yaw": yaw,
        "pitch": pitch,
        "focus": [k * 16 for k in aim],
        "zoom": 1 / (16 * length * v),
        "dist": 16 * length,
        "near": 16 * NEAR,
    }
    forward = unit(subtract(aim, origin))
    right = (cos(yaw), 0, -sin(yaw))
    up = _cross(right, forward)
    rays = [
        unit(
            tuple(forward[j] + v * (a * right[j] + b * up[j]) * 0.12 for j in range(3))
        )
        for a in range(-2, 3)
        for b in range(-2, 3)
    ]
    return visual, (origin, forward, right, up, v, rays)


def slab(pos, ray, lo, hi, end):
    tmin = 0.0
    for j in range(3):
        if abs(ray[j]) < 1e-10:
            if not lo[j] <= pos[j] <= hi[j]:
                return None
            continue
        a = (lo[j] - pos[j]) / ray[j]
        b = (hi[j] - pos[j]) / ray[j]
        if a > b:
            a, b = b, a
        tmin = max(tmin, a)
        end = min(end, b)
        if tmin > end:
            return None
    return tmin


def mesh(data, world):
    parts = []
    targets = {}
    for bone in data["bones"]:
        key = bone["name"]
        for index, box in enumerate(bone["boxes"]):
            ctr, edges = _obb(world[key], box)
            ctr = tuple(v / 16 for v in ctr)
            edges = [tuple(v / 16 for v in k) for k in edges]
            normal = [_cross(edges[a], edges[b]) for a, b in ((1, 2), (2, 0), (0, 1))]
            det = _dot(normal[0], edges[0])
            if abs(det) < 1e-14:
                continue
            inv = [tuple(v / det for v in n) for n in normal]
            span = [sum(abs(v) for v in col) for col in zip(*edges)]
            lo = subtract(ctr, span)
            hi = tuple(a + b for a, b in zip(ctr, span))
            parts.append((lo, hi, ctr, inv, key, index))
            targets.setdefault(key, []).append((abs(det), ctr))
    return tree(parts), {
        k: [v for _, v in sorted(values, reverse=True)[:5]]
        for k, values in targets.items()
    }


def tree(parts):
    if not parts:
        return None
    lo = tuple(min(x) for x in zip(*(p[0] for p in parts)))
    hi = tuple(max(x) for x in zip(*(p[1] for p in parts)))
    if len(parts) <= 3:
        return lo, hi, None, None, parts
    j = max(range(3), key=lambda i: hi[i] - lo[i])
    parts.sort(key=lambda x: x[2][j])
    mid = len(parts) // 2
    return lo, hi, tree(parts[:mid]), tree(parts[mid:]), None


def cast(node, p, ray, end):
    if not node or slab(p, ray, node[0], node[1], end) is None:
        return None
    if node[4] is None:
        a = cast(node[2], p, ray, end)
        b = cast(node[3], p, ray, a[0] if a else end)
        return b or a
    found = None
    for lo, hi, ctr, inv, name, index in node[4]:
        if slab(p, ray, lo, hi, end) is None:
            continue
        d = subtract(p, ctr)
        hit = slab(
            [_dot(n, d) for n in inv],
            [_dot(n, ray) for n in inv],
            (-1, -1, -1),
            (1, 1, 1),
            end,
        )
        if hit is not None:
            found = (hit, name, index)
            end = hit
    return found


def visibility(points, cam, tree):
    p, forward, right, up, v, _ = cam
    result = "outside"
    for point, bone in points:
        vec = subtract(point, p)
        depth = _dot(vec, forward)
        if (
            depth < NEAR
            or abs(_dot(vec, up)) > depth * v
            or abs(_dot(vec, right)) > depth * v * 16 / 9
        ):
            continue
        hit = cast(tree, p, unit(vec), hypot(*vec))
        if not hit or hit[1] == bone:
            return "visible"
        result = "occluded"
    return result if points else "unknown"


def reach(frame, body, cam, limit):
    p, ray = cam[:2]
    w = body["width"] * 0.5
    if slab(p, ray, (-w, 0, -w), (w, body["height"], w), limit) is not None:
        return True
    for shape in frame["volumes"].values():
        if shape["role"] not in ("weak", "hurt"):
            continue
        d = subtract(p, shape["pos"])
        if shape["kind"] == "sphere":
            k = min(limit, max(0, -_dot(d, ray)))
            if hypot(*(a + k * b for a, b in zip(d, ray))) <= shape["radius"]:
                return True
        if shape["kind"] == "box":
            axes = shape["axes"]
            size = tuple(x * 0.5 for x in shape["size"])
            if (
                slab(
                    [_dot(n, d) for n in axes],
                    [_dot(n, ray) for n in axes],
                    tuple(-x for x in size),
                    size,
                    limit,
                )
                is not None
            ):
                return True
    return False


def windows(rows, test, length):
    found = []
    start = None
    for i, row in enumerate(rows):
        if test(row):
            if start is None:
                start = row["tick"]
        elif start is not None:
            found.append([start, row["tick"]])
            start = None
    if start is not None:
        found.append([start, length])
    return found


def assess(view, clock, warning, cfg):
    rows = view["frames"]
    length = clock["length"]
    issues = []

    def flag(key, t, end):
        issues.append({"kind": key, "tick": t, "end": end})

    for label, test, minimum in (
        ("eye_inside", lambda r: r["inside"], 0),
        ("center_blocked", lambda r: r["nearCover"] >= cfg["cover"], cfg["sustain"]),
        ("weak_hidden", lambda r: r["weak"] == "occluded", cfg["sustain"]),
        ("weak_outside", lambda r: r["weak"] == "outside", cfg["sustain"]),
    ):
        for t, end in windows(rows, test, length):
            if end - t >= minimum:
                flag(label, t, end)
    hit = clock["hit"]
    if hit is not None:
        wind = [r for r in rows if warning <= r["tick"] < hit]
        if wind and all(r["cue"] not in ("visible", "unknown") for r in wind):
            flag("windup_hidden", warning, hit)
        view["windupSamples"] = dict(Counter(r["cue"] for r in wind))
    view["meleeWindows"] = windows(rows, lambda r: r["melee"], length)
    best = max((end - t for t, end in view["meleeWindows"]), default=0)
    if view["eligible"] and best < cfg["window"]:
        flag(
            "short_melee", next((r["tick"] for r in rows if not r["melee"]), 0), length
        )
    view["issues"] = issues
    view["peakCover"] = max(r["nearCover"] for r in rows)
    view["longestMelee"] = best


def inspect(data, clip, **options):
    cfg = {
        "distances": [2, 4, 6, 8, 12, 16],
        "directions": list(DIRECTIONS),
        "fovs": [70, 90, 110],
        "pose": "standing",
        "step": 1,
        "stage": 1,
        "reach": 3,
        "near": 1.25,
        "cover": 0.7,
        "sustain": 3,
        "window": 4,
        "edge": False,
        "aim": [0, data["body"]["height"] * 0.55, 0],
        "cue": None,
        "weak": None,
        "eye": None,
    }
    require(set(options) <= cfg.keys(), "Unknown combat view options")
    cfg.update(options)
    require(cfg["pose"] in EYES and type(cfg["edge"]) is bool, "Invalid pose or edge")
    for key, lo, hi in (
        ("step", 0.05, 10),
        ("near", 0.05, 16),
        ("reach", 0.1, 64),
        ("cover", 0.01, 1),
        ("sustain", 0, 1200),
        ("window", 0, 1200),
    ):
        number(cfg[key], lo, hi, key)
    for key, lo, hi in (("distances", 0.1, 256), ("fovs", 30, 130), ("aim", -256, 256)):
        require(isinstance(cfg[key], list) and cfg[key], "Expected nonempty " + key)
        for x in cfg[key]:
            number(x, lo, hi, key)
    require(
        len(cfg["aim"]) == 3
        and cfg["directions"]
        and all(k in DIRECTIONS for k in cfg["directions"]),
        "Invalid aim or direction",
    )
    eye = EYES[cfg["pose"]] if cfg["eye"] is None else cfg["eye"]
    number(eye, 0, 12, "eye")
    clock = schedule(data, clip, stage=cfg["stage"])
    warning = next(
        (
            e["tick"]
            for e in clock["events"]
            if e["track"] == "combat" and e["action"] == "warning"
        ),
        0,
    )
    length = clock["length"]
    times = sorted(
        {round(i * cfg["step"], 7) for i in range(ceil(length / cfg["step"]))}
        | {length, warning}
        | {e["tick"] for e in clock["events"]}
    )
    require(
        len(times) * len(cfg["distances"]) * len(cfg["directions"]) * len(cfg["fovs"])
        <= 200000,
        "Too many views. Narrow the sweep.",
    )
    bones = {b["name"] for b in data["bones"]}
    sockets = data.get("sockets", {})
    for field, roles in (("cue", ("attack", "guide")), ("weak", ("weak",))):
        if cfg[field] is None:
            cfg[field] = sorted(
                {
                    v["socket"]
                    for v in data.get("volumes", {}).values()
                    if v["role"] in roles
                    and v.get("clip", clip) == clip
                    and v["socket"] in sockets
                }
            )
        require(
            isinstance(cfg[field], list)
            and all(x in bones or x in sockets for x in cfg[field]),
            "Unknown bone or socket for " + field,
        )
    views = []
    for direction in cfg["directions"]:
        for d in cfg["distances"]:
            for fov in cfg["fovs"]:
                view, cam = camera(
                    data, direction, d, fov, eye, cfg["aim"], cfg["edge"]
                )
                view.update(
                    frames=[],
                    eligible=d
                    <= (
                        cfg["reach"]
                        + (
                            0
                            if cfg["edge"] or direction == "below"
                            else data["body"]["width"] * 0.5
                        )
                    ),
                )
                views.append((view, cam))
    for t in times:
        frame = sample(data, clip, t, stage=cfg["stage"], _clock=clock)
        scene, centers = mesh(data, matrices(data, clip, frame["poseTick"]))

        def points(names, frame=frame, centers=centers):
            result = []
            for key in names:
                if key in sockets:
                    result.append((frame["sockets"][key]["pos"], sockets[key]["bone"]))
                else:
                    result.extend((p, key) for p in centers.get(key, []))
            return result

        cues, weak = points(cfg["cue"]), points(cfg["weak"])
        for view, cam in views:
            hits = [
                h
                for ray in cam[-1]
                if (h := cast(scene, cam[0], ray, cfg["near"])) is not None
            ]
            blocker = Counter(h[1] for h in hits).most_common(1)
            inside = next((h for h in hits if h[0] == 0), None)
            view["frames"].append(
                {
                    "tick": t,
                    "poseTick": frame["poseTick"],
                    "nearCover": len(hits) / 25,
                    "blocker": blocker[0][0] if blocker else None,
                    "inside": inside is not None,
                    "insideBox": inside[1:] if inside else None,
                    "weak": visibility(weak, cam, scene),
                    "cue": visibility(cues, cam, scene),
                    "melee": reach(frame, data["body"], cam, cfg["reach"]),
                }
            )
    for view, _ in views:
        assess(view, clock, warning, cfg)
    return {
        "format": "entitystudio.combat-view/1",
        "entity": data["id"],
        "clip": clip,
        "config": cfg,
        "hit": clock["hit"],
        "warning": warning,
        "samples": len(times) * len(views),
        "views": [v for v, _ in views],
        "issues": sum(len(v["issues"]) for v, _ in views),
    }


def register(sub):
    p = sub.add_parser(
        "combat-view", help="First-person combat readability and reach checks"
    )
    source = p.add_mutually_exclusive_group(required=True)
    source.add_argument("id", nargs="?")
    source.add_argument("--source", type=Path)
    p.add_argument("--config", type=Path)
    p.add_argument("--clip")
    p.add_argument("--distances", type=float, nargs="+")
    p.add_argument("--fovs", type=float, nargs="+")
    p.add_argument("--directions", nargs="+", choices=DIRECTIONS)
    p.add_argument("--pose", choices=EYES)
    p.add_argument("--aim", type=float, nargs=3)
    p.add_argument("--step", type=float)
    p.add_argument("--stage", type=int)
    p.add_argument("--edge", action="store_true", default=None)
    for name in ("cue", "weak"):
        p.add_argument("--" + name, action="append")
    p.add_argument("--out", type=Path)
    p.add_argument(
        "--images",
        type=int,
        default=0,
        help="Save up to N first-person PNGs with local Chromium",
    )
    p.add_argument("--strict", action="store_true")


def link(r, v, tick):
    c = v["camera"]
    eye = [*c["focus"], c["yaw"], c["pitch"], c["zoom"], c["dist"]]
    return "preview/index.html#" + urlencode(
        {
            "clip": r["clip"],
            "tick": tick,
            "stage": r["config"]["stage"],
            "eye": ",".join(map(str, eye)),
        }
    )


def export(data, r, dest, images):
    from .preview import export as viewer
    from .schema import encode

    dest.mkdir(exist_ok=False, parents=True)
    viewer(data, dest / "preview")
    shots = {}
    for v in r["views"]:
        for item in v["issues"]:
            item["preview"] = link(r, v, item["tick"])
            shots.setdefault(item["preview"], (v, item["tick"]))
        v["preview"] = link(r, v, r["warning"])
    if images:
        from .feedback import _frame, revision, scenes

        if not shots:
            shots = {v["preview"]: (v, r["warning"]) for v in r["views"]}
        with scenes(data) as pages:
            for i, (url, (v, t)) in enumerate(list(shots.items())[:images]):
                opts = {
                    "clip": r["clip"],
                    "stage": r["config"]["stage"],
                    "tick": t,
                    "camera": v["camera"],
                    "width": 960,
                    "height": 540,
                }
                _, image, _, _ = _frame(pages[revision(data)], opts, ids=False)
                name = f"frame-{i + 1:03}.png"
                (dest / name).write_bytes(image)
                r.setdefault("images", {})[url] = name
    (dest / "results.json").write_bytes(encode(r))
    with (dest / "frames.csv").open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(
            ["direction", "distance", "fov", *r["views"][0]["frames"][0], "preview"]
        )
        for v in r["views"]:
            for row in v["frames"]:
                w.writerow(
                    [
                        v["direction"],
                        v["distance"],
                        v["fov"],
                        *row.values(),
                        link(r, v, row["tick"]),
                    ]
                )
    summary = {
        **r,
        "views": [
            {k: value for k, value in v.items() if k != "frames"} for v in r["views"]
        ],
    }
    html = Path(__file__).with_name("combat_view.html").read_text("utf8")
    (dest / "index.html").write_text(
        html.replace(
            "/*RESULT*/null",
            json.dumps(summary, ensure_ascii=False).replace("<", r"\u003c"),
        ),
        encoding="utf8",
    )


def execute(a):
    import uuid

    from . import workspace
    from .compiler import home
    from .schema import read, validate

    data = read(a.source) if a.source else workspace.source(a.id)
    validate(data)
    number(a.images, 0, 200, "images", integer=True)
    cfg = read(a.config) if a.config else {}
    for k in (
        "distances",
        "fovs",
        "directions",
        "aim",
        "cue",
        "weak",
        "step",
        "stage",
        "pose",
        "edge",
    ):
        if getattr(a, k) is not None:
            cfg[k] = getattr(a, k)
    r = inspect(data, a.clip or data["attack"]["clip"], **cfg)
    dest = (a.out or home() / "out" / ("combat-" + uuid.uuid4().hex[:10])).resolve()
    export(data, r, dest, a.images)
    counts = Counter(e["kind"] for v in r["views"] for e in v["issues"])
    return {
        "ok": not a.strict or not r["issues"],
        "samples": r["samples"],
        "views": len(r["views"]),
        "issues": r["issues"],
        "counts": dict(counts),
        "report": str(dest / "index.html"),
        "images": len(r.get("images", {})),
    }
