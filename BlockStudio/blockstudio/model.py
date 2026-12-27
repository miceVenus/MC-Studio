"""Bounded readers for Wavefront and static glTF 2.0 scenes. All external buffers stay local."""

from __future__ import annotations

import base64
import math
import struct
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote, urlsplit

from .common import StudioError, integer, items, loads, number, require
from .texture import Texture

LIMIT = 128 << 20
WHITE = (1.0, 1.0, 1.0)
IDENTITY = (1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1)


@dataclass
class Triangle:
    vertices: tuple
    material: str
    colors: tuple
    uvs: tuple = ()
    texture: Texture | None = None
    alpha: float = 0.0

    def sample(self, weights):
        pixel = (255, 255, 255, 255)
        if self.texture and self.uvs:
            u, v = (sum(a * b for a, b in zip(row, weights)) for row in zip(*self.uvs))
            pixel = self.texture.sample(u, v)
        if pixel[3] < 255 * self.alpha:
            return None
        return tuple(
            min(255, max(0, round(pixel[k] * sum(c[k] * w for c, w in zip(self.colors, weights)))))
            for k in range(3)
        )


def _asset(root, uri):
    if uri.startswith("data:"):
        meta, _, content = uri.partition(",")
        require(meta.endswith(";base64") and len(content) < LIMIT * 1.4, "Use a base64 data URI", "mesh")
        return base64.b64decode(content, validate=True)
    url = urlsplit(uri)
    require(
        not (url.scheme or url.netloc or url.query or url.fragment), "Expected a local relative asset", "mesh"
    )
    relative = Path(unquote(url.path))
    require(
        not relative.is_absolute() and not relative.drive, "Absolute mesh dependencies are disabled", "mesh"
    )
    file = (root / relative).resolve()
    require(
        file.is_relative_to(root) and file.is_file(),
        "Missing or non-local model dependency",
        "mesh",
        file=uri,
    )
    require(file.stat().st_size <= LIMIT, "Model asset exceeds 128 MiB", "limit")
    return file.read_bytes()


def _srgb(linear):
    return 12.92 * linear if linear <= 0.0031308 else 1.055 * linear ** (1 / 2.4) - 0.055


def _vec(vals, n):
    require(len(vals) >= n, f"Expected {n} coordinates", "mesh")
    return tuple(number(float(v)) for v in vals[:n])


def _triangulate(indices, vertices):
    """Ear clipping in the dominant projection keeps concave OBJ outlines intact."""
    require(3 <= len(indices) <= 1024, "Use faces with 3–1024 vertices", "mesh")
    if len(indices) == 3:
        yield tuple(indices)
        return
    pts = [vertices[v[0]] for v in indices]
    area = [
        sum(p[i] * q[j] - q[i] * p[j] for p, q in zip(pts, pts[1:] + pts[:1]))
        for i, j in ((1, 2), (2, 0), (0, 1))
    ]
    axis = max(range(3), key=lambda k: abs(area[k]))
    orient = 1 if area[axis] > 0 else -1
    flat = [(p[(axis + 1) % 3], p[(axis + 2) % 3]) for p in pts]

    def cross(i, j, k):
        (x, y), (a, b), (u, v) = flat[i], flat[j], flat[k]
        return orient * ((a - x) * (v - y) - (b - y) * (u - x))

    remaining = list(range(len(indices)))
    while len(remaining) > 3:
        for n, j in enumerate(remaining):
            i, k = remaining[n - 1], remaining[(n + 1) % len(remaining)]
            if cross(i, j, k) <= 1.0e-12:
                continue
            if any(
                min(cross(i, j, t), cross(j, k, t), cross(k, i, t)) >= -1e-12
                for t in remaining
                if t not in (i, j, k)
            ):
                continue
            yield indices[i], indices[j], indices[k]
            remaining.pop(n)
            break
        else:
            raise StudioError("mesh", "Degenerate or self-intersecting OBJ polygon")
    yield tuple(indices[i] for i in remaining)


