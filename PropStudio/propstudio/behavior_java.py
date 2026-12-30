"""Compile component definitions into conventional NeoForge subclasses and narrow host hooks."""

from __future__ import annotations

import json

from .custom_java import field
from .java import bool_code, floating, template


def quote(value):
    return json.dumps(value, ensure_ascii=False)


def coordinates(values):
    return ", ".join(map(str, values))


def matcher(when):
    return "s -> " + (
        " && ".join(
            f'{field(k)}.getName(s.getValue({field(k)})).equals("{v}")' for k, v in sorted(when.items())
        )
        or "true"
    )


def behavior(block, members, interfaces):
    props = block.components
    cfg = block.cfg
    setup = []
    if cfg["default_action"]:
        setup.append("defaultAction = " + quote(cfg["default_action"]) + ";")
    if cfg["default_part"]:
        setup.append("defaultPart = " + quote(cfg["default_part"]) + ";")
    if cfg["sockets"]:
        items = []
        for k, v in cfg["sockets"].items():
            point = coordinates(v["pos"])
            rotation = coordinates(v["rotate"])
            items.append(
                f'java.util.Map.entry("{k}", new Socket(new Vec3({point}), new Vec3({rotation}), {quote(v.get("bone", ""))}))'
            )
        setup.append(
            "sockets = java.util.Map.ofEntries(\n            " + ",\n            ".join(items) + ");"
        )
    if cfg["regions"]:
        items = []
        for r in cfg["regions"]:
            labels = ", ".join(quote(r.get(key, "")) for key in ("name", "action", "part", "bone"))
            items.append(f"new Region({labels}, new AABB({coordinates(r['box'])}), {matcher(r['when'])})")
        setup.append("regions = new Region[]{\n            " + ",\n            ".join(items) + "};")
    if sw := props.get("switch"):
        setup.append(
            f"lever = new Lever({field(sw['property'])}, {bool_code(sw['signal'])}, "
            f'{bool_code(sw["driven"])}, "{sw["on_sound"]}", "{sw["off_sound"]}");'
        )
    if cycle := props.get("cycle"):
        setup.append(f"cycle = {field(cycle['property'])};")
    if meal := props.get("consume"):
        setup.append(
            f"meal = new Meal(P_BITES, {meal['servings']}, {meal['nutrition']}, {floating(meal['saturation'])}, "
            f"{bool_code(meal['always'])}, {bool_code(meal['remove_empty'])});"
        )
    if seat := props.get("seat"):
        setup.append(f'seat = "{seat["socket"]}";')
        if "exit_motion" in seat:
            setup.append(f'exitMotion = "{seat["exit_motion"]}";')
    if inv := props.get("inventory"):
        setup.append(
            f"storage = new Storage({inv['rows']}, {bool_code(inv['mode'] == 'menu')}, "
            f"{quote(inv.get('requires', ''))}, {quote(inv.get('loot', ''))}, {quote(inv.get('title', ''))});"
        )
    if shot := props.get("projectile"):
        setup.append(f'shot = new Shot("{shot["action"]}", "{shot["part"]}", {bool_code(shot["drop"])});')
    if block.has_entity:
        interfaces.append("EntityBlock")
        members.append("""    @Override public FixtureData newBlockEntity(BlockPos pos, BlockState state) {
        return new FixtureData(pos, state);
    }""")
        if "inventory" in props and "loot" in inv:
            members.append("""    @Override public void setPlacedBy(net.minecraft.world.level.Level world, BlockPos pos, BlockState state,
            net.minecraft.world.entity.LivingEntity player, net.minecraft.world.item.ItemStack item) {
        super.setPlacedBy(world, pos, state, player, item);
        if (world instanceof net.minecraft.server.level.ServerLevel server
                && !(player instanceof net.minecraft.world.entity.player.Player p && p.isCreative())) {
            var data = FixtureData.get(server, pos);
            if (data != null) data.placed();
        }
    }""")
    if block.rig:
        from .motion_java import configure

        configure(block, members, setup)
    return "StudioFixture", quote(block.key), "".join("\n        " + line for line in setup)


SIT = """
    /** Seat a nearby NPC or player. The caller is responsible for NPC navigation. */
    public static boolean sit(LivingEntity actor, BlockPos pos) {
        if (!(actor.level() instanceof ServerLevel level)) return false;
        StudioFixture prop = get(level, pos);
        if (prop == null || prop.seat.isEmpty()) return false;
        if (actor instanceof ServerPlayer player && !StudioFixture.canUse(level, player, pos)) return false;
        return prop.perform(prop.action(level, pos, actor, "seat", "", ""));
    }"""

STORAGE = """
    /** Administrative read of ungenerated/loaded stacks. Does not roll a loot table. */
    public static Optional<ItemStack> getStack(ServerLevel level, BlockPos pos, int slot) {
        var data = FixtureData.get(level, pos);
        return data == null || !data.slot(slot) ? Optional.empty() : Optional.of(data.items().getItem(slot).copy());
    }

    /** Seed inventory from the host. Replaces this slot and disables first-open loot generation. */
    public static boolean setStack(ServerLevel level, BlockPos pos, int slot, ItemStack value) {
        var data = FixtureData.get(level, pos);
        if (data == null || !data.slot(slot) || value == null
                || (!value.isEmpty() && value.getCount() > data.items().getMaxStackSize(value))) return false;
        data.items().setItem(slot, value.copy());
        return true;
    }"""


def include(pack, java, package, install):
    seat = any("seat" in b.components for b in pack.blocks.values())
    storage = any("inventory" in b.components for b in pack.blocks.values())
    data = [b.key for b in pack.blocks.values() if b.has_entity]
    runtime = {"RIG": "", "CLICK": ""}
    api = {"STORAGE": STORAGE if storage else "", "SEAT": SIT if seat else "", "MOTION": "", "SOCKET": ""}
    slots = dict(
        INIT="",
        REQUIRES="",
        SAVE="",
        LOAD="",
        MOTION="",
        CONTENT="",
        LOOT="            table.fill(items(), params, 0L);",
    )
    rider = {"EXIT": ""}
    actions, remove = [], []
    if seat:
        install.append("        StudioSeat.install(bus);")
        actions.append(
            '            case "seat" -> actor instanceof net.minecraft.world.entity.LivingEntity rider'
            " && StudioSeat.sit(this, level, pos, rider);"
        )
        remove.append("            if (!seat.isEmpty()) StudioSeat.release(server, pos);")
    if data:
        install.append("        FixtureData.install(bus);")
        actions.append("""            case "inventory" -> {
                FixtureData data = FixtureData.get(level, pos);
                yield actor instanceof ServerPlayer user && data != null && data.open(user);
            }""")
        remove.append(
            """            if (storage != null && level.getBlockEntity(pos) instanceof FixtureData data) data.drop(server);"""
        )
    if any(b.rig for b in pack.blocks.values()):
        from .motion_java import include_motion

        include_motion(pack, java, package, install, runtime, api, slots, rider, actions)
    if seat:
        java["StudioSeat"] = template("StudioSeat", package, pack.ns, **rider)
        java["SeatClient"] = template("SeatClient", package, pack.ns)
    if data:
        blocks = ",\n".join(f'            StudioProps.block("{key}")' for key in data)
        java["FixtureData"] = template("FixtureData", package, pack.ns, BLOCKS=blocks, **slots)
    java["PropActions"] = template("PropActions", package, pack.ns, **api)
    java["StudioFixture"] = template(
        "StudioFixture", package, pack.ns, ACTIONS="\n".join(actions), REMOVE="\n".join(remove), **runtime
    )
