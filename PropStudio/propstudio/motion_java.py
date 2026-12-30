"""L2 code generation. Emit one resource-pack model per moving rigid body, no runtime JSON rig interpreter."""

from __future__ import annotations

from .behavior_java import coordinates, quote
from .custom_java import field
from .java import bool_code, floating, template
from .motion import _base_box


def _part(block, name, part, members):
    rig = block.rig
    clip = rig["clips"][part["clip"]]
    bones = []
    for bone in part["bones"]:
        spec = rig["bones"][bone]
        parent = part["bones"].index(spec["parent"]) if spec["parent"] in part["bones"] else -1
        frames = clip["tracks"].get(bone, [])
        ticks = ",\n                ".join(", ".join(floating(v) for v in frame) for frame in frames)
        method = "track_" + bone
        if frames:
            members.append(f"""    private static float[] {method}() {{
        return new float[]{{
                {ticks}}};
    }}""")
        keys = method + "()" if frames else "new float[0]"
        label = quote(part["models"].get(bone, ""))
        bones.append(
            f'new Rig.Bone("{bone}", {parent}, new Vec3({coordinates(spec["pivot"])}), {label}, {keys})'
        )
    body = ",\n                ".join(bones)
    smooth = bool_code(clip["curve"] == "smoothstep")
    pulse = bool_code(part["mode"] == "pulse")
    space = bool_code(part["check_space"])
    collision = "null"
    if cfg := part.get("collision"):
        collision = f"new Rig.Collision({field(cfg['property'])}, {cfg['open_from']})"
    options = ", ".join(quote(part.get(k, "")) for k in ("display", "event", "open_sound", "close_sound"))
    return f"""new Rig.Part("{name}", {clip["length"]}, {smooth}, {pulse}, {space},
                new AABB({coordinates(part["sweep"])}), {part.get("slot", -1)}, {options}, {collision},
                {body})"""


def configure(block, members, setup):
    defs = []
    for cube in next(iter(block.views.values())).model:
        if cube["bone"] is None:
            box = _base_box(cube)
            defs.append("new AABB(" + coordinates([lo for lo, hi in box] + [hi for lo, hi in box]) + ")")
    fixed = ",\n                ".join(defs)
    parts = ",\n            ".join(_part(block, k, v, members) for k, v in block.rig["parts"].items())
    intercept = bool_code(bool(block.cfg["regions"]) or block.cfg["default_action"] == "motion")
    faces = sum(p["faces"] for p in block.rig["summary"])
    layer = ("solid", "cutout_mipped", "cutout").index(block.cfg["layer"])
    setup.append(f"""rig = new Rig(new AABB[]{{
                {fixed}}}, {intercept}, {faces}, {layer},
            {parts});""")


def include_motion(pack, java, package, install, runtime, api, slots, rider, actions):
    def source(name, **opts):
        return template(name, package, pack.ns, **opts)

    install.append("        MotionClick.install(bus);")
    runtime.update(
        RIG="    Rig rig;", CLICK="        if (rig != null && rig.intercept) return InteractionResult.PASS;"
    )
    api.update(
        MOTION=source("MotionApi"),
        SOCKET="""        if (!socket.bone().isEmpty()) {
            var data = FixtureData.get(level, pos);
            if (data == null || data.motion == null) return Optional.empty();
            point = data.motion.point(socket.bone(), point, level.getGameTime(), 0);
        }""",
    )
    slots.update(
        INIT="        motion = prop.rig == null ? null : new Motion(this, prop.rig);",
        REQUIRES=" || (motion != null && motion.opened(spec.requires()))",
        CONTENT="        if (motion != null) motion.inventoryChanged();",
        LOAD="        if (motion != null) motion.load(tag);",
        SAVE="        if (motion != null) motion.save(tag);",
        MOTION=source("MotionData"),
        LOOT="""            if (spec.menu()) {
                table.fill(items(), params, 0L);
            } else if (motion != null) {
                var loot = table.getRandomItems(params);
                int i = 0;
                for (var track : motion.tracks) {
                    if (track.part.slot >= 0 && i < loot.size()) items().setItem(track.part.slot, loot.get(i++));
                }
            }""",
    )
    rider.update(
        EXIT="""            if (!prop.exitMotion.isEmpty()) {
                var data = FixtureData.get(server, anchor);
                if (data != null && data.motion != null) data.motion.trigger(server, rider, prop.exitMotion);
            }"""
    )
    actions.append("""            case "motion" -> {
                FixtureData data = FixtureData.get(level, pos);
                yield data != null && data.motion != null && data.motion.trigger(level, actor, at.part());
            }""")
    for name in ("Rig", "MotionTimers", "MotionRay", "MotionPages"):
        java[name] = source(name)
    java["MotionClick"] = source("MotionClick", PROTOCOL="1." + pack.revision[:24])
    java["Motion"] = source("Motion", PACKET="        // @prop_sync")
    models = [
        model
        for b in pack.blocks.values()
        for part in b.rig.get("parts", {}).values()
        for model in part["models"].values()
    ]
    code = "\n".join(f'        add(event, "{name}");' for name in sorted(models))
    java["MotionClient"] = source("MotionClient", MODELS=code)