def _lines(data):
    for n, line in enumerate(data.decode("utf-8-sig").splitlines(), 1):
        fields = line.partition("#")[0].strip().split()
        if fields:
            yield n, fields[0], fields[1:]


def _obj(path, raw):
    vertices, colors, uvs = [], [], []
    mats = {}
    mat = "default"
    for line, key, fields in _lines(raw):
        try:
            if key == "v":
                vertices.append(_vec(fields, 3))
                colors.append(_vec(fields[-3:], 3) if len(fields) >= 6 else WHITE)
            elif key == "vt":
                u, v = _vec(fields, 2)
                uvs.append((u, 1 - v))
            elif key == "mtllib":
                name = " ".join(fields)
                lib = _asset(path.parent, name)
                current = {}
                for _, kind, tokens in _lines(lib):
                    if kind == "newmtl":
                        current = mats.setdefault(" ".join(tokens), {})
                    elif kind == "Kd":
                        current["color"] = _vec(tokens, 3)
                    elif kind == "map_Kd":
                        tex = (Path(name).parent / " ".join(tokens)).as_posix()
                        current["texture"] = Texture(_asset(path.parent, tex))
            elif key == "usemtl":
                mat = " ".join(fields)
            elif key == "f":

                def index(v, seq):
                    i = int(v)
                    return integer(i - 1 if i > 0 else len(seq) + i, 0, len(seq) - 1)

                refs = []
                for token in fields:
                    parts = token.split("/")
                    vi = index(parts[0], vertices)
                    ti = index(parts[1], uvs) if len(parts) > 1 and parts[1] else None
                    refs.append((vi, ti))
                material = mats.get(mat, {})
                base = material.get("color", WHITE)
                for tri in _triangulate(refs, vertices):
                    coords = tuple(uvs[t] for _, t in tri) if all(t is not None for _, t in tri) else ()
                    ink = tuple(tuple(a * b for a, b in zip(base, colors[i])) for i, _ in tri)
                    yield Triangle(
                        tuple(vertices[i] for i, _ in tri), mat, ink, coords, material.get("texture"), 0.1
                    )
        except StudioError as exc:
            exc.at = exc.at or f"{path.name}:{line}"
            raise
        except (IndexError, ValueError) as exc:
            raise StudioError("mesh", str(exc), at=f"{path.name}:{line}") from exc


def _mul(a, b):
    return tuple(sum(a[k * 4 + i] * b[j * 4 + k] for k in range(4)) for j in range(4) for i in range(4))


def _transform(matrix, p):
    return tuple(sum(matrix[j * 4 + i] * q for j, q in enumerate((*p, 1))) for i in range(3))


def _matrix(node):
    if "matrix" in node:
        return _vec(node["matrix"], 16)
    a, b, c = _vec(node.get("translation", [0, 0, 0]), 3)
    x, y, z, w = _vec(node.get("rotation", [0, 0, 0, 1]), 4)
    length = math.hypot(x, y, z, w)
    require(length > 1.0e-10, "Degenerate glTF rotation", "mesh")
    x, y, z, w = (v / length for v in (x, y, z, w))
    sx, sy, sz = _vec(node.get("scale", WHITE), 3)
    return (
        (1 - 2 * (y * y + z * z)) * sx,
        2 * (x * y + z * w) * sx,
        2 * (x * z - y * w) * sx,
        0,
        2 * (x * y - z * w) * sy,
        (1 - 2 * (x * x + z * z)) * sy,
        2 * (y * z + x * w) * sy,
        0,
        2 * (x * z + y * w) * sz,
        2 * (y * z - x * w) * sz,
        (1 - 2 * (x * x + y * y)) * sz,
        0,
        a,
        b,
        c,
        1,
    )


