"""Batched, bounded architectural queries and colour-coded XZ diagnostic maps."""

from __future__ import annotations

import math
import struct
import zlib
from collections import Counter
from pathlib import Path

from .checks import components
from .common import StudioError, integer, items, keys, mapping, number, require, save
from .physics import Physics, bounds, entity
from .state import add, corners, pos, within

CHECKS = {
    "path": ("from to", "limit snap route max_steps min_steps max_ratio warn_ratio warn_extra"),
    "clearance": ("at", "stand"),
    "width": ("at axis minimum", "maximum"),
    "sight": ("from to", "eye_height target_height exact glass target_group"),
    "cover": ("at", "height range glass"),
    "dark": ("from to", "threshold sky floors"),
    "light": ("at", "threshold sky"),
    "floating": ("", "group max_parts ground_y anchors"),
    "fluid_leaks": ("", "group block unknown"),
    "overlap": ("", "group allow"),
    "empty": ("from to", ""),
    "filled": ("from to block", ""),
}
COLORS = {
    "outside": "#1b2330",
    "solid": "#586478",
    "blocked": "#e76c56",
    "clear": "#66c9a9",
    "unsupported": "#354454",
    "route": "#ffe08a",
    "start": "#fffce6",
    "end": "#ec9ad8",
    "focus": "#70cbff",
}


def guide_analysis():
    return {
        "fields": ["space", "entity", "checks", "maps", "limit"],
        "space": ["local", "world"],
        "entity": entity(),
        "support": ["center", "full"],
        "checks": {
            kind: {"requires": req.split(), "optional": ["name", "entity", *opt.split()]}
            for kind, (req, opt) in CHECKS.items()
        },
        "maps": {"requires": ["layer"], "optional": ["region", "scale", "sky", "entity"], "legend": COLORS},
        "example": {
            "entity": {"width": 2.4, "height": 4, "support": "full"},
            "checks": [{"kind": "path", "from": "entrance", "to": "boss", "route": True}],
            "maps": [{"layer": 1, "scale": 4}],
        },
    }


def _rgb(hex):
    return tuple(int(hex[i : i + 2], 16) for i in (1, 3, 5))


def _png(w, h, rows):
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

    raw = b"".join(b"\0" + row for row in rows)
    require(len(raw) == h * (1 + 3 * w), "Invalid map dimensions", "analysis")
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw, 7))
        + chunk(b"IEND", b"")
    )


def _heat(t):
    # Indigo → violet → rust → saffron → cream. Fixed range across all diagrams.
    stops = ((23, 26, 49), (72, 54, 123), (175, 78, 88), (244, 158, 67), (255, 244, 175))
    k = t / 15 * (len(stops) - 1)
    i = min(len(stops) - 2, int(k))
    return tuple(round(a + (b - a) * (k - i)) for a, b in zip(stops[i], stops[i + 1]))


