"""Conservative extraction of constant ModelPart layer builders from local Java sources and classes.

The source parser interprets a small expression grammar. For .class, the JDK disassembler
produces a listing. No class loading, reflection, compiling, callbacks or game invocation.
"""

from __future__ import annotations

import ast
import copy
import math
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from .assets import slug
from .gecko import box_faces, numeric
from .schema import require


@dataclass
class Layer:
    nodes: list = field(default_factory=list)
    size: tuple | None = None


@dataclass
class Node:
    layer: Layer
    parent: object = None
    name: str | None = None
    cubes: list = field(default_factory=list)
    pose: tuple = (0.0, 0.0, 0.0, 0.0, 0.0, 0.0)


@dataclass
class Cubes:
    u: float = 0
    v: float = 0
    mirror: bool = False
    boxes: list = field(default_factory=list)


@dataclass
class Growth:
    xyz: tuple = (0.0, 0.0, 0.0)


CONSTANTS = {
    "PartPose.ZERO": (0.0,) * 6,
    "CubeDeformation.NONE": Growth(),
    "Math.PI": math.pi,
    "Mth.PI": math.pi,
    "Mth.HALF_PI": math.pi / 2,
    "Mth.TWO_PI": math.tau,
    "Mth.DEG_TO_RAD": math.pi / 180,
    "true": True,
    "false": False,
}
ARITH = {
    ast.Add: lambda a, b: a + b,
    ast.Sub: lambda a, b: a - b,
    ast.Div: lambda a, b: a / b,
    ast.Mult: lambda a, b: a * b,
}


