"""A column-major fixed map with a one-byte palette and a read-only block lookup.

The grid proxy has no items() iterator: a whole map must not silently become millions
of Python Cell objects. Use a bounded crop to enter the ordinary structure pipeline.
"""

from __future__ import annotations

import hashlib
import math
from pathlib import Path

from . import nbt
from .catalog import Catalog
from .common import items, keys, load, mapping, require, resource, save
from .compiler import Cell, name
from .markers import digest
from .state import ZERO, add, parse, pos, scale, within

VOLUME = "blockstudio.volume/1"
CROWN = "black-crown/1"


class _Cells:
    def __init__(self, volume):
        self.volume = volume
        self.palette = tuple(Cell(state, "base", node="base/@volume") for state in volume.palette)

    def get(self, p, default=None):
        v = self.volume
        if not within(p, v.size):
            return default
        x, y, z = p
        return self.palette[v.voxels[(z * v.size[0] + x) * v.size[1] + y]]


class Space:
    def world(self, p):
        return add(p, self.origin)

    def local(self, p):
        return add(p, scale(self.origin, -1))


class PackedMap(Space):
    """Read a generator's Z-X-Y palette buffer directly. XYZ sizes, world minimum corner, Y contiguous."""

    def __init__(
        self, size, palette, voxels, *, origin=ZERO, id=None, markers=None, catalog=None, format=VOLUME
    ):
        if id is None:
            id = "level:black_crown" if format == CROWN else "level:map"
        self.id = resource(id)
        self.title = self.id
        self.format = format
        require(format in (VOLUME, CROWN), "Expected blockstudio.volume/1 or black-crown/1", "version")
        self.size = pos(size, lo=1, hi=1024)
        self.origin = pos(origin)
        self.catalog = catalog or Catalog()
        self.source = {}
        if format == CROWN:
            sx, _, sz = self.size
            require(
                sx % 2 == sz % 2 == 0 and self.origin == (-sx // 2, 0, -sz // 2),
                "black-crown/1 uses a centred footprint and Y origin zero",
                "map_origin",
            )
        total = math.prod(self.size)
        require(
            isinstance(voxels, (bytes, bytearray, memoryview))
            and len(voxels) == total <= nbt.MAX_BYTES - 65536,
            "Voxel bytes must exactly cover Size in Z/X/Y order",
            "map_size",
            size=list(self.size),
            expected=total,
            actual=len(voxels) if hasattr(voxels, "__len__") else None,
        )
        self.voxels = bytes(voxels)
        require(len(self.voxels) == total, "One byte per voxel is required", "map_size")
        require(1 <= len(items(palette)) <= 256, "Expected 1 to 256 palette states", "map_palette")
        require(
            all(isinstance(p, str) for p in palette),
            "Expected a string block state for each palette entry",
            "map_palette",
        )
        self.palette = tuple(parse(p) for p in palette)
        if format == CROWN:
            require(
                self.palette[0].air and not any(p.air for p in self.palette[1:]),
                "black-crown/1 reserves palette index zero for air",
                "map_palette",
            )
        if len(palette) < 256:
            bad = self.voxels.translate(bytes([0] * len(palette) + [1] * (256 - len(palette)))).find(b"\x01")
            if bad >= 0:
                zx, y = divmod(bad, self.size[1])
                z, x = divmod(zx, self.size[0])
                require(
                    False,
                    "Voxel index is missing from palette",
                    "map_palette",
                    index=self.voxels[bad],
                    world=self.world((x, y, z)),
                )
        self.grid = _Cells(self)
        self.plan = load(markers) if isinstance(markers, (str, Path)) else markers
        self.markers = self._markers(self.plan)
        self.voxel_sha256 = hashlib.sha256(self.voxels).hexdigest()
        self.project_revision = digest(
            [
                self.id,
                self.format,
                self.origin,
                self.size,
                [str(p) for p in self.palette],
                self.voxel_sha256,
                self.plan,
            ]
        )

    @classmethod
    def read(cls, path, *, markers=None, catalog=None, id=None):
        """Read a compact fixed map. An optional JSON point table uses world coordinates."""
        p = Path(path)
        require(p.stat().st_size <= nbt.MAX_BYTES, "Packed map exceeds the byte limit", "limit")
        return cls.from_nbt(
            nbt.decode(p.read_bytes(), raw_bytes=True), markers=markers, catalog=catalog, id=id
        )

    @classmethod
    def from_nbt(cls, doc, *, markers=None, catalog=None, id=None):
        fmt = doc.get("Format")
        require(fmt in (CROWN, VOLUME), "Unsupported compact map format", "version", actual=fmt)
        fields = "Format Size Palette Voxels" + (" Origin Id" if fmt == VOLUME else "")
        keys(doc, fields, fields)

        def array(key, kind):
            v = mapping(doc[key])
            require(v.get("$type") == kind, "Unexpected NBT tag", "nbt", at=key, expected=kind)
            return v["value"]

        size = pos(array("Size", "int_array"), lo=1, hi=1024)
        origin = array("Origin", "int_array") if fmt == VOLUME else (-size[0] // 2, 0, -size[2] // 2)
        if fmt == CROWN and markers is not None:
            # This format has no map ID. A native marker sidecar supplies the identity.
            if isinstance(markers, (str, Path)):
                markers = load(markers)
            if mapping(markers).get("format") == "blockstudio.markers/1":
                id = id or markers["id"]
        return cls(
            size,
            doc["Palette"],
            array("Voxels", "byte_array"),
            origin=origin,
            id=id or doc.get("Id", "level:black_crown"),
            markers=markers,
            catalog=catalog,
            format=fmt,
        )

    def _markers(self, doc):
        if doc is None:
            return {}
        doc = mapping(doc)
        if doc.get("format") == "blockstudio.markers/1":
            from .web_markers import check_markers

            check_markers(doc)
            require(
                tuple(doc["origin"]) == self.origin
                and tuple(doc["size"]) == self.size
                and doc["id"] == self.id,
                "Marker table and volume must have the same ID, origin and size",
                "map_markers",
            )
            return {k: {**v, "at": pos(v["at"])} for k, v in doc["markers"].items()}
        require(
            doc.get("format") in (None, "blockstudio.points/1", self.format),
            "Point table and map formats differ",
            "map_markers",
        )
        require("points" in doc or "chests" in doc, "Point table needs points or chests", "map_markers")
        result = {}
        for section, kind in (("points", "point"), ("chests", "container")):
            for label, p in mapping(doc.get(section, {})).items():
                name(label)
                require(label not in result, "Duplicate point in plan", "map_markers", marker=label)
                q = self.local(pos(p))
                require(within(q, self.size), "Point outside volume", "out_of_bounds", marker=label, world=p)
                result[label] = {
                    "uid": "@" + label,
                    "kind": kind,
                    "group": "",
                    "at": q,
                    "world": self.world(q),
                    "data": {},
                }
        return result

    def encode(self):
        """Produce compact map NBT. Marker and mechanism data stay outside the voxel payload."""
        doc = {
            "Format": self.format,
            "Size": nbt.typed("int_array", self.size),
            "Palette": [str(s) for s in self.palette],
            "Voxels": nbt.typed("byte_array", self.voxels),
        }
        if self.format == VOLUME:
            doc.update(Origin=nbt.typed("int_array", self.origin), Id=self.id)
        return nbt.encode(doc)

    def save(self, filename):
        dest = Path(filename)
        require(
            not dest.exists() and not dest.is_symlink(),
            "Choose a new volume path",
            "output_conflict",
            path=str(filename),
        )
        return save(dest, self.encode())

    def states(self):
        return iter(self.palette)

    def summary(self):
        return {
            "id": self.id,
            "format": self.format,
            "origin": self.origin,
            "size": self.size,
            "palette": len(self.palette),
            "cells": len(self.voxels),
            "markers": len(self.markers),
            "revision": self.project_revision,
            "voxel_sha256": self.voxel_sha256,
            "order": "ZXY",
        }
