"""Review landmarks from the approach direction, using world-space rays and bounded first-person renders."""

from __future__ import annotations

import math
from html import escape
from pathlib import Path

from .common import integer, items, keys, load, mapping, number, require, save
from .compiler import Compiled, name
from .markers import digest
from .navigation import anchor
from .physics import Physics
from .render import render
from .state import add

FORMAT = "blockstudio.guidance/1"


def _sub(a, b):
    return tuple(x - y for x, y in zip(a, b))


def _unit(v):
    length = math.hypot(*v)
    return tuple(i / length for i in v) if length else (0, 0, 0)


def _dot(a, b):
    return sum(i * j for i, j in zip(a, b))


def _camera(nodes, i):
    n = nodes[i]
    flipped = n["kind"] == "inverted"
    x, y, z = n["world"]
    eye = (x + 0.5, y + (-1 if flipped else 1) * n["eye_height"], z + 0.5)

    def facing(a, b):
        dx, dy, dz = _sub(b["world"], a["world"])
        if b["kind"] in ("walk", "boat", "rail", "inverted") and (dx or dz):
            dy = 0
        return _unit((dx, dy, dz))

    incoming = facing(nodes[i - 1], n) if i else (0, 0, 0)
    outgoing = facing(n, nodes[i + 1]) if i + 1 < len(nodes) else (0, 0, 0)
    look = incoming if any(incoming) else outgoing if any(outgoing) else (0, 0, -1)
    turn = bool(any(incoming) and any(outgoing) and _dot(incoming, outgoing) < 0.86)
    change = i > 0 and nodes[i - 1]["mode"] != n["mode"]
    return {
        "index": i,
        "mode": n["mode"],
        "world": n["world"],
        "eye": list(eye),
        "forward": list(look),
        "inverted": flipped,
        "turn": turn,
        "transfer": change,
    }


def _landmarks(scene, raw, world, count):
    markers = {}
    for obj in items(raw):
        keys(obj, "id at points start end role size required group", "id")
        key = name(obj["id"])
        require(key not in markers, "Duplicate landmark", "duplicate_id", landmark=key)
        require(("at" in obj) != ("points" in obj), "Supply at or points", "landmark", landmark=key)
        points = items(obj.get("points", [obj.get("at")]))
        require(1 <= len(points) <= 64, "Expected 1–64 sample blocks per landmark", "limit")
        samples = []
        for ref in points:
            p = anchor(scene, ref, world)[0]
            samples.append(add(p, (0.5, 0.5, 0.5)))
        start = integer(obj.get("start", 0), 0, count - 1)
        end = integer(obj.get("end", count - 1), start, count - 1)
        size = number(obj.get("size", 1))
        role = obj.get("role", "guide")
        require(
            0 < size <= 256 and role in ("guide", "competitor"), "Invalid landmark size or role", "landmark"
        )
        required = obj.get("required", False)
        require(type(required) is bool, "Use true or false for required")
        require(
            isinstance(obj.get("group", ""), str), "Use a component path for group", "landmark", landmark=key
        )
        markers[key] = {
            "points": samples,
            "start": start,
            "end": end,
            "role": role,
            "size": size,
            "required": required,
            "group": obj.get("group"),
        }
    return markers


def _visible(physics, frame, marker, hf, vf, maximum):
    scene = physics.scene
    origin = scene.local(frame["eye"])
    f = frame["forward"]
    right = _unit((-f[2], 0, f[0])) if f[0] or f[2] else (1, 0, 0)
    up = (
        right[1] * f[2] - right[2] * f[1],
        right[2] * f[0] - right[0] * f[2],
        right[0] * f[1] - right[1] * f[0],
    )
    visible = clear = in_frame = 0
    nearest = math.inf
    turn = 180
    blocker = None
    score = 0
    for target in marker["points"]:
        delta = _sub(target, origin)
        length = math.hypot(*delta)
        nearest = min(nearest, length)
        dot = _dot(f, delta)
        angle = math.degrees(math.acos(max(-1, min(1, dot / length)))) if length else 0
        turn = min(angle, turn)
        inside = dot > 0 and abs(_dot(right, delta)) <= dot * hf and abs(_dot(up, delta)) <= dot * vf
        in_frame += int(inside)
        if length > maximum:
            continue
        hit = physics.ray(origin, target, glass=True)
        if (
            hit
            and marker["group"]
            and (hit["group"] == marker["group"] or (hit["group"] or "").startswith(marker["group"] + "/"))
        ):
            hit = None
        if hit:
            if not blocker or blocker["distance"] > hit["distance"]:
                p = hit["at"]
                cell = scene.grid.get(p)
                blocker = {**hit, "world": list(scene.world(p)), "node": cell.node}
            continue
        clear += 1
        if inside:
            visible += 1
            score = max(score, marker["size"] / max(1, length) * max(0, math.cos(math.radians(angle))))
    n = len(marker["points"])
    reason = (
        "visible"
        if visible
        else "range"
        if nearest > maximum
        else "offscreen"
        if not in_frame
        else "occluded"
    )
    return {
        "visible": bool(visible),
        "reason": reason,
        "visible_samples": visible,
        "samples": n,
        "unobstructed": clear,
        "fraction": round(visible / n, 4),
        "angle": round(turn, 2),
        "distance": round(nearest, 2),
        "prominence": round(score * visible / n, 5),
        "blocker": blocker,
    }