class Builder:
    def __init__(self, notes):
        self.layers = []
        self.values = {}
        self.notes = notes

    def call(self, owner, method, args):
        if isinstance(owner, str):
            owner = owner.rsplit(".", 1)[-1]
        if method == "<init>":
            if owner == "MeshDefinition":
                item = Layer()
                self.layers.append(item)
                return item
            if owner == "CubeDeformation":
                require(len(args) in (1, 3), "Unknown cube deformation")
                return Growth(tuple(map(numeric, args if len(args) == 3 else args * 3)))
            raise ValueError(f"Unknown constructor {owner}")
        if owner == "LayerDefinition" and method == "create":
            layer, w, h = args
            require(isinstance(layer, Layer), "Layer mesh was not resolved")
            layer.size = (int(w), int(h))
            return layer
        if isinstance(owner, Layer) and method == "getRoot":
            return Node(owner)
        if owner == "CubeListBuilder" and method == "create":
            return Cubes()
        if owner == "PartPose" and method in ("offset", "rotation", "offsetAndRotation"):
            coords = tuple(map(numeric, args))
            if method == "offset":
                coords = coords + (0.0,) * 3
            if method == "rotation":
                coords = (0.0,) * 3 + coords
            require(len(coords) == 6, "Unsupported PartPose")
            return coords
        if isinstance(owner, Growth) and method == "extend":
            ext = self.call("CubeDeformation", "<init>", args)
            return Growth(tuple(a + b for a, b in zip(owner.xyz, ext.xyz, strict=True)))
        if isinstance(owner, Cubes):
            if method == "texOffs":
                owner.u, owner.v = map(numeric, args)
            elif method == "mirror":
                require(not args or type(args[0]) in (bool, int), "Dynamic mirror flag")
                owner.mirror = bool(args[0]) if args else True
            elif method == "addBox":
                u, v = owner.u, owner.v
                named = isinstance(args[0], str)
                if named:
                    args = args[1:]
                x, y, z, w, h, d = map(numeric, args[:6])
                opts = args[6:]
                growth = opts.pop(0).xyz if opts and isinstance(opts[0], Growth) else (0, 0, 0)
                mirror = owner.mirror
                if len(opts) == 1 and type(opts[0]) in (bool, int):
                    mirror = bool(opts[0])
                elif named and len(opts) == 2:
                    u, v = map(numeric, opts)
                elif opts and opts != [1.0, 1.0]:
                    raise ValueError("Custom cube UV scale or directions")
                require(min(w, h, d) >= 0 and sum(n > 0 for n in (w, h, d)) >= 2, "Degenerate cube")
                center = [x + w / 2, -y - h / 2, -z - d / 2]
                size = [v + 2 * g for v, g in zip((w, h, d), growth, strict=True)]
                owner.boxes.append(
                    {
                        "center": center,
                        "size": size,
                        "material": "native",
                        "mapping": {"skin": "native", "faces": box_faces([u, v], [w, h, d], mirror)},
                    }
                )
            else:
                raise ValueError(f"Unknown builder call {method}")
            return owner
        if isinstance(owner, Node) and method == "addOrReplaceChild":
            name, boxes, pose = args
            require(
                isinstance(name, str) and name and isinstance(boxes, Cubes) and isinstance(pose, tuple),
                "Unresolved child parameters",
            )
            require(
                not any(n.parent is owner and n.name == name for n in owner.layer.nodes),
                "Overlapping part names in a single layer",
            )
            part = Node(owner.layer, owner, name, copy.deepcopy(boxes.boxes), pose)
            owner.layer.nodes.append(part)
            return part
        if isinstance(owner, Node) and method == "getChild":
            for part in owner.layer.nodes:
                if part.parent is owner and part.name == args[0]:
                    return part
        if owner in ("Math", "StrictMath") and method == "toRadians":
            return math.radians(numeric(args[0]))
        raise ValueError("Unsupported builder call " + method)

    def expression(self, n):
        if isinstance(n, ast.Constant) and type(n.value) in (int, float, str, bool):
            return n.value
        if isinstance(n, ast.Name):
            if n.id in self.values:
                return self.values[n.id]
            if n.id in CONSTANTS:
                return CONSTANTS[n.id]
            if n.id in ("LayerDefinition", "CubeListBuilder", "PartPose", "Math", "Mth", "StrictMath"):
                return n.id
            raise ValueError("Nonconstant value " + n.id)
        if isinstance(n, ast.Attribute):
            key = ".".join(ast.unparse(n).split(".")[-2:])
            if key in CONSTANTS:
                return CONSTANTS[key]
            raise ValueError("Nonconstant field " + key)
        if isinstance(n, ast.UnaryOp):
            value = numeric(self.expression(n.operand))
            if isinstance(n.op, ast.USub):
                return -value
            if isinstance(n.op, ast.UAdd):
                return value
        if isinstance(n, ast.BinOp) and type(n.op) in ARITH:
            return ARITH[type(n.op)](numeric(self.expression(n.left)), numeric(self.expression(n.right)))
        if isinstance(n, ast.Call):
            require(not n.keywords, "Unsupported arguments")
            if isinstance(n.func, ast.Name):
                return self.call(n.func.id, "<init>", [self.expression(i) for i in n.args])
            if isinstance(n.func, ast.Attribute):
                owner = self.expression(n.func.value)
                return self.call(owner, n.func.attr, [self.expression(i) for i in n.args])
        raise ValueError("Unsupported static expression")

    def source(self, code):
        # Accept literals and builder expressions only. Comments and Java numeric suffixes
        # are removed outside of string literals. Never eval source or execute methods.
        token = re.compile(r'"(?:\\.|[^"\\])*"|//[^\r\n]*|/\*.*?\*/', re.DOTALL)
        code = token.sub(lambda m: m[0] if m[0].startswith('"') else " ", code)
        if re.search(r"\b(if|for|while|switch)\s*\(", code):
            self.notes.append("Control flow in Java is not evaluated. Check static parts manually")
        statements = re.split(r"[;{}]", code)
        require(len(statements) <= 50000, "Java input is too complex")
        for i, row in enumerate(statements):
            row = row.strip()
            if not row:
                continue
            lhs = None
            if "=" in row:
                last, value = row.split("=", 1)
                lhs = last.split()[-1] if last.split() else None
                if not lhs or not lhs.isidentifier():
                    continue
                row = value
            else:
                row = row.removeprefix("return ")
            if not lhs and not any(
                k in row for k in ("addOrReplaceChild", "LayerDefinition", "addBox", "texOffs", "mirror(")
            ):
                continue

            def clean(m):
                part = m[0]
                if part.startswith('"'):
                    return part
                part = re.sub(r"(?<=[0-9.])[dDfF]\b", "", part)
                part = re.sub(r"\bnew\s+|\((?:float|int|double)\)\s*", "", part)
                part = re.sub(
                    r"\b(?:[a-z_]\w*\.)+(?=MeshDefinition|CubeListBuilder|CubeDeformation|PartPose|LayerDefinition)",
                    "",
                    part,
                )
                return part

            row = re.sub(r'"(?:\\.|[^"\\])*"|[^"]+', clean, row).strip()
            try:
                expression = ast.parse("(" + row + ")", mode="eval").body
                result = self.expression(expression)
                if lhs:
                    self.values[lhs] = result
            except (
                ValueError,
                IndexError,
                TypeError,
                OverflowError,
                ZeroDivisionError,
                SyntaxError,
                RecursionError,
            ) as exc:
                if lhs:
                    self.values.pop(lhs, None)
                if any(k in row for k in ("addOrReplaceChild", "addBox", "LayerDefinition")):
                    self.notes.append(f"Java statement {i + 1} skipped ({str(exc)[:160]})")

    def result(self, png_size):
        layers = [layer for layer in self.layers if any(n.cubes for n in layer.nodes)]
        require(
            layers,
            "No constant cube layer was found. Supply a model source or a GeckoLib JSON. "
            + "; ".join(self.notes[:3]),
        )
        require(len(layers) == 1, "Multiple layer factories. Select a single factory with --method")
        model = layers[0]
        if not model.size:
            self.notes.append("Missing LayerDefinition dimensions, using PNG size")
        names = {}
        parts = []
        known = {}
        for part in model.nodes:
            label = part.name
            if label in names:
                label = part.parent.name + "_" + label
            require(label not in names, "Repeated part path")
            key = names[label] = slug(label, names.values())
            parent = known.get(id(part.parent))
            known[id(part)] = key
            x, y, z, rx, ry, rz = part.pose
            parts.append(
                {
                    "name": key,
                    "parent": parent,
                    "pivot": [x, (0 if parent else 24) - y, -z],
                    "rotate": [round(math.degrees(v), 7) for v in (rx, -ry, -rz)],
                    "boxes": part.cubes,
                }
            )
        self.notes.append("Only static Java geometry extracted. setupAnim and renderer code remain external")
        return parts, names, {}, model.size or png_size, ""