def _maps(physics, y, rect, body, paths, scale, sky, output, index=1):
    scene = physics.scene
    x0, z0, x1, z1 = rect
    width = x1 - x0 + 1
    height = z1 - z0 + 1
    require(
        0 <= x0 <= x1 < scene.size[0] and 0 <= z0 <= z1 < scene.size[2] and 0 <= y < scene.size[1],
        "Map bounds outside scene",
        "out_of_bounds",
    )
    require(
        max(width, height) * scale <= 4096 and width * height <= 262144, "Reduce map area or scale", "limit"
    )
    overlay = {}
    for path in paths:
        for x, h, z in path:
            if abs(h - y) <= 0.51:
                overlay[x, z] = "route"
        for p, kind in ((path[0], "start"), (path[-1], "end")):
            if abs(p[1] - y) <= 0.51:
                overlay[p[0], p[2]] = kind
    for m in scene.markers.values():
        x, h, z = m["at"]
        if abs(h - y) <= 0.51:
            overlay.setdefault((x, z), "focus")
    maps = {"clearance": [], "light": []}
    counts = Counter()
    histogram = Counter()
    for z in range(z0, z1 + 1):
        row = {k: bytearray() for k in maps}
        for x in range(x0, x1 + 1):
            p = x, y, z
            cell = scene.grid.get(p)
            if cell and not cell.state.air and physics.material(cell.state)[1]:
                status = "solid"
            elif physics.obstruction(bounds(p, body), body["fluids"]):
                status = "blocked"
            elif physics.stands(p, body):
                status = "clear"
            else:
                status = "unsupported"
            counts[status] += 1
            level = physics.light(p, sky)
            histogram[level] += 1
            for key, color in (
                ("clearance", _rgb(COLORS[overlay.get((x, z), status)])),
                ("light", _heat(level) if status != "solid" else (35, 42, 48)),
            ):
                row[key].extend(bytes(color) * scale)
        for key in maps:
            maps[key].extend([bytes(row[key])] * scale)
    images = {}
    for key, rows in maps.items():
        suffix = f"_{index}" if index > 1 else ""
        filename = Path(output) / f"{key}_y{scene.world((0, y, 0))[1]}{suffix}.png"
        images[key] = str(save(filename, _png(width * scale, height * scale, rows)))
    return {
        "images": images,
        "entity": body,
        "routes": len(paths),
        "layer": y,
        "world_layer": y + scene.origin[1],
        "scale": scale,
        "bounds": rect,
        "orientation": "north up, east right",
        "clearance": counts,
        "light": dict(sorted(histogram.items())),
        "colors": COLORS,
        "light_colors": [("#%02x%02x%02x" % _heat(v)) for v in range(16)],
    }


def _point(scene, value, world, *, floats=False):
    if isinstance(value, str):
        require(value in scene.markers, "Unknown marker", "unknown_marker", marker=value)
        return scene.markers[value]["at"]
    p = tuple(number(v) for v in items(value)) if floats else pos(value)
    require(len(p) == 3, "Expected a point")
    q = scene.local(p) if world else p
    require(within(q, scene.size), "Analysis outside scene", "out_of_bounds", pos=q, world=scene.world(q))
    return q


