"""Java Edition NBT used by both studios. No game classes are required.

Plain integers and floats represent TAG_Int and TAG_Double. Keep the other
numeric widths and primitive arrays explicit so native Photon edits retain them.
The compact terrain loader streams its own large voxel arrays separately.
"""

from __future__ import annotations

import gzip
import io
import math
import struct
import zlib

_TAGS = (
    "end",
    "byte",
    "short",
    "int",
    "long",
    "float",
    "double",
    "byte_array",
    "string",
    "list",
    "compound",
    "int_array",
    "long_array",
)
_NUM = {1: "b", 2: "h", 3: "i", 4: "q", 5: "f", 6: "d"}
_ARRAY = {7: "b", 11: "i", 12: "q"}
_MAX_BYTES = 64 * 1024 * 1024
_MAX_ITEMS = 2_000_000
_MAX_DEPTH = 96


def typed(name, value):
    if name not in _TAGS[1:]:
        raise ValueError(f"Unknown NBT type {name!r}")
    return {"$type": name, "value": value}


def _tag(obj):
    if isinstance(obj, dict):
        if set(obj) == {"$type", "value"}:
            name = obj["$type"]
            if name not in _TAGS[1:]:
                raise ValueError("Invalid NBT type name")
            return _TAGS.index(name), obj["value"]
        return 10, obj
    code = {bool: 1, int: 3, float: 6, str: 8, list: 9}.get(type(obj))
    if not code:
        raise ValueError("Unsupported NBT value")
    return code, obj


def _utf(text):
    # DataOutput.writeUTF encodes UTF-16 code units independently, including
    # the two surrogates of a supplementary character. NUL takes two bytes.
    if not isinstance(text, str):
        raise ValueError("Expected NBT string")
    if not text.isascii():
        text = "".join(chr(u[0]) for u in struct.iter_unpack(">H", text.encode("utf-16-be")))
    return text.encode("utf8", "surrogatepass").replace(b"\0", b"\xc0\x80")


def encode(root, compress=True):
    dest = io.BytesIO()

    def put(fmt, *args):
        try:
            dest.write(struct.pack(">" + fmt, *args))
        except (struct.error, OverflowError) as error:
            raise ValueError("NBT value out of range") from error

    def string(text):
        data = _utf(text)
        put("H", len(data))
        dest.write(data)

    def payload(tag, value, depth):
        if depth > _MAX_DEPTH:
            raise ValueError("NBT nesting limit")
        if tag in _NUM:
            if tag in (5, 6) and not math.isfinite(value):
                raise ValueError("Non-finite NBT number")
            put(_NUM[tag], value)
        elif tag in _ARRAY:
            put("i", len(value))
            for item in value:
                put(_ARRAY[tag], item)
        elif tag == 8:
            string(value)
        elif tag == 9:
            child = _tag(value[0])[0] if value else 0
            put("Bi", child, len(value))
            for item in value:
                code, data = _tag(item)
                if code != child:
                    raise ValueError("Heterogeneous NBT list")
                payload(child, data, depth + 1)
        elif tag == 10:
            for name in sorted(value):
                code, data = _tag(value[name])
                put("B", code)
                string(name)
                payload(code, data, depth + 1)
            put("B", 0)
        else:
            raise ValueError("Invalid NBT type")

    if type(root) is not dict:
        raise ValueError("Expected NBT compound")
    put("BH", 10, 0)
    payload(10, root, 0)
    data = dest.getvalue()
    return gzip.compress(data, compresslevel=6, mtime=0) if compress else data


def decode(data):
    if data.startswith(b"\x1f\x8b"):
        try:
            with gzip.GzipFile(fileobj=io.BytesIO(data)) as src:
                data = src.read(_MAX_BYTES + 1)
        except (EOFError, OSError, zlib.error) as error:
            raise ValueError("Damaged NBT gzip stream") from error
    if len(data) > _MAX_BYTES:
        raise ValueError("NBT exceeds 64 MiB")
    source = io.BytesIO(data)
    remaining = _MAX_ITEMS

    def take(n):
        block = source.read(n)
        if len(block) != n:
            raise ValueError("Truncated NBT")
        return block

    def number(fmt):
        return struct.unpack(">" + fmt, take(struct.calcsize(">" + fmt)))[0]

    def string():
        raw = take(number("H")).replace(b"\xc0\x80", b"\0")
        text = raw.decode("utf8", "surrogatepass")
        return text if text.isascii() else text.encode("utf-16-be", "surrogatepass").decode("utf-16-be")

    def payload(tag, depth):
        nonlocal remaining
        remaining -= 1
        if remaining < 0 or depth > _MAX_DEPTH or not 1 <= tag <= 12:
            raise ValueError("Invalid or oversized NBT tree")
        if tag in _NUM:
            value = number(_NUM[tag])
            if tag in (5, 6) and not math.isfinite(value):
                raise ValueError("Non-finite NBT number")
            return value if tag in (3, 6) else typed(_TAGS[tag], value)
        if tag == 8:
            return string()
        if tag == 10:
            obj = {}
            while child := number("B"):
                name = string()
                if name in obj:
                    raise ValueError("Duplicate NBT key")
                obj[name] = payload(child, depth + 1)
            return obj
        child = number("B") if tag == 9 else None
        count = number("i")
        if not 0 <= count <= remaining:
            raise ValueError("Invalid NBT length")
        if tag == 9:
            if child > 12 or (count and child == 0):
                raise ValueError("Invalid NBT list element type")
            return [payload(child, depth + 1) for _ in range(count)]
        remaining -= count
        fmt = ">" + _ARRAY[tag]
        values = struct.iter_unpack(fmt, take(count * struct.calcsize(fmt)))
        return typed(_TAGS[tag], [item[0] for item in values])

    if number("B") != 10:
        raise ValueError("Expected NBT compound")
    string()  # root name
    root = payload(10, 0)
    if source.read(1):
        raise ValueError("Trailing NBT data")
    return root