def disassemble(body):
    require(
        body.startswith(b"\xca\xfe\xba\xbe") and len(body) <= 2 * 1024 * 1024, "Expected a small .class file"
    )
    candidates = [
        Path(root) / "bin" / ("javap.exe" if os.name == "nt" else "javap")
        for root in [
            os.getenv("JDK21_HOME"),
            os.getenv("JAVA_HOME"),
        ]
        if root
    ]
    tool = next((str(p) for p in candidates if p.is_file()), shutil.which("javap"))
    require(tool, "javap not found. Set JDK21_HOME or supply a .java file")
    with tempfile.TemporaryDirectory(prefix="studio-layer-") as work:
        sample = Path(work) / "StaticLayer.class"
        sample.write_bytes(body)
        env = {
            k: v
            for k, v in os.environ.items()
            if k.upper() not in ("JAVA_TOOL_OPTIONS", "JDK_JAVA_OPTIONS", "_JAVA_OPTIONS", "CLASSPATH")
        }
        result = subprocess.run(
            [
                tool,
                "-J-Duser.language=en",
                "-J-Dfile.encoding=UTF-8",
                "-J-Xmx128m",
                "-classpath",
                work,
                "-c",
                "-p",
                str(sample),
            ],
            cwd=work,
            check=False,
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=15,
        )
        require(result.returncode == 0, "JDK could not read the compiled model")
        return result.stdout.decode("utf8", errors="replace")


@dataclass
class Alloc:
    name: str
    item: object = None


