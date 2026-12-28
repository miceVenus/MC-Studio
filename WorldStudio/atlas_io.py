"""Bounded, independent ZXY uint16 frames. NFM uses big endian, author RAW uses little endian."""

import io
import struct
import sys
import zlib
from array import array

from studio_common.project import MB, StudioError

from .fixed import check


def words(raw, endian="big"):
    check(len(raw) % 2 == 0, "Missing byte in uint16 data")
    values = array("H", raw)
    if sys.byteorder != endian:
        values.byteswap()
    return values


def serialized(values, endian="big"):
    if sys.byteorder == endian:
        return values.tobytes()
    copy = values[:]
    copy.byteswap()
    return copy.tobytes()


def decode(frame, height, count):
    size = 512 * height
    try:
        decoder = zlib.decompressobj()
        data = decoder.decompress(frame, size + 1)
    except zlib.error as error:
        raise StudioError("Invalid compressed atlas frame") from error
    check(len(data) == size and decoder.eof and not decoder.unused_data, "Truncated or oversized atlas frame")
    # Only scan individual words when the high byte alone cannot prove validity.
    if max(data[::2]) >= count // 256:
        check(max(words(data)) < count, "Atlas frame contains an invalid palette index")
    return data


def frame_size(stream, height):
    prefix = stream.read(4)
    check(len(prefix) == 4, "Missing NFM frame")
    n = int.from_bytes(prefix, "big")
    check(0 < n <= height * 768, "Invalid NFM frame length")
    return n


def read_header(stream):
    def take(n):
        data = stream.read(n)
        check(len(data) == n and stream.tell() <= 32 * MB, "Truncated or oversized NFM header")
        return data

    def count():
        return int.from_bytes(take(2), "big")

    def label():
        return take(count()).decode("ascii")

    def pos():
        return list(struct.unpack(">hhh", take(6)))

    check(take(4) == b"NFM1", "Expected NFM1")
    side, height = count(), count()
    check(2 <= side <= 160 and side % 2 == 0 and height == 320, "Invalid NFM dimensions")
    palette = [label() for _ in range(count())]
    check(
        palette[:4]
        == ["minecraft:air", "minecraft:bedrock", "minecraft:structure_void", "minecraft:deepslate"],
        "NFM requires its four reserved palette entries",
    )
    links = [[label(), pos()] for _ in range(count())]
    overrides = [[pos(), label()] for _ in range(count())]
    return [16 * side, height, 16 * side], palette, {"links": links, "overrides": overrides}


def header(meta):
    w, h, d = meta["size"]
    check(
        w == d and w % 32 == 0 and h == 320 and meta["origin"] == [-w // 2, 0, -w // 2],
        "Not a centered NFM atlas",
    )
    stream = io.BytesIO()

    def number(n):
        check(0 <= n <= 65535, "NFM limit exceeded")
        stream.write(n.to_bytes(2, "big"))

    def label(name):
        data = name.encode("ascii")
        number(len(data))
        stream.write(data)

    def pos(p):
        check(len(p) == 3 and all(type(x) is int and -32768 <= x <= 32767 for x in p), "Invalid native link")
        stream.write(struct.pack(">hhh", *p))

    stream.write(b"NFM1")
    number(w // 16)
    number(h)
    number(len(meta["palette"]))
    for entry in meta["palette"]:
        label(entry)
    native = meta["native"]
    number(len(native["links"]))
    for name, p in native["links"]:
        label(name)
        pos(p)
    number(len(native["overrides"]))
    for p, name in native["overrides"]:
        pos(p)
        label(name)
    encoded = stream.getvalue()
    check(read_header(io.BytesIO(encoded)) == (meta["size"], meta["palette"], native), "Invalid NFM header")
    return encoded


def tile_rows(origin, size, cx, cz):
    """Whole runs of columns shared by RAW, compact NBT, and cropped edge chunks."""
    ox, _, oz = origin
    w, h, d = size
    x = max(ox, 16 * cx)
    count = (min(ox + w, 16 * cx + 16) - x) * h
    for z in range(max(oz, 16 * cz), min(oz + d, 16 * cz + 16)):
        yield ((z - oz) * w + x - ox) * h, ((z % 16) * 16 + x % 16) * h, count


def read_columns(layout, cx, cz, raw, volume):
    values = array("H", [0]) * (256 * layout["size"][1])
    for start, offset, count in tile_rows(layout["origin"], layout["size"], cx, cz):
        if raw:
            raw.seek(2 * start)
            cells = words(raw.read(2 * count), "little")
            check(len(cells) == count, "Short RAW file")
        else:
            cells = (
                array("H", volume.vox[start : start + count])
                if volume.wide
                else array("H", list(volume.vox[start : start + count]))
            )
        values[offset : offset + count] = cells
    return serialized(values)


def write_columns(stream, meta, cx, cz, values):
    for start, offset, count in tile_rows(meta["origin"], meta["size"], cx, cz):
        stream.seek(2 * start)
        stream.write(serialized(values[offset : offset + count], "little"))


def native_offsets(data):
    # Unaligned 00 02 can also straddle two ordinary state IDs.
    i = data.find(b"\x00\x02")
    while i != -1:
        if i % 2 == 0:
            yield i // 2
        i = data.find(b"\x00\x02", i + 2)


def resolve_refs(data, reference):
    offsets = list(native_offsets(data))
    if reference is None:
        return [], len(offsets)
    if not offsets:
        check(data == reference, "NFM and RAW disagree outside template slots")
        return [], 0
    linked = []
    copy = bytearray(data)
    for index in offsets:
        i = 2 * index
        copy[i : i + 2] = reference[i : i + 2]
        state = int.from_bytes(reference[i : i + 2], "big")
        check(state not in (0, 2), "Missing native template state in RAW")
        linked.append([index, state])
    check(copy == reference, "NFM and RAW disagree outside template slots")
    return linked, 0
