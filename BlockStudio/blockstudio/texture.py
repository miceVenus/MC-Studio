"""Read-only RGB sampling for mesh materials. PNG needs no installed packages."""

from __future__ import annotations

import io
import math
import struct
import zlib

from .common import StudioError, require


class Texture:
    def __init__(self, blob):
        require(len(blob) <= 64 << 20, "Texture exceeds 64 MiB", "limit")
        if blob[:8] == b"\x89PNG\r\n\x1a\n":
            try:
                self._png(blob)
                return
            except (ValueError, IndexError, zlib.error, struct.error) as exc:
                error = f"Cannot decode PNG: {exc}"
        else:
            error = "Texture is not a standard PNG"
        try:
            from PIL import Image

            with Image.open(io.BytesIO(blob)) as im:
                self.w, self.h = im.size
                require(self.w * self.h <= 16777216, "Texture exceeds image budget", "limit")
                self.channels = 4
                self.data = im.convert("RGBA").tobytes()
                self.palette = None
        except ImportError as exc:
            raise StudioError(
                "texture", error + ". Install the optional Pillow extra for other image formats."
            ) from exc

    def _png(self, blob):
        i = 8
        chunks = []
        palette = None
        alpha = b""
        while i + 12 <= len(blob):
            size, kind = struct.unpack_from(">I4s", blob, i)
            require(i + size + 12 <= len(blob), "Truncated image")
            payload = blob[i + 8 : i + 8 + size]
            require(
                zlib.crc32(kind + payload) == struct.unpack_from(">I", blob, i + 8 + size)[0],
                "Bad PNG checksum",
            )
            if kind == b"IHDR":
                w, h, bits, mode, compression, filtering, interlace = struct.unpack(">2I5B", payload)
                require(1 <= w * h <= 16777216 and w <= 16384 and h <= 16384, "Image size limit")
                require(
                    mode in (0, 2, 3, 4, 6)
                    and (bits == 8 or (mode in (0, 3) and bits in (1, 2, 4)) or (bits == 16 and mode != 3))
                    and not (compression or filtering or interlace),
                    "Expected non-interlaced PNG",
                )
            elif kind == b"PLTE":
                palette = payload
            elif kind == b"tRNS":
                alpha = payload
            elif kind == b"IDAT":
                chunks.append(payload)
            elif kind == b"IEND":
                break
            i += size + 12
        require(chunks and "mode" in locals(), "Missing PNG data")
        self.channels = channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[mode]
        self.w, self.h = w, h
        self.palette = None
        if mode == 3:
            require(palette and len(palette) % 3 == 0, "Missing palette")
            self.palette = [
                (*palette[i : i + 3], alpha[i // 3] if i // 3 < len(alpha) else 255)
                for i in range(0, len(palette), 3)
            ]
        stride = (w * channels * bits + 7) // 8
        bpp = (channels * bits + 7) // 8
        self.transparent = None
        if alpha and mode in (0, 2):
            samples = struct.unpack(">" + "H" * channels, alpha)
            self.transparent = tuple((s >> 8 if bits == 16 else s * 255 // (2**bits - 1)) for s in samples)
        expected = (stride + 1) * h
        decoder = zlib.decompressobj()
        raw = decoder.decompress(b"".join(chunks), expected + 1)
        require(len(raw) == expected and decoder.eof, "Unexpected PNG data size")
        data = bytearray()
        previous = bytes(stride)
        for start in range(0, expected, stride + 1):
            method = raw[start]
            row = bytearray(raw[start + 1 : start + 1 + stride])
            require(method <= 4, "Unknown PNG filter")
            if method:
                for j in range(stride):
                    a = row[j - bpp] if j >= bpp else 0
                    b = previous[j]
                    c = previous[j - bpp] if j >= bpp else 0
                    if method == 4:
                        p = a + b - c
                        pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                        prediction = a if pa <= pb and pa <= pc else b if pb <= pc else c
                    else:
                        prediction = a if method == 1 else b if method == 2 else (a + b) // 2
                    row[j] = (row[j] + prediction) & 255
            if bits == 16:
                data.extend(row[::2])
            elif bits == 8:
                data.extend(row)
            else:
                mask = (1 << bits) - 1
                mult = 1 if mode == 3 else 255 // mask
                for x in range(w):
                    data.append(((row[x * bits // 8] >> (8 - bits - x * bits % 8)) & mask) * mult)
            previous = row
        self.data = data

    def pixel(self, x, y):
        i = (y * self.w + x) * self.channels
        channels = self.data[i : i + self.channels]
        if self.palette:
            return self.palette[channels[0]]
        if getattr(self, "transparent", None) == tuple(channels):
            return (0, 0, 0, 0)
        if self.channels < 3:
            return (channels[0],) * 3 + (channels[-1] if self.channels == 2 else 255,)
        return (*channels[:3], channels[-1] if self.channels == 4 else 255)

    def sample(self, u, v):
        return self.pixel(math.floor(u * self.w) % self.w, math.floor(v * self.h) % self.h)

    def opaque(self):
        """Only certify textures without transparent or partially transparent texels."""
        if self.palette is not None:
            return all(self.palette[i][3] == 255 for i in set(self.data))
        if self.channels in (2, 4):
            alpha = self.data[self.channels - 1 :: self.channels]
            return alpha.count(255) == len(alpha)
        # A PNG colour key can punch holes even without an explicit alpha channel.
        return getattr(self, "transparent", None) is None

    def average(self):
        samples = [
            self.pixel(x, y)
            for y in range(0, min(self.h, self.w), max(1, self.w // 64))
            for x in range(0, self.w, max(1, self.w // 64))
        ]
        weight = sum(p[3] for p in samples)
        return (
            tuple(round(sum(p[k] * p[3] for p in samples) / weight) for k in range(3))
            if weight
            else (0, 0, 0)
        )
