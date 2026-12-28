"""World-coordinate, immutable revisions of independently compressed uint16 chunks."""

import base64
import math
import re
import struct
import zlib
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace

from studio_common.exchange import local
from studio_common.project import MB, encode, fresh, read, revision, sha, staged_directory

from . import atlas_io as codec
from .fixed import MAX, Volume, check, settings, xyz
from .record import chunks
from .regions import Cache, tile_bounds

FORMAT = "world-tiles/2"


def validate_layout(size, origin, palette, native):
    check(xyz(size) and min(size) > 0 and size[1] <= 2048 and xyz(origin), "Invalid atlas dimensions")
    check(xyz([a + b - 1 for a, b in zip(origin, size)]), "World coordinates out of range")
    x, z, u, v = tile_bounds(origin, size)
    check((u // 16 - x // 16 + 1) * (v // 16 - z // 16 + 1) <= 65536, "Atlas exceeds 65,536 chunks")
    check(
        isinstance(palette, list)
        and 1 <= len(palette) <= (65535 if native else 65536)
        and palette[0] == "minecraft:air"
        and all(isinstance(s, str) and 0 < len(s) <= 1024 for s in palette),
        "Invalid 16-bit palette",
    )
    check(len(set(palette)) == len(palette), "Duplicate palette entries")


def preview(data, h, stride):
    # Sample the topmost non-air state and world-relative height, including code 0x0100.
    result = bytearray()
    for z in range(0, 16, stride):
        for x in range(0, 16, stride):
            i = (z * 16 + x) * h * 2
            length = len(data[i : i + h * 2].rstrip(b"\0"))
            height = (length + 1) // 2
            state = int.from_bytes(data[i + height * 2 - 2 : i + height * 2], "big") if height else 0
            result.extend(struct.pack(">HH", height, state))
    return base64.b64encode(result).decode("ascii")


def append_frame(stream, pack, key, frame, data, meta, refs, missing):
    row = {
        "cx": key[0],
        "cz": key[1],
        "pack": pack,
        "offset": stream.tell(),
        "bytes": len(frame),
        "sha256": sha(frame),
        "missing": missing,
        "surface": preview(data, meta["size"][1], meta["stride"]),
    }
    if refs:
        row["refs"] = refs
    stream.write(frame)
    return row


def seal(meta):
    meta.pop("revision", None)
    meta["source"] = revision(
        [
            meta["origin"],
            meta["size"],
            meta["palette"],
            meta.get("native"),
            [[row["sha256"], row.get("refs")] for row in meta["tiles"]],
        ]
    )
    meta["revision"] = revision(meta)
    data = (encode(meta) + "\n").encode("utf8")
    check(len(data) <= 48 * MB, "Atlas metadata exceeds 48 MiB")
    return data


def summary(meta):
    return {
        "format": FORMAT,
        "dimension": meta["id"],
        "origin": meta["origin"],
        "size": meta["size"],
        "states": len(meta["palette"]),
        "tiles": len(meta["tiles"]),
        "revision": meta["revision"],
        "source": meta["source"],
        "unresolved": sum(r["missing"] for r in meta["tiles"]),
        "linked": sum(len(r.get("refs", ())) for r in meta["tiles"]),
        "checks": len(meta["checks"]),
    }


def create(source, output, files):
    from .atlas_checks import registry
    from .atlas_view import overview

    source, output = Path(source), Path(output)
    ext = source.suffix.lower()
    check(ext in (".json", ".nbt", ".nfm"), "Expected NFM1, RAW metadata JSON or compact NBT")
    config = read(files["settings"]) if "settings" in files else {}
    check(isinstance(config, dict), "Invalid atlas settings")
    checks = registry(read(files["checks"])) if "checks" in files else []
    with ExitStack() as stack:
        native = volume = header = None
        rawfile = files.get("raw")
        if ext == ".nfm":
            nfm = stack.enter_context(source.open("rb"))
            size, palette, native = codec.read_header(nfm)
            if rawfile:
                check("metadata" in files, "Pair RAW with its palette metadata")
                header = read(files["metadata"])
                check(header["size"] == size and header["palette"] == palette, "NFM and RAW metadata differ")
                check(header.get("links", native["links"]) == native["links"], "NFM template links differ")
            else:
                check("metadata" not in files, "Metadata needs RAW")
        else:
            check("metadata" not in files, "Use metadata as the JSON source")
            if ext == ".nbt":
                check(not rawfile and source.stat().st_size <= MAX, "Expected compact map NBT")
                volume = Volume(source.read_bytes())
                size, palette = volume.size, volume.palette
            else:
                check(rawfile, "RAW metadata requires --raw")
                header = read(source)
                size, palette = header["size"], header["palette"]
        check(xyz(size), "Invalid Size")
        default = [-(size[0] // 2), 0, -(size[2] // 2)]
        origin = config.get("origin", (header or {}).get("origin", default))
        check(not native or origin == default, "NFM has a fixed world origin")
        check(
            not native or not header or header.get("origin", default) == default,
            "RAW coordinates differ from NFM",
        )
        validate_layout(size, origin, palette, native)
        opts = settings(SimpleNamespace(origin=origin, size=size), config, tiled=True)
        raw = None
        if rawfile:
            check(Path(rawfile).stat().st_size == 2 * math.prod(size), "RAW length does not match dimensions")
            raw = stack.enter_context(Path(rawfile).open("rb"))
        keys = list(chunks(*tile_bounds(origin, size)))
        meta = {
            "format": FORMAT,
            "id": opts["id"],
            "settings": opts,
            "origin": origin,
            "size": size,
            "palette": palette,
            "stride": 1 if len(keys) <= 4096 else 2 if len(keys) <= 25600 else 4,
            "tiles": [],
            "checks": checks,
            "native": native,
        }
        if header:
            meta["author"] = {k: v for k, v in header.items() if k not in ("size", "palette", "origin")}
        with staged_directory(output) as temp:
            with (temp / "frames.bin").open("xb") as stream:
                for key in keys:
                    original = codec.read_columns(meta, *key, raw, volume) if raw or volume else None
                    if native:
                        frame = nfm.read(codec.frame_size(nfm, size[1]))
                        data = codec.decode(frame, size[1], len(palette))
                        refs, missing = codec.resolve_refs(data, original)
                        check(all(pos[1] < len(palette) for pos in refs), "Invalid template palette index")
                    else:
                        data = original
                        check(max(codec.words(data)) < len(palette), "Unknown RAW palette index")
                        frame = zlib.compress(data, 4)
                        refs, missing = [], 0
                    meta["tiles"].append(
                        append_frame(
                            stream,
                            "frames.bin",
                            key,
                            frame,
                            original if original is not None else data,
                            meta,
                            refs,
                            missing,
                        )
                    )
            if native:
                check(not nfm.read(1), "Trailing NFM data")
            fresh(temp / "index.json", seal(meta))
            overview(temp, meta, "index.json")
    return {**summary(meta), "index": str(output / "index.json"), "preview": str(output / "overview.html")}


class Atlas:
    """Read only requested frames. Cache entries hold the author view plus protected runtime slots."""

    def __init__(self, path, limit=16, *, meta=None):
        self.path = Path(path).resolve()
        self.root = self.path.parent
        self.meta = m = meta if meta is not None else read(path)
        check(
            isinstance(m, dict)
            and m.get("format") == FORMAT
            and m.get("revision") == revision({k: v for k, v in m.items() if k != "revision"}),
            "Expected a verified world-tiles/2 manifest",
        )
        self.origin, self.size, self.palette = m["origin"], m["size"], m["palette"]
        validate_layout(self.size, self.origin, self.palette, m["native"])
        check(
            m["stride"] in (1, 2, 4)
            and m["origin"] == m["settings"]["origin"]
            and m["id"] == m["settings"]["id"],
            "Inconsistent atlas settings",
        )
        self.table = {(r["cx"], r["cz"]): r for r in m["tiles"]}
        check(
            len(self.table) == len(m["tiles"])
            and list(self.table) == list(chunks(*tile_bounds(self.origin, self.size))),
            "Missing, repeated or unordered atlas chunks",
        )
        self.cache = Cache(limit)
        self.h = self.size[1]

    def pack(self, name):
        check(
            name == "frames.bin" or re.fullmatch(r"[A-Za-z0-9_-]{1,80}\.changes/frames\.bin", name),
            "Invalid atlas pack",
        )
        return local(self.root, name).open("rb")

    def frame(self, key, stream):
        row = self.table[key]
        offset, length = row["offset"], row["bytes"]
        check(
            type(offset) is int
            and 0 <= offset < 2**40
            and type(length) is int
            and 0 < length <= self.h * 768,
            "Invalid frame span",
        )
        if stream.tell() != offset:
            stream.seek(offset)
        frame = stream.read(length)
        check(len(frame) == length and sha(frame) == row["sha256"], f"Corrupt atlas frame {key}")
        return frame

    def load(self, key, frame):
        data = codec.decode(frame, self.h, len(self.palette))
        cells = codec.words(data)
        row = self.table[key]
        native = set(codec.native_offsets(data)) if self.meta["native"] else set()
        refs = dict(row.get("refs", ()))
        check(not refs or set(refs) == native, "Invalid native slot mapping")
        check(row["missing"] == (0 if refs else len(native)), "Missing template provenance")
        for i, value in refs.items():
            check(
                type(value) is int and 0 <= value < len(self.palette) and value not in (0, 2),
                "Invalid template state",
            )
            cells[i] = value
        return cells, native

    def page(self, key):
        def unpack():
            with self.pack(self.table[key]["pack"]) as stream:
                return self.load(key, self.frame(key, stream))

        return self.cache.get(key, unpack)

    def address(self, p):
        check(
            xyz(p) and all(a <= v < a + n for a, n, v in zip(self.origin, self.size, p)),
            f"Outside atlas: {p}",
        )
        x, y, z = p
        return (x // 16, z // 16), ((z % 16) * 16 + x % 16) * self.h + y - self.origin[1]

    def voxel(self, p):
        key, i = self.address(p)
        page, slots = self.page(key)
        linked = i in slots
        unknown = linked and page[i] == 2
        return {
            "at": p,
            "chunk": list(key),
            "index": None if unknown else page[i],
            "state": None if unknown else self.palette[page[i]],
            "native": linked,
            "unknown": unknown,
        }

    def column(self, x, z, start=0, stop=None):
        if not (
            self.origin[0] <= x < self.origin[0] + self.size[0]
            and self.origin[2] <= z < self.origin[2] + self.size[2]
        ):
            return None
        key = x // 16, z // 16
        off = ((z % 16) * 16 + x % 16) * self.h
        data = self.page(key)[0][off + start : off + (self.h if stop is None else stop)]
        check(
            not self.table[key]["missing"] or 2 not in data,
            "Unresolved template in selection. Reimport with matching RAW and metadata.",
        )
        return data

    def inspect(self, at=None, sight=None):
        result = summary(self.meta)
        if at is not None:
            result.update(self.voxel(at))
        if sight is not None:
            from .atlas_checks import registry, sight_report

            cases = registry({"format": "world-checks/1", "checks": self.meta["checks"]})
            match = [case for case in cases if case["id"] == sight and case["kind"] == "sight"]
            check(match, "Expected the ID of a registered sight check")
            test = sight_report(self, match, [])[0]
            result["sight"] = {
                **match[0],
                "scope": test["scope"],
                "first": test["before"],
                "unknown": test.get("unknown"),
            }
        return {**result, "tileLoads": self.cache.loads}

    def frames(self):
        # Reuse a single open pack across adjacent chunks, even for full-atlas publication.
        with ExitStack() as resources:
            current = None
            for key, row in self.table.items():
                if current != row["pack"]:
                    resources.close()
                    current = row["pack"]
                    stream = resources.enter_context(self.pack(current))
                yield key, self.frame(key, stream)

    def export(self, output, kind=None):
        native = self.meta["native"]
        kind = kind or ("nfm" if native else "raw")
        check(kind in ("nfm", "raw") and (kind != "nfm" or native), "NFM output requires a native NFM source")
        destination = "map.nfm" if kind == "nfm" else "map.raw"
        with staged_directory(output) as temp:
            with (temp / destination).open("xb") as stream:
                if kind == "nfm":
                    stream.write(codec.header(self.meta))
                    for key, frame in self.frames():
                        stream.write(struct.pack(">I", len(frame)))
                        stream.write(frame)
                else:
                    for key, frame in self.frames():
                        check(not self.table[key]["missing"], "Raw export requires resolved native slots")
                        codec.write_columns(stream, self.meta, *key, self.load(key, frame)[0])
                    info = {
                        **self.meta.get("author", {}),
                        "size": self.size,
                        "origin": self.origin,
                        "palette": self.palette,
                    }
                    fresh(temp / "map.json", (encode(info) + "\n").encode("utf8"))
        return {
            "file": str(Path(output) / destination),
            "revision": self.meta["revision"],
            "chunks": len(self.table),
            "tileLoads": len(self.table) if kind == "raw" else 0,
            "kind": kind,
        }