def _glb(blob):
    magic, version, size = struct.unpack_from("<4sII", blob)
    require(magic == b"glTF" and version == 2 and size == len(blob), "Invalid GLB 2 header", "mesh")
    i = 12
    chunks = {}
    while i < size:
        length, kind = struct.unpack_from("<I4s", blob, i)
        i += 8
        require(length % 4 == 0 and i + length <= size, "Invalid GLB chunk", "mesh")
        chunks[kind] = blob[i : i + length]
        i += length
    return loads(chunks[b"JSON"].decode("utf8")), chunks.get(b"BIN\0", b"")


def _gltf(path, raw):
    doc, binary = _glb(raw) if path.suffix.lower() == ".glb" else (loads(raw.decode("utf-8-sig")), b"")
    require(doc["asset"]["version"] == "2.0", "Expected glTF 2.0", "mesh")
    require(
        not doc.get("extensionsRequired"),
        "Export uncompressed glTF with standard materials",
        "mesh",
        extensions=doc.get("extensionsRequired"),
    )
    root = path.parent
    buffers = []
    size = 0
    for buf in items(doc["buffers"]):
        blob = _asset(root, buf["uri"]) if "uri" in buf else binary
        size += len(blob)
        require(
            integer(buf["byteLength"], 0) <= len(blob) and size <= LIMIT, "Invalid glTF buffer length", "mesh"
        )
        buffers.append(blob)
    textures = {}

    def row(key, index):
        values = doc[key]
        return values[integer(index, 0, len(values) - 1)]

    def view(index):
        info = row("bufferViews", index)
        blob = buffers[integer(info["buffer"], 0, len(buffers) - 1)]
        offset = integer(info.get("byteOffset", 0), 0)
        size = integer(info["byteLength"], 0)
        require(offset + size <= len(blob), "Invalid bufferView", "mesh")
        return memoryview(blob)[offset : offset + size], info.get("byteStride")

    def read(spec, count, kind, width):
        fmt = {5120: "b", 5121: "B", 5122: "h", 5123: "H", 5125: "I", 5126: "f"}[kind]
        unpacker = struct.Struct("<" + fmt * width)
        if "bufferView" not in spec:
            return [(0,) * width] * count
        data, stride = view(spec["bufferView"])
        stride = integer(stride if stride is not None else unpacker.size, unpacker.size, 252)
        start = integer(spec.get("byteOffset", 0), 0)
        require(
            start + (count - 1) * stride + unpacker.size <= len(data), "Accessor exceeds buffer view", "mesh"
        )
        return [unpacker.unpack_from(data, start + i * stride) for i in range(count)]

    def accessor(index, types):
        spec = row("accessors", index)
        count = integer(spec["count"], 1, 3_000_000)
        require(spec["type"] in types, "Unexpected glTF accessor type", "mesh")
        width = {"VEC2": 2, "VEC3": 3, "VEC4": 4, "SCALAR": 1}[spec["type"]]
        kind = spec["componentType"]
        data = read(spec, count, kind, width)
        if "sparse" in spec:
            sp = spec["sparse"]
            n = integer(sp["count"], 1, count)
            ids = read(sp["indices"], n, sp["indices"]["componentType"], 1)
            values = read(sp["values"], n, kind, width)
            for id, value in zip(ids, values):
                data[integer(id[0], 0, count - 1)] = value
        if spec.get("normalized") and kind != 5126:
            bound = {5120: 127, 5121: 255, 5122: 32767, 5123: 65535, 5125: 4294967295}[kind]
            data = [tuple(max(-1, v / bound) for v in t) for t in data]
        return data

    def texture(info):
        index = row("textures", info["index"])["source"]
        if index not in textures:
            obj = row("images", index)
            data = _asset(root, obj["uri"]) if "uri" in obj else bytes(view(obj["bufferView"])[0])
            textures[index] = Texture(data)
        return textures[index]

    def mesh(index, matrix):
        mesh = row("meshes", index)
        for primitive in mesh["primitives"]:
            mode = primitive.get("mode", 4)
            require(mode in (4, 5, 6), "Only glTF triangle primitives are supported", "mesh")
            attributes = primitive["attributes"]
            coords = [_transform(matrix, _vec(v, 3)) for v in accessor(attributes["POSITION"], ("VEC3",))]
            order = (
                [integer(i[0], 0, len(coords) - 1) for i in accessor(primitive["indices"], ("SCALAR",))]
                if "indices" in primitive
                else list(range(len(coords)))
            )
            mat = row("materials", primitive["material"]) if "material" in primitive else {}
            name = mat.get("name", f"material_{primitive.get('material', 'default')}")
            pbr = mat.get("pbrMetallicRoughness", {})
            base = _vec(pbr.get("baseColorFactor", (1, 1, 1, 1)), 4)
            colors = (
                accessor(attributes["COLOR_0"], ("VEC3", "VEC4"))
                if "COLOR_0" in attributes
                else [WHITE] * len(coords)
            )
            uv = None
            tex = None
            if "baseColorTexture" in pbr:
                slot = pbr["baseColorTexture"]
                tex = texture(slot)
                uv = accessor(attributes["TEXCOORD_" + str(slot.get("texCoord", 0))], ("VEC2",))
            alpha = mat.get("alphaMode", "OPAQUE")
            minimum = (
                number(mat.get("alphaCutoff", 0.5)) if alpha == "MASK" else 0.08 if alpha == "BLEND" else 0
            )
            if base[3] < minimum:
                continue
            if mode == 4:
                require(len(order) % 3 == 0, "Incomplete triangle list", "mesh")
            for k in range(0, len(order) - 2, 3 if mode == 4 else 1):
                tri = order[k : k + 3]
                if mode == 5 and k % 2:
                    tri[0], tri[1] = tri[1], tri[0]
                elif mode == 6:
                    tri[0] = order[0]
                ink = tuple(tuple(_srgb(number(colors[i][a]) * base[a]) for a in range(3)) for i in tri)
                uvs = tuple(uv[i] for i in tri) if uv else ()
                yield Triangle(
                    tuple(coords[i] for i in tri), name, ink, uvs, tex, minimum / max(1e-8, base[3])
                )

    nodes = doc.get("nodes", [])

    def visit(i, parent, stack):
        require(len(stack) < 64 and i not in stack, "Cyclic glTF node graph", "mesh")
        node = row("nodes", i)
        matrix = _mul(parent, _matrix(node))
        if "mesh" in node:
            yield from mesh(node["mesh"], matrix)
        for child in node.get("children", []):
            yield from visit(child, matrix, (*stack, i))

    if nodes:
        if doc.get("scenes"):
            roots = row("scenes", doc.get("scene", 0)).get("nodes", [])
        else:
            linked = {j for node in nodes for j in node.get("children", [])}
            roots = [i for i in range(len(nodes)) if i not in linked]
        for index in roots:
            yield from visit(index, IDENTITY, ())
    else:
        for i in range(len(doc.get("meshes", []))):
            yield from mesh(i, IDENTITY)


def triangles(path):
    file = Path(path).resolve()
    require(file.suffix.lower() in (".obj", ".glb", ".gltf"), "Use OBJ, glTF or GLB", "mesh")
    require(file.stat().st_size <= LIMIT, "Model file exceeds 128 MiB", "limit")
    raw = file.read_bytes()
    try:
        seq = _obj(file, raw) if file.suffix.lower() == ".obj" else _gltf(file, raw)
        result = []
        for face in seq:
            require(len(result) < 500000, "More than 500,000 triangles", "limit")
            result.append(face)
        require(result, "Empty mesh", "mesh")
        return result
    except StudioError:
        raise
    except (IndexError, KeyError, struct.error, ValueError, ArithmeticError) as exc:
        raise StudioError("mesh", f"Invalid model: {exc}", file=file.name) from exc