def interpret(builder, listing):
    """A straight-line stack simulation for a single static layer factory."""
    stack = []
    locals_ = {}

    def unwrap(v):
        if isinstance(v, Alloc):
            require(v.item is not None, "Uninitialized object")
            return v.item
        return v

    def pop():
        return unwrap(stack.pop())

    for line in listing.splitlines():
        instr = re.match(r"^\s*(\d+):\s+(\w+)\s*(.*)$", line)
        if not instr:
            continue
        pc, op, rest = instr.groups()
        arg, _, note = rest.partition("//")
        arg = arg.strip()
        note = note.strip()
        if op in ("return", "areturn"):
            break
        if op == "nop":
            continue
        if op == "dup":
            stack.append(stack[-1])
            continue
        if op == "pop":
            pop()
            continue
        if op == "new":
            stack.append(Alloc(note.rsplit("/", 1)[-1].removeprefix("class ")))
            continue
        if op in ("bipush", "sipush"):
            stack.append(int(arg))
            continue
        if re.fullmatch(r"[ifdl]const_(?:m1|\d+)", op):
            stack.append(int(op.split("_")[-1].replace("m", "-")))
            continue
        if op in ("ldc", "ldc_w", "ldc2_w"):
            type_, _, value = note.partition(" ")
            if type_ == "String":
                stack.append(value)
            elif type_ in ("float", "int", "double", "long"):
                stack.append(float(value.rstrip("fdlL")))
            else:
                raise ValueError("Nonconstant field at " + pc)
            continue
        if re.fullmatch(r"[aifdl](?:load|store)(?:_\d+)?", op):
            idx = int(op.split("_")[1] if "_" in op else arg)
            if "load" in op:
                require(idx in locals_, "Model depends on arguments or fields")
                stack.append(locals_[idx])
            else:
                locals_[idx] = stack.pop()
            continue
        if re.fullmatch(r"[ifdl]2[ifdl]", op):
            val = pop()
            stack.append(int(val) if op[-1] in "il" else float(val))
            continue
        if re.fullmatch(r"[ifdl]neg", op):
            stack.append(-numeric(pop()))
            continue
        if re.fullmatch(r"[ifdl](add|sub|mul|div)", op):
            right = numeric(pop())
            left = numeric(pop())
            stack.append(
                ARITH[{"add": ast.Add, "sub": ast.Sub, "mul": ast.Mult, "div": ast.Div}[op[1:]]](left, right)
            )
            continue
        if op == "getstatic":
            field_name = note.split(":")[0].rsplit("/", 1)[-1].removeprefix("Field ")
            require(field_name in CONSTANTS, "Unknown static field " + field_name)
            stack.append(CONSTANTS[field_name])
            continue
        if op in ("invokespecial", "invokevirtual", "invokestatic", "invokeinterface"):
            method, descriptor = note.split(" ", 1)[-1].split(":", 1)
            owner, sep, name = method.rpartition(".")
            require(sep, "Calls to custom model methods need a manual adapter")
            name = name.strip('"')
            owner = owner.split("/")[-1]
            params, returns = descriptor.split(")")
            arity = len(re.findall(r"\[*(?:L[^;]+;|[ZBCSIJFD])", params))
            args = [pop() for _ in range(arity)][::-1]
            if name == "<init>":
                allocated = stack.pop()
                require(isinstance(allocated, Alloc) and allocated.name == owner, "Unknown constructor")
                allocated.item = builder.call(owner, name, args)
            else:
                value = builder.call(owner if op == "invokestatic" else pop(), name, args)
                if returns != "V":
                    stack.append(value)
            continue
        raise ValueError(
            f"Cannot resolve bytecode {op} at {pc}. This adapter needs a static, straight-line layer"
        )


def extract(body, compiled, notes, size, method=None):
    builder = Builder(notes)
    if method:
        require(re.fullmatch(r"[A-Za-z_$][A-Za-z0-9_$]*", method), "Invalid method name")
    if compiled:
        listing = disassemble(body)
        # Select only methods that construct a mesh. Never execute bytecode from the class.
        sections = re.split(r"(?m)(?=^  \S[^\r\n]*\([^\r\n]*\)[^\r\n]*;\s*$)", listing)
        sections = [
            s
            for s in sections
            if "MeshDefinition" in s
            and "addOrReplaceChild" in s
            and (not method or re.search(r"\b" + re.escape(method) + r"\(", s.splitlines()[0]))
        ]
        require(len(sections) == 1, "Select a single static MeshDefinition factory with --method")
        interpret(builder, sections[0])
    else:
        text = body.decode("utf-8-sig")
        if method:
            start = re.search(r"\b" + re.escape(method) + r"\s*\([^;{}]*?\)\s*\{", text)
            require(start, "Method not found")
            depth = 1
            for i in range(start.end(), len(text)):
                if text[i] == "{":
                    depth += 1
                if text[i] == "}":
                    depth -= 1
                if not depth:
                    break
            text = text[start.end() : i]
        builder.source(text)
    return builder.result(size)
