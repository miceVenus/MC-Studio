"""Static architectural assertions. Runtime mechanics are verified separately in MC."""

from __future__ import annotations

from collections import deque

from . import worldgen
from .catalog import COLOR
from .common import StudioError, integer, items, keys, mapping, number, require, resource
from .state import STEPS, add, corners, parse, pos, within
from .templates import check_entities

CHECKS = {
    "path": "from to",
    "expect": "at block",
    "sky": "at",
    "clear": "from to",
    "support": "at",
    "connected": "",
}


def components(scene, group=None, limit=16, *, ground=None, anchors=()):
    """Six-neighbour connected components. This describes voxels, not collision shapes."""
    if group:
        require(group in scene.groups, f"Unknown group {group}", "unknown_group")
    remaining = {
        p
        for p, c in scene.grid.items()
        if not c.state.air and (not group or c.group == group or c.group.startswith(group + "/"))
    }
    parts = []
    anchored = set(anchors)
    require(
        anchored <= remaining,
        "Anchor must be a placed block in the selected group",
        "anchor",
        positions=sorted(anchored - remaining)[:limit],
    )
    while remaining:
        root = remaining.pop()
        start = root
        queue = deque([root])
        count = 0
        supported = False
        owners = set()
        while queue:
            p = queue.popleft()
            count += 1
            owners.add(scene.grid[p].group)
            start = min(start, p)
            if p in anchored or (ground is not None and p[1] <= ground):
                supported = True
            for d in (*STEPS, (0, 1, 0), (0, -1, 0)):
                other = add(p, d)
                if other in remaining:
                    remaining.remove(other)
                    queue.append(other)
        parts.append((count, start, sorted(owners)[:8], supported))
    parts.sort(key=lambda item: (-item[0], item[1]))

    def describe(part):
        n, p, g, supported = part
        return {
            "blocks": n,
            "at": p,
            "world": scene.world(p),
            "groups": g,
            **({"anchored": supported} if ground is not None or anchors else {}),
        }

    report = {"count": len(parts), "parts": [describe(part) for part in parts[:limit]]}
    if ground is not None or anchors:
        floating = [part for part in parts if not part[3]]
        report.update(unanchored=len(floating), floating=[describe(part) for part in floating[:limit]])
    return report


def location(scene, ref):
    if isinstance(ref, str):
        require(ref in scene.markers, f"Unknown marker {ref}", "unknown_marker")
        return scene.markers[ref]["at"]
    point = pos(ref)
    require(within(point, scene.size), f"Check outside template: {point}", "out_of_bounds")
    return point


def _open(scene, p):
    if not within(p, scene.size):
        return False
    cell = scene.grid.get(p)
    if not cell or cell.state.air:
        return True
    block = cell.state.id
    if block in ("minecraft:water", "minecraft:lava", "minecraft:powder_snow"):
        return False
    return scene.catalog.blocks.get(block, {}).get(
        "passable", block.endswith(("_torch", "_sign", "_sapling"))
    )


def _stands(scene, p):
    cell = scene.grid.get(p)
    if not cell or cell.state.air or cell.state.id in ("minecraft:water", "minecraft:lava"):
        return False
    block = cell.state.id
    if block.endswith(("_stairs", "_slab")):
        return True
    return scene.catalog.blocks.get(block, {}).get(
        "solid",
        not block.endswith(("_wall", "_fence", "_pane", "_sign", "_torch", "_door", "_sapling", "lantern")),
    )


def _walkable(scene, p):
    return _open(scene, p) and _open(scene, add(p, (0, 1, 0))) and _stands(scene, add(p, (0, -1, 0)))


def distance(scene, start, goal):
    """Conservative grid BFS. One step up or down, head clearance for height changes."""
    for endpoint in start, goal:
        require(
            _walkable(scene, endpoint),
            f"No standing space at {endpoint}",
            "path_obstructed",
            pos=endpoint,
            hint="Use the player's feet coordinate, with a solid block below.",
        )
    seen = {start}
    queue = deque([(start, 0)])
    while queue:
        p, steps = queue.popleft()
        if p == goal:
            return steps
        require(len(seen) < 500_000, "Path search exceeded 500000 cells", "limit")
        for delta in STEPS:
            neighbor = add(p, delta)
            for dy in (0, 1, -1):
                candidate = add(neighbor, (0, dy, 0))
                if candidate in seen or not _walkable(scene, candidate):
                    continue
                if dy != 0 and not _open(scene, add(p if dy == 1 else candidate, (0, 2, 0))):
                    continue
                seen.add(candidate)
                queue.append((candidate, steps + 1))
    raise StudioError("path_obstructed", f"Cannot reach {goal} from {start}", reachable=len(seen))