def _viewport(scene, lo, hi):
    """Local camera volume with provenance. Preserve the original world origin for pixel picking."""
    size = tuple(b - a + 1 for a, b in zip(lo, hi))
    source = {
        "id": scene.id,
        "size": size,
        "origin": list(scene.world(lo)),
        "title": scene.title,
        "appearance": getattr(scene, "appearance", scene.source.get("appearance", {})),
        "cameras": {},
    }
    result = Compiled(source, size, scene.catalog)
    result.dependencies["map"] = scene.project_revision
    for z in range(lo[2], hi[2] + 1):
        for x in range(lo[0], hi[0] + 1):
            for y in range(lo[1], hi[1] + 1):
                p = x, y, z
                c = scene.grid.get(p)
                if not c or c.state.air:
                    continue
                result.grid[_sub(p, lo)] = c
                if c.group and c.group not in result.groups:
                    result.groups[c.group] = getattr(scene, "groups", {}).get(
                        c.group, {"uid": c.group, "source": "map"}
                    )
                for node in (c.node, c.generated):
                    if node and node not in result.operations:
                        result.operations[node] = getattr(scene, "operations", {}).get(
                            node, {"uid": node, "op": "map", "group": c.group, "source": "map"}
                        )
    return result


def _frames(scene, frames, output, assets, radius, width, height, fov):
    # Share a browser across nearby views. A route can cross a very large packed volume.
    batches = []
    for frame in frames:
        q = tuple(math.floor(x) for x in scene.local(frame["eye"]))
        a = tuple(max(0, x - radius) for x in q)
        b = tuple(min(s - 1, x + radius) for x, s in zip(q, scene.size))
        if batches:
            lo, hi, group = batches[-1]
            left = tuple(map(min, lo, a))
            right = tuple(map(max, hi, b))
            if math.prod(y - x + 1 for x, y in zip(left, right)) <= 300000 and len(group) < 12:
                batches[-1] = (left, right, group + [frame])
                continue
        batches.append((a, b, [frame]))
    if not batches:
        return {}
    examples = set()
    partial = 0
    for lo, hi, group in batches:
        crop = _viewport(scene, lo, hi)
        cameras = crop.source["cameras"]
        for frame in group:
            stem = "step_" + str(frame["index"]).zfill(5)
            eye = crop.local(frame["eye"])
            cameras[stem] = {
                "eye": list(eye),
                "target": list(add(eye, frame["forward"])),
                "fov": fov,
                "inverted": frame["inverted"],
            }
            frame["image"] = stem + ".png"
            frame["crop"] = [*scene.world(lo), *scene.world(hi)]
        result = render(crop, output, assets=assets, width=width, height=height, views=list(cameras))
        examples.update(result.get("fallback_examples", []))
        partial += result["approximate_states"] > 0
    # Overlapping crops can contain the same states. Count crops instead of duplicating states.
    summary = {key: result[key] for key in ("texture_mode", "texture_hint")}
    if len(batches) > 1 and result["texture_mode"] == "bake":
        summary["texture_hint"] = f"沿途烘焙了 {len(batches)} 个渲染选区，{partial} 个含有色块。"
    if examples:
        summary["fallback_examples"] = sorted(examples)[:3]
    return summary


