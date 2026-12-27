"""Small, bounded observations for agents. Avoid sending entire voxel lists."""

from collections import Counter

from .common import integer, require
from .state import corners, pos

SYMBOLS = "123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz@%&*+"


def inspect_scene(
    scene, *, at=None, layer=None, region=None, group=None, limit=32, world=False, cells=False, offset=0
):
    integer(limit, 1, 256)
    integer(offset, 0)
    result = {"id": scene.id, "size": scene.size, "origin": scene.origin}
    if world:
        if at is not None:
            at = scene.local(pos(at))
        if region is not None:
            region = scene.local(pos(region[:3])) + scene.local(pos(region[3:]))
        if layer is not None:
            layer -= scene.origin[1]
    if at is not None:
        return {**result, **scene.inspect(pos(at))}
    if group is not None:
        require(group in scene.groups, f"No group {group}", "unknown_group")
    lo, hi = (0, 0, 0), tuple(v - 1 for v in scene.size)
    if region is not None:
        require(len(region) == 6, "Region requires x0 y0 z0 x1 y1 z1")
        lo, hi = corners(pos(region[:3]), pos(region[3:]))
        scene.inspect(lo)
        scene.inspect(hi)
    if layer is not None:
        layer = integer(layer, lo[1], hi[1])
        lo, hi = (lo[0], layer, lo[2]), (hi[0], layer, hi[2])

    def belongs(g):
        return group is None or g == group or g.startswith(group + "/")

    def inside(p):
        return all(a <= b <= c for a, b, c in zip(lo, p, hi))

    points = [p for p, c in scene.grid.items() if inside(p) and belongs(c.group)]
    counts = Counter(str(scene.grid[p].state) for p in points)
    if cells:
        points.sort(key=lambda p: (p[1], p[2], p[0]))
        window = [scene.inspect(p) for p in points[offset : offset + limit]]
        result.update(
            cells=window,
            offset=offset,
            next_offset=offset + limit if offset + limit < len(points) else None,
            project_revision=scene.project_revision,
        )
    result.update(
        region=[lo, hi],
        world_region=[scene.world(lo), scene.world(hi)],
        states=len(counts),
        blocks=sum(counts.values()),
        materials=counts.most_common(limit),
    )
    if layer is not None:
        require(
            hi[0] - lo[0] < 160 and hi[2] - lo[2] < 160, "Use --region to inspect up to 160 × 160", "limit"
        )
        symbols = {}
        rows = []
        for z in range(lo[2], hi[2] + 1):
            row = []
            for x in range(lo[0], hi[0] + 1):
                c = scene.grid.get((x, layer, z))
                if c is None or not belongs(c.group):
                    symbol = " "
                elif c.state.air:
                    symbol = "."
                else:
                    symbol = symbols.setdefault(
                        str(c.state), SYMBOLS[len(symbols)] if len(symbols) < len(SYMBOLS) else "?"
                    )
                row.append(symbol)
            rows.append("".join(row))
        result.update(
            rows=rows,
            legend={
                " ": "untouched",
                ".": "explicit air",
                "?": "other",
                **{v: k for k, v in symbols.items() if v != "?"},
            },
            orientation="north at top, east at right",
        )
    stats = scene.group_stats()
    entries = [(g, s) for g, s in stats.items() if belongs(g)]
    markers = [(k, m) for k, m in scene.markers.items() if belongs(k) and inside(m["at"])]
    result.update(
        groups=dict(entries[:limit]),
        group_count=len(entries),
        markers=dict(markers[:limit]),
        marker_count=len(markers),
    )
    return result


def describe_node(scene, uid, *, offset=0, limit=16):
    """Look up the unexpanded and evaluated inputs of one operation or component."""
    from .compiler import NODE_FIELDS

    integer(limit, 1, 256)
    integer(offset, 0)
    require(isinstance(uid, str) and uid, "Provide a component path or operation UID", "unknown_node")
    component = None
    path = None
    op = uid
    if op not in scene.operations:
        found = next(((label, g) for label, g in scene.groups.items() if g["uid"] == uid), None)
        if not found and uid in scene.groups:
            found = (uid, scene.groups[uid])
        require(found, f"Unknown node {uid}", "unknown_node", node=uid)
        path, component = found
        op = component.get("operation", uid)
    require(op in scene.definitions, "Missing definition", "unknown_node", node=op)
    src = scene.operations[op]
    raw, expanded, params, pose = scene.definitions[op]
    if component is None and src["group"]:
        path = src["group"]
        component = scene.groups[path]

    def summary(value):
        if isinstance(value, dict) and "op" in value:
            return {k: v for k, v in value.items() if k in ("op", "name", "uid", "prefab", "file")}
        return value

    def describe(d):
        result = {}
        for k, v in d.items():
            if isinstance(v, (list, tuple)) and (
                k in ("nodes", "left", "right", "blocks", "palette", "patches", "heights") or len(v) > 256
            ):
                result[k] = {
                    "total": len(v),
                    "offset": offset,
                    "items": [summary(i) for i in v[offset : offset + limit]],
                    "next_offset": offset + limit if offset + limit < len(v) else None,
                }
            else:
                result[k] = v
        return result

    mandatory, optional = NODE_FIELDS[src["op"]]
    detail = {
        "id": scene.id,
        "project_revision": scene.project_revision,
        "node": src,
        "component": {"path": path, **component} if component else None,
        "source": describe(raw),
        "resolved": describe(expanded),
        "parameters": params,
        "parent_frame": {
            "origin": pose.offset,
            "world": scene.world(pose.offset),
            "rotate": 90 * pose.turns,
            "mirror_x": pose.flip,
        },
        "fields": {"required": mandatory.split(), "optional": optional.split()},
    }
    if component and "element" in component and uid != op and "elements" in raw:
        detail["instance_override"] = raw["elements"].get(str(component["element"]), {})
    return detail


def diff(first, second, limit=16):
    changes = Counter()
    examples = []
    for p in sorted(first.grid.keys() | second.grid.keys(), key=lambda p: (p[1], p[2], p[0])):
        a, b = first.grid.get(p), second.grid.get(p)
        if a is None:
            kind = "added"
        elif b is None:
            kind = "omitted"
        elif a.state != b.state:
            kind = "replaced"
        elif a.nbt != b.nbt:
            kind = "nbt"
        else:
            continue
        changes[kind] += 1
        if len(examples) < limit:
            examples.append(
                {
                    "at": p,
                    "before": str(a.state) if a else None,
                    "after": str(b.state) if b else None,
                    "kind": kind,
                }
            )
    markers = sorted(
        k
        for k in first.markers.keys() | second.markers.keys()
        if first.markers.get(k) != second.markers.get(k)
    )
    fields = [
        f
        for f in ("id", "size", "worldgen", "origin", "data_version")
        if first.source.get(f, []) != second.source.get(f, [])
    ]
    if first.entities != second.entities:
        fields.append("entities")
    return {
        "changed": sum(changes.values()),
        "changes": dict(changes),
        "examples": examples,
        "marker_count": len(markers),
        "markers": markers[:limit],
        "fields": fields,
        "equal": not (changes or markers or fields),
    }