def _check(physics, spec, world, defaults, maximum):
    scene = physics.scene
    kind = spec.get("kind")
    require(kind in CHECKS, "Unknown analysis check", "analysis", allowed=sorted(CHECKS))
    req, opt = CHECKS[kind]
    keys(spec, f"kind name entity {req} {opt}", req)
    body = entity({**defaults, **mapping(spec.get("entity", {}))})

    def point(k, *, floats=False):
        return _point(scene, spec[k], world, floats=floats)

    if kind == "path":
        start, goal = point("from", floats=True), point("to", floats=True)
        from .routes import _policy, route_alerts, route_metrics

        policy = _policy(
            {
                k: spec[k]
                for k in ("max_steps", "min_steps", "max_ratio", "warn_ratio", "warn_extra")
                if k in spec
            }
        )
        result = physics.route(
            start, goal, body, limit=spec.get("limit", 100000), snap=spec.get("snap", 0.001)
        )
        result["reachable"] = result["pass"]
        if result["reachable"]:
            result.update(route_metrics(result["path"]))
            result["alerts"] = route_alerts(result, policy)
            if any(a["severity"] == "error" for a in result["alerts"]):
                result.update({"pass": False, "reason": "route_budget"})
        return result
    if kind == "clearance":
        p = point("at", floats=True)
        hit = physics.obstruction(bounds(p, body), body["fluids"])
        supported = physics.stands(p, body) if spec.get("stand", False) else True
        return {"pass": hit is None and supported, "at": p, "hit": hit, "supported": supported}
    if kind == "width":
        p = point("at")
        require(spec["axis"] in ("x", "z"), "Width uses x or z")
        axis = "xyz".index(spec["axis"])
        minimum = integer(spec["minimum"], 1, 1024)
        cap = integer(spec.get("maximum", 1024), 1, 1024)
        width = 0
        extents = []
        for sign in (-1, 1):
            count = 0
            for step in range(cap):
                q = list(p)
                q[axis] += step * sign
                if not within(q, scene.size) or not physics.stands(q, body):
                    break
                count += 1
            extents.append(count)
        width = max(0, sum(extents) - 1)
        return {"pass": width >= minimum, "width": width, "minimum": minimum, "at": p}
    if kind == "sight":
        a, b = point("from", floats=True), point("to", floats=True)
        if not spec.get("exact", False):
            a = add(a, (0.5, number(spec.get("eye_height", 1.62)), 0.5))
            b = add(b, (0.5, number(spec.get("target_height", 0.5)), 0.5))
        hit = physics.ray(a, b, glass=spec.get("glass", True), ignore_target="target_group" not in spec)
        if "target_group" in spec:
            target = spec["target_group"]
            require(target in scene.groups, "Missing sight target group", "unknown_group", group=target)
            reached = hit and (hit["group"] == target or hit["group"].startswith(target + "/"))
            return {"pass": bool(reached), "from": a, "to": b, "hit": hit, "target": target}
        return {"pass": hit is None, "from": a, "to": b, "hit": hit}
    if kind == "cover":
        p = point("at")
        eye = add(p, (0.5, number(spec.get("height", body["height"])), 0.5))
        target = add(eye, (0, integer(spec.get("range", scene.size[1]), 1, 2048), 0))
        hit = physics.ray(eye, target, glass=spec.get("glass", False), ignore_target=False)
        return {"pass": bool(hit), "at": p, "cover": hit}
    if kind == "light":
        p = point("at")
        level = physics.light(p, spec.get("sky", False))
        return {"pass": level >= integer(spec.get("threshold", 1), 0, 15), "at": p, "light": level}
    if kind in ("dark", "empty", "filled"):
        lo, hi = corners(point("from"), point("to"))
        require(
            math.prod(b - a + 1 for a, b in zip(lo, hi)) <= 2_097_152, "Narrow the analysis region", "limit"
        )
        threshold = integer(spec.get("threshold", 1), 0, 15)
        count = tested = 0
        samples = []
        for y in range(lo[1], hi[1] + 1):
            for x in range(lo[0], hi[0] + 1):
                for z in range(lo[2], hi[2] + 1):
                    p = x, y, z
                    c = scene.grid.get(p)
                    if kind == "dark":
                        if spec.get("floors", True) and not physics.stands(p, body):
                            continue
                        if c and not c.state.air and physics.material(c.state)[1]:
                            continue
                        bad = physics.light(p, spec.get("sky", False)) < threshold
                    elif kind == "filled":
                        expected = spec["block"]
                        bad = c is None or (str(c.state) if "[" in expected else c.state.id) != expected
                    else:
                        bad = c and not c.state.air
                    tested += 1
                    if bad:
                        count += 1
                        if len(samples) < maximum:
                            samples.append(
                                {
                                    "at": p,
                                    "world": scene.world(p),
                                    **(
                                        {
                                            "state": str(c.state) if c else None,
                                            "group": c.group if c else None,
                                        }
                                        if kind != "dark"
                                        else {"light": physics.light(p, spec.get("sky", False))}
                                    ),
                                }
                            )
        return {"pass": not count, "tested": tested, "count": count, "samples": samples}
    if kind == "floating":
        anchors = [_point(scene, ref, world) for ref in items(spec.get("anchors", []))]
        base = scene.origin[1] if world else 0
        ground = spec.get("ground_y", None if anchors else base)
        if ground is not None:
            ground = integer(ground) - base
        info = components(scene, spec.get("group"), maximum, ground=ground, anchors=anchors)
        return {
            "pass": not info.get("unanchored", 0) and info["count"] <= integer(spec.get("max_parts", 1), 0),
            **info,
        }
    if kind == "fluid_leaks":
        from .state import STEPS

        group = spec.get("group")
        require(group is None or group in scene.groups, "Unknown fluid group", "unknown_group", group=group)
        ids = (
            {spec["block"]}
            if "block" in spec
            else {"minecraft:water", "minecraft:bubble_column", "minecraft:lava"}
        )
        unknown = spec.get("unknown", "report")
        require(unknown in ("report", "open", "ignore"), "unknown must be report, open or ignore")
        samples = []
        openings = set()
        possible = set()
        tested = 0
        for p, c in sorted(scene.grid.items()):
            if c.state.id not in ids or (group and c.group != group and not c.group.startswith(group + "/")):
                continue
            tested += 1
            for step in (*STEPS, (0, -1, 0)):
                q = add(p, step)
                neighbor = scene.grid.get(q)
                if neighbor and not neighbor.state.air:
                    continue
                if neighbor is None and unknown == "ignore":
                    continue
                explicit = neighbor is not None
                if explicit:
                    openings.add(q)
                else:
                    possible.add(q)
                if len(samples) < maximum:
                    samples.append(
                        {
                            "at": p,
                            "world": scene.world(p),
                            "group": c.group,
                            "opening": q,
                            "world_opening": scene.world(q),
                            "kind": "air" if explicit else "untouched",
                        }
                    )
        return {
            "pass": not openings and (not possible or unknown != "open"),
            "tested": tested,
            "openings": len(openings),
            "unresolved": len(possible),
            "samples": samples,
        }
    if kind == "overlap":
        allow = {tuple(row) for row in items(spec.get("allow", []))}
        group = spec.get("group")
        require(group is None or group in scene.groups, "Unknown overlap group", "unknown_group", group=group)
        pairs = [
            e
            for key, e in scene.overlaps.items()
            if key not in allow and (not group or any(k == group or k.startswith(group + "/") for k in key))
        ]
        pairs.sort(key=lambda e: (-e["count"], e["from"], e["to"]))
        return {
            "pass": not pairs,
            "overlaps": sum(e["count"] for e in pairs),
            "pairs": len(pairs),
            "samples": pairs[:maximum],
        }