def _sample_ids(nodes, markers, every):
    indices = set(range(0, len(nodes), every)) | {len(nodes) - 1}
    priority = {0, len(nodes) - 1}
    for marker in markers.values():
        priority.update((marker["start"], marker["end"]))
    for i in range(1, len(nodes)):
        f = _camera(nodes, i)
        if f["transfer"] or f["turn"]:
            indices.update((i, min(len(nodes) - 1, i + 1)))
            if f["transfer"]:
                priority.add(i)
    return sorted(indices | priority), priority


def _even(indices, limit):
    if len(indices) <= limit:
        return indices
    if limit == 1:
        return indices[:1]
    return [indices[round(i * (len(indices) - 1) / (limit - 1))] for i in range(limit)] if limit else []


def audit_guidance(scene, journey, spec, *, assets=(), output=None):
    """Check the approach FOV along a route. A visible sample is a geometric cue, not proof of attention."""
    from .journey_bridge import bridge_plan

    journey = load(journey) if isinstance(journey, (str, Path)) else mapping(journey)
    bridge_plan(journey)
    require(
        journey["source"]["revision"] == scene.project_revision,
        "Journey belongs to a different map",
        "revision",
    )
    keys(spec, "format space landmarks every max_blind max_range water_range shots radius width height fov")
    require(spec.get("format", FORMAT) == FORMAT, "Expected " + FORMAT, "version")
    require(spec.get("space", "world") in ("world", "local"), "Unknown coordinate space")
    nodes = journey["nodes"]
    markers = _landmarks(scene, spec.get("landmarks", []), spec.get("space", "world") == "world", len(nodes))
    every = integer(spec.get("every", 4), 1, 1000000)
    gap = integer(spec.get("max_blind", 12), 0)
    width = integer(spec.get("width", 768), 128, 2048)
    height = integer(spec.get("height", 432), 128, 2048)
    fov = number(spec.get("fov", 70))
    require(15 <= fov <= 120, "Expected a vertical field of view between 15 and 120")
    vf = math.tan(math.radians(fov * 0.5))
    hf = vf * width / height
    maximum = number(spec.get("max_range", 64))
    water = number(spec.get("water_range", maximum))
    require(0 < water <= 2048 and 0 < maximum <= 2048, "Invalid sight range")
    indices, priority = _sample_ids(nodes, markers, every)
    require(
        len(indices) <= 16384 and len(indices) * sum(len(m["points"]) for m in markers.values()) <= 500000,
        "Reduce the number of route samples or landmark points",
        "limit",
    )
    physics = Physics(scene, movement_only=True)
    frames = []
    warnings = []
    gaps = []
    blind = None
    stats = {
        k: {
            "first_visible": None,
            "last_visible": None,
            "visible_frames": 0,
            "role": v["role"],
            "required": v["required"],
        }
        for k, v in markers.items()
    }
    for i in indices:
        frame = _camera(nodes, i)
        seen = frame["targets"] = {}
        for key, marker in markers.items():
            if not marker["start"] <= i <= marker["end"]:
                continue
            r = seen[key] = _visible(
                physics, frame, marker, hf, vf, water if nodes[i]["kind"] == "swim" else maximum
            )
            if r["visible"]:
                record = stats[key]
                if not record["visible_frames"]:
                    record["first_visible"] = i
                record["last_visible"] = i
                record["visible_frames"] += 1
        intended = [k for k in seen if markers[k]["role"] == "guide"]
        cues = [k for k in intended if seen[k]["visible"]]
        if intended and not cues:
            if blind is None:
                blind = i
            if frame["turn"] or frame["transfer"] or not i or frames and frames[-1]["turn"]:
                warnings.append({"index": i, "reason": "no_visible_cue", "world": frame["world"]})
        elif blind is not None:
            gaps.append([blind, i])
            blind = None
        distraction = [k for k in seen if markers[k]["role"] == "competitor" and seen[k]["visible"]]
        if intended and distraction:
            strongest = max(distraction, key=lambda k: seen[k]["prominence"])
            if seen[strongest]["prominence"] > max((seen[k]["prominence"] for k in cues), default=0):
                warnings.append(
                    {"index": i, "reason": "competing_landmark", "id": strongest, "world": frame["world"]}
                )
        frames.append(frame)
    if blind is not None:
        gaps.append([blind, len(nodes) - 1])
    failures = [
        {"reason": "never_visible", "id": k}
        for k, r in stats.items()
        if r["required"] and not r["visible_frames"]
    ]
    for a, b in gaps:
        if b - a > gap:
            failures.append({"reason": "blind_gap", "from": a, "to": b, "steps": b - a})
    shots = integer(spec.get("shots", 6), 0, 32)
    radius = integer(spec.get("radius", 24), 4, 32)
    selected = set(_even(sorted(priority), shots))
    for group in ([w["index"] for w in warnings], [f["index"] for f in frames if f["turn"]], indices):
        selected.update(_even(sorted(set(group) - selected), shots - len(selected)))
    textures = {}
    if output is not None and shots:
        root = Path(output)
        require(not root.exists(), "Choose a new frame directory", "output_conflict")
        textures = _frames(
            scene, [f for f in frames if f["index"] in selected], root, assets, radius, width, height, fov
        )
    report = {
        "format": "blockstudio.guidance-report/1",
        **textures,
        "journey": journey["revision"],
        "passed": not failures,
        "failures": failures,
        "warnings": warnings,
        "landmarks": stats,
        "blind_spans": gaps,
        "frames": frames,
        "selected": sorted(selected),
        "fov": fov,
        "width": width,
        "height": height,
        "approximate_collisions": sorted(physics.approximate),
    }
    report["revision"] = digest(report)
    if output is not None:
        save(Path(output) / "guidance.json", report)
    return report


