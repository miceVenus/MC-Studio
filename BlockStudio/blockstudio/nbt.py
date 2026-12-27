"""Java Edition NBT with JSON-safe typed values and Java modified UTF-8.

Strings, ints, doubles, lists and compounds use normal JSON. Booleans write
TAG_Byte. For other types use {"$type":"short","value":7}, etc. Typed empty
lists may additionally specify an "element". No SNBT or pickle evaluation.
"""

from __future__ import annotations

import gzip
import io
import math
import struct
import zlib

from .common import StudioError, integer, items, keys, number, require

TYPES = (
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
NUMERIC = {1: ">b", 2: ">h", 3: ">i", 4: ">q", 5: ">f", 6: ">d"}
ARRAYS = {7: 1, 11: 3, 12: 4}
MAX_BYTES = 128 * 1024 * 1024
MAX_ITEMS = 8_388_608


def typed(name, value):
    return {"$type": name, "value": value}


def _utf(data: str) -> bytes:
    require(isinstance(data, str), "NBT string must be text", "nbt")
    if not data.isascii() and any(ord(c) > 0xFFFF for c in data):
        # DataOutput.writeUTF emits each UTF-16 code unit separately.
        data = data.encode("utf-16-be", "surrogatepass")
        data = "".join(chr(pair[0]) for pair in struct.iter_unpack(">H", data))
    raw = data.encode("utf-8", "surrogatepass").replace(b"\0", b"\xc0\x80")
    require(len(raw) <= 65535, "NBT string exceeds 65535 modified UTF-8 bytes", "nbt")
    return struct.pack(">H", len(raw)) + raw


def _name(tag):
    require(isinstance(tag, str) and tag in TYPES, f"Unknown NBT type {tag!r}", "nbt")
    return TYPES.index(tag)


def _type(v):
    if isinstance(v, dict):
        if "$type" in v:
            keys(v, "$type value element" if v["$type"] == "list" else "$type value", "$type value")
            tag = _name(v["$type"])
            require(tag > 0, "TAG_End cannot be a value", "nbt")
            return tag, v["value"]
        return 10, v
    tag = {bool: 1, int: 3, float: 6, str: 8, list: 9, tuple: 9}.get(type(v))
    require(tag is not None, f"Unsupported NBT value {v!r}", "nbt")
    return tag, int(v) if type(v) is bool else v


def _numeric(tag, value):
    if tag < 5:
        require(type(value) is int, f"Expected integer {TYPES[tag]}", "nbt")
    else:
        number(value)
    try:
        return struct.pack(NUMERIC[tag], value)
    except (OverflowError, struct.error) as exc:
        raise StudioError("nbt", f"Out of range for {TYPES[tag]}: {value}") from exc


def _write(out, raw, depth=0):
    require(depth < 96, "NBT nesting limit", "nbt")
    tag, value = _type(raw)
    if tag in NUMERIC:
        out.write(_numeric(tag, value))
    elif tag == 8:
        out.write(_utf(value))
    elif tag == 10:
        require(isinstance(value, dict), "Compound payload must be an object", "nbt")
        for key in sorted(value):
            v = value[key]
            out.write(bytes((_type(v)[0],)))
            out.write(_utf(key))
            _write(out, v, depth + 1)
        out.write(b"\0")
    elif tag == 7 and isinstance(value, (bytes, bytearray)):
        out.write(struct.pack(">i", integer(len(value), 0, MAX_BYTES)))
        out.write(value)
    else:
        items(value, TYPES[tag])
        count = integer(len(value), 0, MAX_ITEMS)
        if tag == 9:
            element = _type(value[0])[0] if count else 0
            if isinstance(raw, dict) and "element" in raw:
                element = _name(raw["element"])
            out.write(struct.pack(">bi", element, count))
            for entry in value:
                require(_type(entry)[0] == element, "NBT lists must be homogeneous", "nbt")
                _write(out, entry, depth + 1)
        else:
            out.write(struct.pack(">i", count))
            for entry in value:
                out.write(_numeric(ARRAYS[tag], entry))


def encode(root: dict, *, compress=True) -> bytes:
    require(_type(root)[0] == 10, "NBT root must be a compound", "nbt")
    out = io.BytesIO()
    out.write(b"\x0a\0\0")
    _write(out, root)
    require(out.tell() <= MAX_BYTES, "Structure exceeds NBT size limit", "nbt")
    if not compress:
        return out.getvalue()
    # Z_FIXED is unnecessary; mtime & OS byte are normalized across platforms.
    data = gzip.compress(out.getvalue(), compresslevel=6, mtime=0)
    return data[:9] + b"\xff" + data[10:]


class _Reader:
    def __init__(self, data, *, raw_bytes=False):
        self.raw_bytes = raw_bytes
        self.input = io.BytesIO(data)
        self.budget = MAX_ITEMS * 3

    def read(self, n):
        data = self.input.read(n)
        require(len(data) == n, "Truncated NBT", "nbt")
        return data

    def num(self, fmt):
        return struct.unpack(fmt, self.read(struct.calcsize(fmt)))[0]

    def string(self):
        data = self.read(self.num(">H")).replace(b"\xc0\x80", b"\0")
        value = data.decode("utf-8", "surrogatepass")
        if not value.isascii():
            value = value.encode("utf-16-be", "surrogatepass").decode("utf-16-be")
        return value

    def payload(self, tag, depth=0):
        self.budget -= 1
        require(self.budget >= 0 and depth < 96, "NBT nesting or entry limit exceeded", "nbt")
        require(0 < tag < len(TYPES), f"Invalid NBT tag {tag}", "nbt")
        if tag in NUMERIC:
            value = self.num(NUMERIC[tag])
            if tag in (5, 6):
                require(math.isfinite(value), "Non-finite NBT number", "nbt")
            return value if tag in (3, 6) else typed(TYPES[tag], value)
        if tag == 8:
            return self.string()
        if tag == 10:
            value = {}
            while t := self.num(">B"):
                key = self.string()
                require(key not in value, f"Duplicate NBT key {key}", "nbt")
                value[key] = self.payload(t, depth + 1)
            return value if "$type" not in value else typed("compound", value)
        element = self.num(">B") if tag == 9 else ARRAYS[tag]
        count = self.num(">i")
        if tag == 7 and self.raw_bytes:
            # A volume is one immutable byte buffer. Its byte budget is the bounded NBT input,
            # independent from the budget for decoded Python objects.
            require(0 <= count <= MAX_BYTES, "Invalid NBT byte array length", "nbt")
            return typed("byte_array", self.read(count))
        require(
            0 <= count <= MAX_ITEMS and 0 <= element < len(TYPES) and (element or not count),
            "Invalid NBT array length or element type",
            "nbt",
        )
        if tag == 9:
            if not count and element:
                return {**typed("list", []), "element": TYPES[element]}
            return [self.payload(element, depth + 1) for _ in range(count)]
        self.budget -= count
        fmt = NUMERIC[element]
        vals = [item[0] for item in struct.iter_unpack(fmt, self.read(count * struct.calcsize(fmt)))]
        return typed(TYPES[tag], vals)


def decode(data: bytes, *, raw_bytes=False) -> dict:
    """Read Java NBT. Opt in to raw byte arrays for large packed voxel volumes."""
    try:
        if data.startswith(b"\x1f\x8b"):
            with gzip.GzipFile(fileobj=io.BytesIO(data)) as source:
                data = source.read(MAX_BYTES + 1)
        require(len(data) <= MAX_BYTES, "NBT exceeds 128 MiB", "nbt")
        reader = _Reader(data, raw_bytes=raw_bytes)
        require(reader.num(">B") == 10, "Expected a Java NBT compound", "nbt")
        reader.string()
        result = reader.payload(10)
        require(not reader.input.read(1), "Trailing NBT data", "nbt")
        return result
    except (EOFError, UnicodeError, gzip.BadGzipFile, zlib.error, struct.error) as exc:
        raise StudioError("nbt", f"Corrupt NBT: {exc}") from exc
