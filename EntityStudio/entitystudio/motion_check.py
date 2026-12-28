"""Read-only sub-tick QA on baked local curves. All coordinates and thresholds use model pixels."""

from __future__ import annotations

import math
from bisect import bisect_right
from collections import defaultdict
from itertools import product

from .pose import add, matrices, transform
from .schema import number, require

FACES = ((1, 2), (2, 0), (0, 1))


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a, b):
    return [a[i] * b[j] - a[j] * b[i] for i, j in FACES]


def _obb(world, box):
    p, axes = world
    return (
        add(p, transform(axes, box["center"])),
        [[v * d * 0.5 for v in a] for a, d in zip(axes, box["size"])],
    )


def _overlap(a, b, margin, *, separated=0):
    """Separating axes for oriented or sheared boxes. Ignore coplanar and zero-volume contacts."""
    x, u = a
    y, v = b
    delta = [i - j for i, j in zip(x, y)]
    if any(math.hypot(*axis) < 1e-8 for axis in u + v):
        return separated
    axes = [_cross(m[i], m[j]) for i, j in FACES for m in (u, v)]
    axes.extend(_cross(i, j) for i in u for j in v)
    depth = math.inf
    for axis in axes:
        norm = math.hypot(*axis)
        if norm < 1e-10:
            continue
        d = (sum(abs(_dot(e, axis)) for e in u + v) - abs(_dot(delta, axis))) / norm
        if d <= margin:
            return separated
        depth = min(depth, d)
    return depth


def _points(pose, boxes):
    if not boxes:
        yield pose[0]
    for box in boxes:
        ctr, edges = _obb(pose, box)
        for signs in product((-1, 1), repeat=3):
            yield add(ctr, transform(edges, signs))


def _jump(a, b, bone):
    return max(
        math.dist(x, y)
        for x, y in zip(_points(a, bone["boxes"]), _points(b, bone["boxes"]))
    )


def _keys(clip, parents, name, tick):
    result = {}
    while name:
        frames = clip["tracks"].get(name)
        if frames:
            i = bisect_right(frames, tick, key=lambda x: x[0])
            result[name] = [
                frames[max(0, i - 1)][0],
                frames[min(i, len(frames) - 1)][0],
            ]
        name = parents[name]
    return result


def _window(item, clips):
    key = item["clip"]
    require(key in clips, "Unknown time window clip " + key)
    number(item["start"], 0, clips[key]["length"], "start")
    number(item["end"], item["start"], clips[key]["length"], "end")


def _times(length, step, extra):
    return sorted(
        {
            round(i * step, 10)
            for i in range(math.ceil(length / step))
            if i * step < length
        }
        | {length}
        | extra
    )