_COLORS = {
    "walk": "#8fe0af",
    "boat": "#ffca80",
    "swim": "#6ec5ff",
    "inverted": "#f0bafa",
    "airflow": "#ade4ff",
    "rail": "#f8a298",
    "custom": "#b2addf",
}
_LABELS = {
    "visible": "可见",
    "occluded": "被遮挡",
    "range": "超出视距",
    "offscreen": "画面外",
    "blind_gap": "连续缺少引导",
    "never_visible": "必需地标始终不可见",
    "no_visible_cue": "未看到引导物",
    "competing_landmark": "邻近物体更显眼",
    "invalid_start": "起点不满足移动条件",
    "invalid_goal": "终点不满足移动条件",
    "budget": "已达搜索上限，连通性待定",
    "disconnected": "没有可用路径",
}


def _profile(nodes, guide):
    """World heights plotted against node number, including vertical and zero-length transfers."""
    heights = [n["world"][1] for n in nodes]
    bottom, top = min(heights) - 1, max(heights) + 1

    def x(i):
        return round(52 + 892 * i / max(1, len(nodes) - 1), 2)

    def y(h):
        return round(18 + 84 * (top - h) / (top - bottom), 2)

    svg = ['<svg viewBox="0 0 970 142" role="img" aria-label="按路线节点查看世界高度和引导盲区">']
    for h in (bottom, top):
        svg.append(f'<path d="M52 {y(h)}h892" stroke="#31516b"/><text x="3" y="{y(h) + 4}">{h:g}</text>')
    for a, b in guide.get("blind_spans", []):
        svg.append(
            f'<rect x="{x(a)}" y="18" width="{max(2, x(b) - x(a))}" height="84" fill="#f39963" opacity=".15"/>'
        )
    stride = max(1, math.ceil(len(nodes) / 4096))
    indices = sorted(set(range(0, len(nodes), stride)) | {len(nodes) - 1})
    lines = {}
    for a, b in zip(indices, indices[1:]):
        lines.setdefault(nodes[b]["kind"], []).append(f"M{x(a)} {y(heights[a])}L{x(b)} {y(heights[b])}")
    for kind, path in lines.items():
        svg.append(
            f'<path d="{"".join(path)}" fill="none" stroke="{_COLORS[kind]}" stroke-width="3" stroke-linecap="round"/>'
        )
    photos = {f["index"] for f in guide.get("frames", []) if "image" in f}
    last = -100
    for i in sorted(photos | {0, len(nodes) - 1}):
        point = f'<circle cx="{x(i)}" cy="{y(heights[i])}" r="5" stroke="#112032" stroke-width="2" fill="{_COLORS[nodes[i]["kind"]]}"><title>#{i} · Y {heights[i]}</title></circle>'
        if x(i) - last >= 38 and (i == len(nodes) - 1 or x(i) < 910):
            point += f'<text x="{x(i)}" y="128" text-anchor="middle">{i}</text>'
            last = x(i)
        svg.append(f'<a href="#step-{i}">{point}</a>' if i in photos else point)
    return "".join(svg) + "</svg>"