def _check(scene, spec):
    kind = mapping(spec, "check").get("kind")
    require(isinstance(kind, str) and kind in CHECKS, "Unknown check", allowed=list(CHECKS))
    keys(spec, "kind " + CHECKS[kind], CHECKS[kind])
    result = {"kind": kind}
    if kind == "connected":
        report = components(scene)
        require(report["count"] == 1, "Non-air cells form separate components", "disconnected", **report)
        result["blocks"] = report["parts"][0]["blocks"]
    elif kind in ("path", "clear"):
        a, b = (location(scene, spec[k]) for k in ("from", "to"))
        if kind == "path":
            result["steps"] = distance(scene, a, b)
        else:
            lo, hi = corners(a, b)
            for p, cell in scene.grid.items():
                if all(low_value <= v <= h for low_value, v, h in zip(lo, p, hi)) and not cell.state.air:
                    raise StudioError("clearance", f"{cell.state} in required clearance at {p}", pos=p)
    else:
        p = location(scene, spec["at"])
        result["at"] = p
        if kind == "sky":
            for y in range(p[1] + 1, scene.size[1]):
                above = p[0], y, p[2]
                cell = scene.grid.get(above)
                if cell and not cell.state.air:
                    raise StudioError("sky_blocked", f"{cell.state} obstructs open sky above {p}", pos=above)
        elif kind == "support":
            require(_stands(scene, add(p, (0, -1, 0))), f"Unsupported point {p}", "unsupported", pos=p)
        elif kind == "expect":
            require(isinstance(spec["block"], str), "Specify a block state")
            expected = parse(spec["block"])
            cell = scene.grid.get(p)
            props = (
                {}
                if not cell
                else {
                    **scene.catalog.blocks.get(cell.state.id, {}).get("default", {}),
                    **dict(cell.state.properties),
                }
            )
            require(
                cell
                and cell.state.id == expected.id
                and all(props.get(k) == v for k, v in expected.properties),
                f"Expected {expected} at {p}",
                "block_mismatch",
                found=str(cell.state) if cell else None,
                pos=p,
            )
    return result


def check_scene(scene):
    check_entities(scene.entities, scene.size)
    from .compiler import name
    from .render import VIEWS

    for key, camera in mapping(scene.source.get("cameras", {}), "cameras").items():
        require(
            name(key) not in VIEWS and key not in scene.markers,
            f"View {key} already exists",
            "duplicate_camera",
        )
        keys(camera, "eye target fov projection ortho_height", "eye target")
        require(
            camera.get("projection", "perspective") in ("ortho", "perspective"), "Invalid camera projection"
        )
        if camera.get("projection") == "ortho":
            require(
                0.01 <= number(camera.get("ortho_height")) <= 1e6, "Orthographic cameras need ortho_height"
            )
        for field in ("eye", "target"):
            require(
                len(items(camera[field])) == 3 and all(abs(number(i)) < 1e6 for i in camera[field]),
                "Camera needs eye and target vectors",
            )
        require(tuple(camera["eye"]) != tuple(camera["target"]), "Camera eye and target cannot coincide")
        require(15 <= number(camera.get("fov", 68)) <= 120, "FOV must be between 15 and 120")
    for p, cell in scene.grid.items():
        if cell.state.id == "minecraft:lily_pad":
            bed = scene.grid.get(add(p, (0, -1, 0)))
            if (
                bed
                and bed.state.id not in ("minecraft:water", "minecraft:ice", "minecraft:frosted_ice")
                and dict(bed.state.properties).get("waterlogged") != "true"
            ):
                scene.warn("unsupported_lily", "A lily pad may break without water or ice beneath it.", pos=p)
    for rid, look in mapping(scene.source.get("appearance", {})).items():
        resource(rid)
        keys(look, "color shape glow opacity boxes texture textures")
        if "texture" in look:
            resource(look["texture"])
        if "textures" in look:
            from .assets import DIRS

            table = mapping(look["textures"])
            keys(table, "side " + " ".join(DIRS))
            require(
                "texture" in look or "side" in table or set(DIRS) <= table.keys(),
                "Choose a default side texture or provide all six faces",
                "appearance",
            )
            for value in table.values():
                resource(value)
        if "color" in look:
            require(
                isinstance(look["color"], str) and COLOR.fullmatch(look["color"]),
                f"Expected #rrggbb for {rid}",
                "appearance",
            )
        if "glow" in look:
            integer(look["glow"], 0, 15)
        if "opacity" in look:
            integer(look["opacity"], 1, 100)
        if "shape" in look:
            require(
                look["shape"]
                in (
                    "block",
                    "slab",
                    "stairs",
                    "plant",
                    "lamp",
                    "lantern",
                    "postbox",
                    "pane",
                    "pillar",
                    "fence",
                    "cross",
                    "leaf",
                    "water",
                    "chain",
                    "sign",
                ),
                "Unknown preview shape",
                "appearance",
            )
        for box in items(look.get("boxes", [])):
            require(len(items(box)) == 6, "Expected six box coordinates")
            require(
                all(-32 <= number(v) <= 48 for v in box), "Custom box outside accepted range", "appearance"
            )
            lo, hi = box[:3], box[3:]
            require(all(a < b for a, b in zip(lo, hi)), f"Degenerate preview box for {rid}", "appearance")
    checks = items(scene.source.get("checks", []))
    require(len(checks) <= 256, "Too many checks", "limit")
    for i, spec in enumerate(checks):
        try:
            scene.checks.append(_check(scene, spec))
        except StudioError as exc:
            exc.at = f"checks[{i}]"
            raise
    if "routes" in scene.source:
        from .routes import audit_routes, route_summary

        result = route_summary(audit_routes(scene, scene.source["routes"]), limit=256)
        for row in result["routes"]:
            scene.checks.append({"kind": "route", **row})
            if row["alerts"]:
                scene.warn(
                    "route",
                    "A monitored route needs attention.",
                    route=row["id"],
                    steps=row.get("steps"),
                    alerts=row["alerts"],
                    world=row.get("detail", {}).get("world", row["goal"]),
                )
    try:
        worldgen.files(scene)
    except StudioError as exc:
        exc.at = "worldgen"
        raise