def check_motion(data, config=None, *, motion=None):
    """Return peak measured errors. Does not modify the input. Direct SDK calls allow small test rigs."""
    cfg = {} if config is None else config
    require(
        isinstance(cfg, dict)
        and not set(cfg)
        - {
            "clips",
            "step",
            "floor",
            "tolerance",
            "subtrees",
            "exclude",
            "intersections",
            "plants",
            "joins",
            "maxSpeed",
            "includeMotion",
        },
        "Unknown motion-check option",
    )
    step = cfg.get("step", 0.25)
    floor = cfg.get("floor", 0)
    tol = cfg.get("tolerance", 0.03)
    number(step, 1 / 64, 1, "step")
    number(floor, -1e5, 1e5, "floor")
    number(tol, 0, 1e5, "tolerance")
    if cfg.get("includeMotion"):
        from .motion import BLEND, bake

        require(motion is not None, "includeMotion requires a motion graph")
        data = {**data, "clips": {**data["clips"], BLEND: bake(data, motion)[0]}}
    clips = data["clips"]
    chosen = cfg.get("clips", list(clips))
    require(
        isinstance(chosen, list) and chosen and set(chosen) <= clips.keys(),
        "Invalid clip selection",
    )
    bones = {b["name"]: b for b in data["bones"]}
    parents = {n: b["parent"] for n, b in bones.items()}
    roots = cfg.get("subtrees", list(bones))
    require(
        isinstance(roots, list) and roots and set(roots) <= bones.keys(),
        "Invalid subtree",
    )
    selected = set(roots)
    for name in bones:
        if parents[name] in selected:
            selected.add(name)
    selected = [n for n in bones if n in selected]
    exceptions = defaultdict(list)
    extra = defaultdict(set)
    for v in cfg.get("exclude", []):
        _window(v, clips)
        require(set(v) <= {"clip", "start", "end", "bone"}, "Invalid floor exclusion")
        names = set(selected)
        if "bone" in v:
            require(v["bone"] in bones, "Unknown exclusion bone")
            names = {v["bone"]}
            for n, p in parents.items():
                if p in names:
                    names.add(n)
        exceptions[v["clip"]].append((v["start"], v["end"], names))
    plants = defaultdict(list)
    for idx, v in enumerate(cfg.get("plants", [])):
        _window(v, clips)
        require(
            v["bone"] in bones
            and set(v)
            <= {"clip", "start", "end", "bone", "point", "velocity", "tolerance"},
            "Invalid planted foot",
        )
        for k, d in (("point", 3), ("velocity", 2)):
            require(len(v.get(k, [0] * d)) == d, "Invalid " + k)
            for x in v.get(k, []):
                number(x, -1e5, 1e5, k)
        number(v.get("tolerance", 0.25), 0, 1e5, "slide tolerance")
        extra[v["clip"]].update((v["start"], v["end"]))
        plants[v["clip"]].append((idx, v))
    pairs = cfg.get("intersections", [])
    for a, b in pairs:
        require(a in bones and b in bones and a != b, "Invalid intersection pair")
    speed = cfg.get("maxSpeed")
    if speed is not None:
        number(speed, 0, 1e7, "maxSpeed")
    measured = (
        set(selected)
        | {n for pair in pairs for n in pair}
        | {v["bone"] for v in cfg.get("plants", [])}
    )
    for n in reversed(bones):
        if n in measured and parents[n]:
            measured.add(parents[n])
    portion = {**data, "bones": [b for n, b in bones.items() if n in measured]}
    peaks = {}
    report = {}
    total = 0

    def peak(kind, clip, t, n, value, *, box=None, group=None, **details):
        k = kind, clip, n, box, group
        if k in peaks and peaks[k]["amount"] >= value:
            return
        peaks[k] = {
            "kind": kind,
            "clip": clip,
            "tick": t,
            "bone": n,
            "box": box,
            "amount": value,
            **details,
        }

    for key in dict.fromkeys(chosen):
        clip = clips[key]
        times = _times(clip["length"], step, extra[key])
        total += len(times)
        low = None
        anchors = {}
        last = None
        before = 0
        for t in times:
            world = matrices(portion, key, t)
            ignored = set()
            for start, end, names in exceptions[key]:
                if start <= t <= end:
                    ignored.update(names)
            for n in selected:
                p, axes = world[n]
                if speed is not None and last is not None:
                    v = _jump(last[n], world[n], bones[n]) / (t - before)
                    if v > speed:
                        peak("speed", key, t, n, v, previousTick=before)
                if n in ignored:
                    continue
                up = [axis[1] for axis in axes]
                for i, box in enumerate(bones[n]["boxes"]):
                    y = (
                        p[1]
                        + _dot(up, box["center"])
                        - sum(abs(u) * s * 0.5 for u, s in zip(up, box["size"]))
                    )
                    if low is None or y < low["y"]:
                        low = {"y": y, "bone": n, "box": i, "tick": t}
                    if floor - y > tol + 1e-10:
                        peak("floor", key, t, n, floor - y, box=i, y=y)
            for idx, v in plants[key]:
                if not v["start"] <= t <= v["end"]:
                    continue
                n = v["bone"]
                p, axes = world[n]
                point = add(p, transform(axes, v.get("point", [0, 0, 0])))
                velocity = v.get("velocity", [0, 0])
                xz = [
                    point[k] + (t - v["start"]) * vel
                    for k, vel in zip((0, 2), velocity)
                ]
                drift = math.dist(anchors.setdefault(idx, xz), xz)
                if drift > v.get("tolerance", 0.25):
                    peak("slide", key, t, n, drift, group=idx, start=v["start"])
            for a, b in pairs:
                for i, left in enumerate(bones[a]["boxes"]):
                    u = _obb(world[a], left)
                    for j, right in enumerate(bones[b]["boxes"]):
                        depth = _overlap(u, _obb(world[b], right), tol)
                        if depth:
                            peak(
                                "intersection",
                                key,
                                t,
                                a,
                                depth,
                                box=i,
                                group=(b, j),
                                otherBone=b,
                                otherBox=j,
                            )
            last = world
            before = t
        if low:
            low["y"] = round(low["y"], 8)
        report[key] = {"samples": len(times), "minimum": low}
    for link in cfg.get("joins", []):
        start, end = link["from"], link["to"]
        require(
            start in clips
            and end in clips
            and set(link) <= {"from", "to", "tolerance"},
            "Invalid transition",
        )
        limit = link.get("tolerance", 0.25)
        number(limit, 0, 1e6, "transition tolerance")
        tick = clips[start]["length"]
        a, b = matrices(portion, start, tick), matrices(portion, end, 0)
        for n in selected:
            delta = _jump(a[n], b[n], bones[n])
            if delta > limit:
                peak("join", start, tick, n, delta, group=end, to=end)
    findings = sorted(peaks.values(), key=lambda r: (r["kind"], -r["amount"]))
    for row in findings:
        row["amount"] = round(row["amount"], 8)
        if "y" in row:
            row["y"] = round(row["y"], 8)
        row["keyframes"] = _keys(clips[row["clip"]], parents, row["bone"], row["tick"])
    return {
        "entity": data.get("id"),
        "samples": total,
        "step": step,
        "floor": floor,
        "tolerance": tol,
        "clips": report,
        "findings": findings,
    }