def journey_page(report):
    def esc(v):
        return escape(str(v))

    def label(reason):
        return esc(_LABELS.get(reason, reason))

    nodes = report["nodes"]
    guide = report.get("guidance", {})
    passage = []
    for leg in report["legs"]:
        n = nodes[leg["start"]]
        passage.append(
            f'<li style="border-left:3px solid {_COLORS[n["kind"]]}"><b>{esc(leg["mode"])}</b>　{leg["start"]}–{leg["end"]}<small>{esc(leg["entry"])} · {esc(n["world"])}</small></li>'
        )
    photos = []
    for f in guide.get("frames", []):
        if "image" not in f:
            continue
        labels = []
        for key, t in f["targets"].items():
            block = t["blocker"]
            note = (
                " · " + esc(block["world"]) + " " + esc(block["node"] or block["state"])
                if block and t["reason"] == "occluded"
                else ""
            )
            cls = "yes" if t["visible"] else "no"
            labels.append(
                f'<small class="{cls}">{esc(key)}　{label(t["reason"])} · {t["angle"]}° · {t["visible_samples"]}/{t["samples"]}{note}</small>'
            )
        image = "views/" + f["image"]
        photos.append(
            f'<figure id="step-{f["index"]}"><a href="{image}"><img loading="lazy" src="{image}" alt="节点 {f["index"]}"></a><figcaption><b>{f["index"]:03d}　{esc(f["mode"])}</b> · {esc(f["world"])}{"".join(labels)}</figcaption></figure>'
        )
    result = f"{len(nodes)} 个节点 · 成本 {report.get('cost', '—')}" if nodes else label(report["reason"])
    findings = guide.get("failures", []) + guide.get("warnings", []) if nodes else report["examples"]
    detail = []
    for row in findings[:30]:
        where = " · ".join(esc(row[k]) for k in ("id", "mode", "world", "node", "link") if row.get(k))
        step = f"#{row['index']}" if "index" in row else f"{row['from']}–{row['to']}" if "from" in row else ""
        detail.append(f"<li>{step}　{label(row['reason'])}　{where}</li>")
    profile = _profile(nodes, guide) if nodes else ""
    return f"""<!doctype html><html lang="zh"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(report["id"])} · BlockStudio</title><style>
body{{margin:3vw auto;background:#0d1928;color:#edf6fd;font:16px/1.6 system-ui,sans-serif;width:92%;max-width:1360px}}
h1{{margin:4px 0}}p,small{{color:#b0cadd;display:block}}a,b,.yes{{color:#77e2c6}}.no{{color:#ffba80}}
ol,section{{display:grid;gap:14px;padding:0;list-style:none;grid-template-columns:repeat(auto-fit,minmax(min(100%,240px),1fr))}}
section{{grid-template-columns:repeat(auto-fit,minmax(min(100%,420px),1fr))}}
figure,li,svg{{background:#17293d;margin:0;border-radius:10px;overflow:hidden}}li,figcaption{{padding:14px}}img,svg{{display:block;width:100%}}ul{{padding:0;overflow-wrap:anywhere}}li+li{{margin-top:2px}}
text{{fill:#bdd9ee;font:13px monospace}}figure:target{{outline:3px solid #77e2c6}}summary{{cursor:pointer;color:#ffce94}}details{{margin:16px 0}}
</style><small>BLOCKSTUDIO　 /　 05　 ·　 离线路线　 /　 {esc(report["source"]["id"])}</small>
<h1>{esc(report["id"])}</h1><p>{result}　·　{"检查通过" if report["passed"] else "请复查"}　·　<a href="journey.json">检查记录</a>
{'　·　<a href="gamebridge.json">GameBridge 路线</a>' if nodes else ""}</p>
<ol>{"".join(passage)}</ol>{profile}
{"<small>横轴为节点，纵轴为世界 Y。橙色区段表示未见引导物。点击取景点跳至截图。</small>" if photos else ""}
{("<details" + ("" if report["passed"] else " open") + "><summary>复查项 · " + str(len(findings)) + "</summary><ul>" + "".join(detail) + "</ul></details>") if detail else ""}
<section>{"".join(photos)}</section>
<p>按抵达方向取景。可见比例以地标采样点计。离线路线未执行游戏操作。</p></html>"""
