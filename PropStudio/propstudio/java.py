"""Generate small registration groups with no runtime source interpreter."""

from __future__ import annotations

import re
from pathlib import Path

from studio_common.java_names import valid_package

from .validation import require

HERE = Path(__file__).resolve().parent


def template(name, package, ns, *, lab=False, **variables):
    source = (HERE / ("lab" if lab else "java") / (name + ".java.in")).read_text("utf-8")
    replacements = {"PACKAGE": package, "NAMESPACE": ns, **variables}
    return re.sub("@([A-Z_]+)@", lambda m: replacements[m[1]], source)


def bool_code(value):
    return "true" if value else "false"


def floating(n):
    return f"{float(n):.9g}F"


def properties(block, custom_name):
    cfg = block.cfg
    p = [
        "BlockBehaviour.Properties.of()",
        f".mapColor(MapColor.{cfg['map_color'].upper()})",
        f".sound(SoundType.{cfg['sound'].upper()})",
        f".strength({floating(cfg['hardness'])}, {floating(cfg['resistance'])})",
    ]
    for key, name, default in (
        ("friction", "friction", 0.6),
        ("speed", "speedFactor", 1),
        ("jump", "jumpFactor", 1),
    ):
        if cfg[key] != default:
            p.append(f".{name}({floating(cfg[key])})")
    if cfg["tier"] != "any":
        p.append(".requiresCorrectToolForDrops()")
    if cfg["flammable"]:
        p.append(".ignitedByLava()")
    if block.form in ("plant", "button", "pressure_plate"):
        p.append(".noCollission()")
    elif block.form in ("custom", "door", "trapdoor") or cfg["layer"] != "solid":
        p.append(".noOcclusion()")
    if cfg.get("variableLight"):
        p.append(f".lightLevel({custom_name}::emission)")
    elif cfg["light"]:
        p.append(f".lightLevel(state -> {cfg['light']})")
    if block.has_entity or block.form in ("door", "button", "pressure_plate", "plant"):
        reaction = "BLOCK" if block.has_entity else "DESTROY"
        p.append(f".pushReaction(PushReaction.{reaction})")
    return "".join(p)


def construct(block, custom_name):
    p = properties(block, custom_name)
    cfg = block.cfg
    form = block.form
    standard = {
        "block": "Block",
        "bricks": "Block",
        "slab": "SlabBlock",
        "wall": "WallBlock",
        "fence": "FenceBlock",
        "pillar": "RotatedPillarBlock",
        "plant": "StudioPlant",
        "custom": custom_name,
    }
    if form in standard:
        return f"new {standard[form]}({p})"
    if form == "stairs":
        return f'new StairBlock(StudioProps.block("{cfg["base"]}").defaultBlockState(), {p})'
    if form == "fence_gate":
        return f"new FenceGateBlock({p}, SoundEvents.FENCE_GATE_OPEN, SoundEvents.FENCE_GATE_CLOSE)"
    base = (
        ("OAK" if cfg["manual"] else "IRON")
        if form in ("door", "trapdoor")
        else ("OAK" if cfg["wooden"] else "STONE")
    )
    sound = cfg["sound"]
    blockset = f'StudioProps.set(BlockSetType.{base}, SoundType.{sound.upper()}, "{sound}")'
    cls = {
        "door": "DoorBlock",
        "trapdoor": "TrapDoorBlock",
        "button": "ButtonBlock",
        "pressure_plate": "PressurePlateBlock",
    }[form]
    extra = f"{cfg['press_ticks']}, " if form == "button" else ""
    return f"new {cls}({blockset}, {extra}{p})"


def sources(pack, package, mode, *, lab=False, timeline=False):
    require(
        valid_package(package)
        and len(package) <= 150
        and not package.startswith(("java.", "javax.", "net.minecraft.")),
        "Expected a Java package such as dev.workshop.props",
    )
    java = {}
    install = []
    declarations = []
    forms = {b.form for b in pack.blocks.values()}
    blocks = list(pack.blocks.values())
    if "plant" in forms:
        java["StudioPlant"] = template("StudioPlant", package, pack.ns)
    if "custom" in forms:
        from .custom_java import runtime

        runtime(pack, java, package, install)
    if lab:
        from .lab import include

        include(pack, java, package, install, mode)
    if timeline or lab:
        require("Motion" in java, "The timeline requires at least one L2 mechanism")
        require(pack.ns != "gamebridge", "Choose a namespace different from GameBridge")
        java["PropTimeline"] = template("PropTimeline", package, pack.ns, lab=True, REVISION=pack.revision)
        install.append("        PropTimeline.install(bus);")
    for name in ("FixtureData", "Motion", "MotionClick", "MotionTimers"):
        if name in java:
            java[name] = re.sub(
                r"(?m)^([ \t]*)// @observe (.*)\n",
                r"\1\2" + "\n" if timeline or lab else "",
                java[name],
            )
    for pos in range(0, len(blocks), 32):
        name = "Definitions" + str(pos // 32)
        declarations.append(f"        {name}.register();")
        body = []
        for block in blocks[pos : pos + 32]:
            constructor = construct(block, "Custom_" + block.key)
            door, burns = bool_code(block.form == "door"), bool_code(block.cfg["flammable"])
            body.append(
                f'        StudioProps.add("{block.key}",\n                () -> {constructor},\n                {door}, {burns});'
            )
        lines = "\n".join(body)
        java[name] = f"""package {package};

import net.minecraft.sounds.SoundEvents;
import net.minecraft.world.level.block.*;
import net.minecraft.world.level.block.state.BlockBehaviour;
import net.minecraft.world.level.block.state.properties.BlockSetType;
import net.minecraft.world.level.material.MapColor;
import net.minecraft.world.level.material.PushReaction;

final class {name} {{
    static void register() {{
{lines}
    }}
}}
"""
    java["StudioProps"] = template(
        "StudioProps", package, pack.ns, DECLARATIONS="\n".join(declarations), INSTALL="\n".join(install)
    )
    if mode == "standalone":
        java["StudioMod"] = f"""package {package};

import net.neoforged.bus.api.IEventBus;
import net.neoforged.fml.common.Mod;

@Mod(StudioProps.ID)
public final class StudioMod {{
    public StudioMod(IEventBus bus) {{
        StudioProps.register(bus);
    }}
}}
"""
    root = "src/main/java/" + package.replace(".", "/")
    return {f"{root}/{name}.java": code.encode("utf-8") for name, code in java.items()}