def register(sub):
    from pathlib import Path

    p = sub.add_parser(
        "motion-check", help="Check interpolated poses without changing the model"
    )
    group = p.add_mutually_exclusive_group(required=True)
    group.add_argument("id", nargs="?")
    group.add_argument("--bundle", type=Path)
    group.add_argument("--source", type=Path)
    p.add_argument("--config", type=Path)
    p.add_argument("--motion", type=Path)
    clips = p.add_mutually_exclusive_group()
    clips.add_argument("--clip", action="append")
    clips.add_argument("--all-clips", action="store_true")
    p.add_argument("--subtree", action="append")
    for k in ("step", "floor", "tolerance"):
        p.add_argument("--" + k, type=float)
    p.add_argument("--out", type=Path)
    p.add_argument("--preview-dir", type=Path)
    p.add_argument("--strict", action="store_true")


def review_page(results, directory):
    from html import escape

    from .compiler import save_atomic

    labels = {
        "floor": "穿地",
        "slide": "滑步",
        "intersection": "相交",
        "join": "衔接跳变",
        "speed": "速度超限",
    }
    body = []
    for item in results:
        key = item["entity"].split(":")[-1]
        rows = []
        for issue in item["findings"]:
            fragment = escape(issue["preview"].split("#", 1)[1])
            box = issue["box"]
            target = issue["bone"] + (f" · #{box}" if box is not None else "")
            if "otherBone" in issue:
                target += " × " + issue["otherBone"]
            label = issue["clip"] + (" → " + issue["to"] if "to" in issue else "")
            rows.append(
                f"<tr><td>{labels[issue['kind']]}</td><td>{escape(label)}</td>"
                f"<td>{issue['tick']:g}</td><td>{escape(target)}</td>"
                f'<td>{issue["amount"]:.4f}</td><td><a href="{key}/index.html#{fragment}">定位姿态 ↗</a></td></tr>'
            )
        body.append(
            f'<section><h2><a href="{key}/index.html">{escape(item["entity"])}</a></h2>'
            f"<p>{item['samples']} 个姿态 · 间隔 {item['step']:g} 刻 · 支撑面 Y = {item['floor']:g} · 容差 {item['tolerance']:g} px</p>"
        )
        if rows:
            body.append(
                "<table><thead><tr><th>问题</th><th>动作</th><th>刻</th><th>骨骼 / 盒子</th><th>峰值</th><th>预览</th></tr></thead><tbody>"
                + "".join(rows)
                + "</tbody></table>"
            )
        else:
            body.append("<p>所选采样点未发现超限。</p>")
        body.append("</section>")
    page = """<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>EntityStudio 动作检查</title><style>
body{max-width:1024px;margin:5vw auto;background:#0b1921;color:#ecf6f9;font:16px/1.6 system-ui;padding:0 22px}
header,a{color:#89efd8}header{letter-spacing:.14em}a{text-underline-offset:4px}p,th{color:#acbdc8}
section{border-top:1px solid #374856;overflow:auto;margin:32px 0}table{width:100%;border-collapse:collapse;white-space:nowrap}
th,td{text-align:left;padding:11px 16px 11px 0;border-bottom:1px solid #213340;font-variant-numeric:tabular-nums}
td:first-child{color:#ffba7e}tbody tr:hover{background:#152c39}</style>
<header>ENTITYSTUDIO / MOTION QA</header><h1>动作接触检查</h1>
<p>每行显示该问题在所选采样点中的峰值。长度单位为模型像素，速度单位为像素每刻。点击定位可检查对应姿态。</p>"""
    path = directory / "index.html"
    save_atomic(path, (page + "".join(body) + "</html>").encode("utf8"))
    return str(path.resolve())


