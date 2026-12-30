"""Generate native properties and constant-time lookups. No JSON parsing or shape allocation in the game loop."""

from __future__ import annotations

from .java import template
from .templates import BOOL, FULL
from .validation import require


def field(key):
    return "P_" + key.upper()


def property_code(name, values):
    ref = field(name)
    read = f"state.getValue({ref})"
    if name == "facing":
        return (
            f"static final DirectionProperty {ref} = BlockStateProperties.HORIZONTAL_FACING;",
            "Direction.SOUTH",
            read + ".get2DDataValue()",
        )
    if name == "waterlogged" or set(values) == set(BOOL):
        expr = (
            "BlockStateProperties.WATERLOGGED"
            if name == "waterlogged"
            else f'BooleanProperty.create("{name}")'
        )
        index = f"({read} ? 1 : 0)" if values[0] == "false" else f"({read} ? 0 : 1)"
        return f"static final BooleanProperty {ref} = {expr};", values[0], index
    if all(v.isdigit() for v in values) and all(
        str(int(v)) == v and int(v) == int(values[0]) + i and int(v) <= 65535 for i, v in enumerate(values)
    ):
        expr = f'IntegerProperty.create("{name}", {values[0]}, {values[-1]})'
        return f"static final IntegerProperty {ref} = {expr};", values[0], f"({read} - {values[0]})"
    kind = "Value_" + name
    entries = ", ".join(f'V{i}("{value}")' for i, value in enumerate(values))
    return (
        f"""enum {kind} implements StringRepresentable {{
        {entries};
        private final String value;
        {kind}(String value) {{ this.value = value; }}
        @Override public String getSerializedName() {{ return value; }}
        @Override public String toString() {{ return value; }}
    }}
    static final EnumProperty<{kind}> {ref} = EnumProperty.create("{name}", {kind}.class);""",
        kind + ".V0",
        read + ".ordinal()",
    )


def property_fields(block):
    members, indices, props, defaults = [], [], [], []
    stride = 1
    for key in reversed(sorted(block.domains)):
        values = block.domains[key]
        code, default, index = property_code(key, values)
        members.append("    " + code)
        indices.append(f"{stride} * {index}" if stride > 1 else index)
        props.append(field(key))
        defaults.append(f".setValue({field(key)}, {default})")
        stride *= len(values)
    if props:
        refs = ", ".join(props)
        members.append(f"""    @Override protected void createBlockStateDefinition(StateDefinition.Builder<Block, BlockState> builder) {{
        builder.add({refs});
    }}""")
    expr = "\n            + ".join(indices) or "0"
    members.append(f"""    private static int index(BlockState state) {{
        return {expr};
    }}""")
    return members, "".join(defaults)


def shape_code(block):
    shapes, refs = {}, {}
    methods, lookup = [], []
    for which in ("collision", "outline"):
        sequence = []
        for view in block.views.values():
            boxes = getattr(view, which)
            key = tuple(tuple(b) for b in boxes)
            if key not in shapes:
                if not boxes:
                    body = "Shapes.empty()"
                elif boxes == [FULL]:
                    body = "Shapes.block()"
                else:
                    args = ", ".join(str(v) for b in boxes for v in b)
                    body = f"union({args})"
                index = len(shapes)
                ref = f"shape{index}()"
                shapes[key] = index
                refs[index] = ref
                methods.append(f"    private static VoxelShape {ref} {{ return {body}; }}")
            sequence.append(shapes[key])
        label = which.upper()
        if len(set(sequence)) == 1:
            call = str(sequence[0])
        else:
            rows = ", ".join(map(str, sequence))
            lookup.append(f"    private static final int[] {label} = {{{rows}}};")
            call = f"{label}[index(state)]"
        name = "getShape" if which == "outline" else "getCollisionShape"
        lookup.append(f"""    @Override protected VoxelShape {name}(BlockState state, BlockGetter world, BlockPos pos, CollisionContext context) {{
        return SHAPES[{call}];
    }}""")
    require(sum(map(len, shapes)) <= 16384, f"{block.key}: simplify the number of distinct shape boxes")
    methods.append("    private static final VoxelShape[] SHAPES = {" + ", ".join(refs.values()) + "};")
    if block.cfg["variableLight"]:
        levels = ", ".join(str(v.light) for v in block.views.values())
        lookup.append(f"""    private static final int[] LIGHT = {{{levels}}};
    static int emission(BlockState state) {{ return LIGHT[index(state)]; }}""")
    return methods + lookup


def source(block, package):
    name = "Custom_" + block.key
    members, defaults = property_fields(block)
    members.extend(shape_code(block))
    cfg = block.cfg
    base = "StudioBlock"
    interfaces = ["SimpleWaterloggedBlock"] if cfg["waterlogged"] else []
    arguments = f"settings, Mount.{cfg['mount'].upper()}, {cfg['bounce']}"
    setup = ""
    if block.components or cfg.get("sockets"):
        from .behavior_java import behavior

        base, extra, setup = behavior(block, members, interfaces)
        arguments += ", " + extra
    implements = " implements " + ", ".join(interfaces) if interfaces else ""
    body = "\n".join(members)
    return f"""package {package};

import net.minecraft.core.BlockPos;
import net.minecraft.core.Direction;
import net.minecraft.util.StringRepresentable;
import net.minecraft.world.level.BlockGetter;
import net.minecraft.world.level.block.*;
import net.minecraft.world.level.block.state.BlockState;
import net.minecraft.world.level.block.state.StateDefinition;
import net.minecraft.world.level.block.state.properties.*;
import net.minecraft.world.phys.shapes.CollisionContext;
import net.minecraft.world.phys.shapes.Shapes;
import net.minecraft.world.phys.shapes.VoxelShape;
import net.minecraft.world.phys.Vec3;
import net.minecraft.world.phys.AABB;

final class {name} extends {base}{implements} {{
{body}

    {name}(Properties settings) {{
        super({arguments});
        registerDefaultState(stateDefinition.any(){defaults});{setup}
    }}
}}
"""


def runtime(pack, java, package, install):
    java["StudioBlock"] = template("StudioBlock", package, pack.ns)
    if any(b.components or b.cfg.get("sockets") for b in pack.blocks.values()):
        from .behavior_java import include

        include(pack, java, package, install)
    for block in pack.blocks.values():
        if block.form == "custom":
            java["Custom_" + block.key] = source(block, package)
