"""Chunk readback from the WorldStudio GameBridge adapter. No game launch on import."""

import base64
import gzip
import hashlib
import json
from pathlib import Path


def dump(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf8") as stream:
        json.dump(obj, stream, ensure_ascii=False, indent=2, allow_nan=False)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def pack_tile(data):
    """Java's Map.of and chunk reference sets can iterate in different orders across launches."""
    ordered = {
        **data,
        "starts": sorted(data["starts"], key=lambda row: (row["id"], row["box"])),
        "references": sorted(data["references"]),
    }
    raw = json.dumps(ordered, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf8")
    return gzip.compress(raw, compresslevel=6, mtime=0)


def chunks(x0, z0, x1, z1):
    return ((x, z) for z in range(z0 // 16, z1 // 16 + 1) for x in range(x0 // 16, x1 // 16 + 1))


class Capture:
    """One snapshot, isolated world, seed and mod set. Never fill missing chunks with air."""

    def __init__(self, bridge, root, *, generate=False):
        self.b = bridge
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=False)
        self.generate = generate
        meta = bridge.meta
        if generate and meta.get("profile") != "minimal":
            raise ValueError("Generation is restricted to isolated minimal instances")
        self.index = {
            "format": "world-readback/1",
            "seed": str(meta["seed"]),
            "mods": meta["mods"],
            "policy": "generate" if generate else "loaded",
            "dimensions": {},
            "tiles": [],
        }
        self.seen = {}

    def call(self, dim, action, **params):
        ans = self.b.call(
            "plugin", plugin="worldprobe", action=action, dimension=dim, seed=self.index["seed"], **params
        )
        if (ans["seed"], ans["dimension"]) != (self.index["seed"], dim):
            raise ValueError("Source mismatch")
        current = {k: ans[k] for k in ("generator", "structuresEnabled", "minY", "maxY")}
        if self.index["dimensions"].setdefault(dim, current) != current:
            raise ValueError("Generator changed")
        return ans

    def tile(self, dim, x, z, *, base=True):
        if (dim, x, z) in self.seen:
            return self.seen[dim, x, z]
        result = self.call(dim, "chunk", cx=x, cz=z, generate=self.generate, base=base)
        if (x, z) != (result["cx"], result["cz"]):
            raise ValueError("Chunk mismatch")
        info = {k: result[k] for k in ("dimension", "cx", "cz", "gameTime", "fetchNanos")}
        starts = None
        if not result.get("missing"):
            packed = base64.b64decode(result["tile"], validate=True)
            obj = json.loads(gzip.decompress(packed))
            if len(obj["columns"]) != 256 or (base and len(obj["base"]) != 256):
                raise ValueError("Short chunk")
            starts = obj["starts"]
            packed = pack_tile(obj)
            h = digest(packed)
            folder = self.root / "tiles"
            folder.mkdir(exist_ok=True)
            path = folder / (h + ".json.gz")
            if not path.exists():
                with path.open("xb") as f:
                    f.write(packed)
            info.update(sha256=h)
        self.index["tiles"].append(info)
        self.seen[dim, x, z] = starts
        return starts

    def area(self, dim, bounds, *, base=True):
        for x, z in chunks(*bounds):
            self.tile(dim, x, z, base=base)

    def finish(self):
        dump(self.root / "index.json", self.index)
        return self.index