def execute(a):
    from . import workspace
    from .bundle import resolve_entries
    from .schema import encode, read, validate

    if a.bundle:
        require(not a.motion, "Set motion on the corresponding bundle entry")
        entries, _ = resolve_entries(a.bundle)
    else:
        src = read(a.source) if a.source else workspace.source(a.id)
        entries = {
            src["id"].split(":")[-1]: {
                "source": src,
                "motion": read(a.motion) if a.motion else None,
            }
        }
    results = []
    config = read(a.config) if a.config else {}
    for key, r in entries.items():
        data = r["source"]
        validate(data)
        cfg = {**r.get("qa", {}), **config}
        for k, v in {
            "step": a.step,
            "floor": a.floor,
            "tolerance": a.tolerance,
            "subtrees": a.subtree,
            "clips": a.clip,
        }.items():
            if v is not None:
                cfg[k] = v
        if a.all_clips:
            cfg.pop("clips", None)
        item = check_motion(data, cfg, motion=r.get("motion"))
        if a.preview_dir:
            from pathlib import Path

            from .preview import export

            graph = r.get("motion") if cfg.get("includeMotion") else None
            url = Path(
                export(data, a.preview_dir / key, motion=graph)["preview"]
            ).as_uri()
            for issue in item["findings"]:
                issue["preview"] = url + "#clip={clip}&tick={tick}&bone={bone}".format(
                    **issue
                )
                if issue["box"] is not None:
                    issue["preview"] += "&box=" + str(issue["box"])
        results.append(item)
    count = sum(len(r["findings"]) for r in results)
    report = {
        "format": "entitystudio.motion-check/1",
        "models": results,
        "samples": sum(r["samples"] for r in results),
        "issues": count,
    }
    if a.preview_dir:
        report["review"] = review_page(results, a.preview_dir)
    if a.out:
        a.out.parent.mkdir(parents=True, exist_ok=True)
        with a.out.open("xb") as f:
            f.write(encode(report))
    return {"ok": not (a.strict and count), **report}
