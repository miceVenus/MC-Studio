"""Non-destructive, component-local single-cell corrections for imported and generated geometry."""

from __future__ import annotations

from .common import keys, require
from .history import History
from .state import Pose, pos, scale


def _frame(scene, group):
    if not group:
        return Pose(scale(scene.origin, -1)) if scene.source.get("space") == "world" else Pose()
    item = scene.groups[group]
    return Pose(item["at"], item["rotate"] // 90, item["mirror_x"])


def _validate(value):
    keys(value, "block nbt discard_nbt omit")
    require("block" not in value or isinstance(value["block"], str), "Use a block state string", "patch")
    require(
        type(value.get("omit", False)) is bool and type(value.get("discard_nbt", False)) is bool,
        "omit and discard_nbt must be booleans",
        "patch",
    )
    require(
        ("block" in value) != value.get("omit", False),
        "Specify a replacement block or omit=true to leave terrain untouched",
        "patch",
    )
    require(
        "nbt" not in value or ("block" in value and not value.get("discard_nbt")),
        "NBT requires a replacement block and conflicts with discard_nbt",
        "patch",
    )


def correction(scene, hit, value):
    """Turn a validated image hit into a patch. Never rewrite a shared stamp or prefab."""
    _validate(value)
    p = tuple(hit["pos"])
    cell = scene.grid[p]
    frame = _frame(scene, cell.group)
    component = scene.groups[cell.group]["uid"] if cell.group else ""
    local = frame.inverse().point(p)
    generator = cell.generated or cell.node
    uid = "voxel_" + History.digest([component, local, generator])[:20]
    previous = scene.operations.get(cell.node, {})
    if cell.node == "@" + uid and previous.get("op") == "retouch" and not previous.get("mount"):
        # Keep the same UID when adjusting this correction multiple times.
        old = scene.definitions[cell.node][1]["value"]
        if "nbt" in old and "nbt" not in value and not value.get("discard_nbt"):
            require(
                "block" in value and value["block"].split("[", 1)[0] == cell.state.id,
                "Replacing this block entity requires nbt or discard_nbt=true",
                "invalid_entity",
                pos=p,
            )
            value = {**value, "nbt": old["nbt"]}
        return {"target": cell.node, "set": {"value": value, "enabled": True}}
    ordinal = 1
    base = uid
    while "@" + uid in scene.operations:
        ordinal += 1
        uid = f"{base}_{ordinal}"
    node = {
        "op": "retouch",
        "uid": uid,
        "component": component,
        "at": list(local),
        "generator": generator,
        "value": value,
    }
    return {"target": "$scene", "append": [node]}


def apply(builder, node, depth):
    require(depth == 0, "Retouch is a scene-level correction", "patch")
    scene = builder.scene
    uid = node.get("component", "")
    generator = node.get("generator")
    local = pos(node["at"])
    value = node["value"]
    _validate(value)
    require(
        isinstance(uid, str) and (generator is None or isinstance(generator, str)),
        "Use a component UID and optional generator UID",
        "patch",
    )
    require(type(node.get("enabled", True)) is bool, "enabled must be boolean", "patch")
    if not node.get("enabled", True):
        return
    group = ""
    if uid:
        if getattr(builder, "retouch_size", -1) != len(scene.groups):
            builder.retouch_groups = {v["uid"]: k for k, v in scene.groups.items()}
            builder.retouch_size = len(scene.groups)
        group = builder.retouch_groups.get(uid)
        if group is None:
            scene.warn(
                "retouch_dormant", "Component is hidden or absent", component=uid, node=builder.current
            )
            return
    pose = _frame(scene, group)
    p = pose.point(local)
    cell = scene.grid.get(p)
    if cell is None or cell.group != group or generator and generator != (cell.generated or cell.node):
        scene.warn(
            "retouch_dormant",
            "The original generator no longer occupies this coordinate",
            component=uid,
            node=builder.current,
            pos=p,
            world=scene.world(p),
        )
        return
    entity = value.get("nbt")
    if cell.nbt is not None and "nbt" not in value and not value.get("discard_nbt"):
        require(
            "block" in value and value["block"].split("[", 1)[0] == cell.state.id,
            "Replacing this block entity requires nbt or discard_nbt=true",
            "invalid_entity",
            pos=p,
        )
        entity = cell.nbt
    if value.get("omit"):
        builder.check_pos(p)
        del scene.grid[p]
    else:
        builder.put(p, builder.recipe(value["block"], pose), group, "replace", entity)