def analyze(scene, request, output=None):
    """All point coordinates default to the local scene. Set space=world for world coordinates."""
    keys(request, "space entity checks maps limit")
    require(request.get("space", "local") in ("local", "world"), "Unknown analysis coordinates")
    world = request.get("space") == "world"
    defaults = mapping(request.get("entity", {}))
    maximum = integer(request.get("limit", 16), 1, 256)
    physics = Physics(scene)
    result = {
        "format": "blockstudio.analysis/1",
        "id": scene.id,
        "origin": scene.origin,
        "checks": [],
        "maps": [],
    }
    paths = []
    for index, spec in enumerate(items(request.get("checks", []))):
        try:
            response = _check(physics, mapping(spec), world, defaults, maximum)
            if "path" in response:
                path = response.pop("path")
                paths.append((entity({**defaults, **mapping(spec.get("entity", {}))}), path))
                if spec.get("route", False):
                    response["route"] = [scene.world(p) if world else p for p in path]
                else:
                    response["via"] = [
                        scene.world(p) if world else p
                        for p in path[:: max(1, math.ceil(len(path) / maximum))]
                    ]
            if "at" in response:
                response["world"] = scene.world(response["at"])
            for k in ("hit", "cover", "detail"):
                hit = response.get(k)
                if hit and "at" in hit:
                    hit["world"] = scene.world(hit["at"])
            result["checks"].append({"kind": spec["kind"], "name": spec.get("name", str(index)), **response})
        except StudioError as exc:
            exc.at = exc.at or f"checks[{index}]"
            raise
    layers = Counter()
    for spec in items(request.get("maps", [])):
        require(output, "Map output needs an output directory")
        keys(spec, "layer region scale sky entity", "layer")
        y = integer(spec["layer"]) - (scene.origin[1] if world else 0)
        rect = [0, 0, scene.size[0] - 1, scene.size[2] - 1]
        if "region" in spec:
            rect = items(spec["region"])
            require(len(rect) == 4, "Map region expects x0 z0 x1 z1")
            rect = [integer(v) - (scene.origin[2 * (k % 2)] if world else 0) for k, v in enumerate(rect)]
        body = entity({**defaults, **mapping(spec.get("entity", {}))})
        layers[y] += 1
        result["maps"].append(
            _maps(
                physics,
                y,
                rect,
                body,
                [path for agent, path in paths if agent == body],
                integer(spec.get("scale", 4), 1, 32),
                spec.get("sky", False),
                output,
                layers[y],
            )
        )
    result["passed"] = all(c["pass"] for c in result["checks"])
    result["approximate_collisions"] = sorted(physics.approximate)[:maximum]
    result["approximate_count"] = len(physics.approximate)
    if output:
        result["report"] = str(Path(output) / "analysis.json")
        save(result["report"], result)
    return result
