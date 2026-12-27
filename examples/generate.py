"""Build independent exchange examples. Run from the repository root."""

import argparse
import base64
import io
import json
import zipfile
from pathlib import Path

from studio_common import nbt
from studio_common.exchange import record
from studio_common.project import revision, save, sha
from WorldStudio.bundle_site import fixture
from WorldStudio.placement import load_structure, pack, sample_project
from WorldStudio.record import pack_tile
from WorldStudio.regions import compact, partition

ROOT = Path(__file__).resolve().parents[1]


def interface():
    """A floating beacon with a single animated socket and a ground pulse."""
    entity = "demo:beacon"
    axes = [[1, 0, 0], [0, 1, 0], [0, 0, 1]]
    aim = [0, 0, 3]
    length = 30
    motion = [[0, 0, 0, 0, 0, 0, 0], [20, 0, 10, 0, 0, 0, 0], [30, 0, 0, 0, 0, 0, 0]]
    bones = [{"name": "lamp", "pivot": [0, 20, 0], "rotate": [0, 0, 0]}]
    events = [
        {"id": "charge", "tick": 2, "track": "fx", "action": "reef/gather"},
        {"id": "fx_warn", "tick": 10, "track": "fx", "action": "reef/warn"},
        {"id": "warn", "tick": 10, "track": "combat", "action": "warning"},
        {"id": "fx_impact", "tick": 20, "track": "fx", "action": "reef/impact"},
        {"id": "hit", "tick": 20, "track": "combat", "action": "damage"},
        {"id": "clear", "tick": 28, "track": "fx", "action": "reef/clear"},
    ]
    meta = {"entity": entity, "revision": revision([entity, motion, bones, events])}
    cue = dict(clip="pulse", stage=1, length=length, poseLength=length, hit=20, events=events)
    units = dict(
        clock="tick",
        ticksPerSecond=20,
        pixelsPerBlock=16,
        forward="+Z",
        up="+Y",
        anchor="feet",
        rotationOrder="Rz*Ry*Rx",
    )
    pose = {"length": length, "tracks": {"lamp": motion}, "curve": "linear"}
    contact = dict(
        clip="pulse", stage=1, tick=20, sourceTick=20, warningTick=10, aim=aim, radius=2, volume=None
    )
    parts = {
        "rig": dict(format="entitystudio.rig/1", bones=bones, clips={"pulse": pose}),
        "timeline": dict(
            format="entitystudio.timeline/1",
            units=units,
            volumes={},
            clips={"pulse": cue},
            sockets={"crystal_core": {"bone": "lamp"}, "impact_origin": {"bone": "lamp"}},
        ),
        "signals": dict(format="entitystudio.signals/1"),
        "examples": dict(format="entitystudio.cues/1"),
        "contacts": dict(
            format="entitystudio.contacts/1",
            space="entity",
            units="block",
            contacts=[contact],
            dependencies=[],
        ),
    }

    def encode(value):
        return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()

    files = {k + ".json": encode({**meta, **obj}) for k, obj in parts.items()}
    rows = []
    for tick in range(length + 1):
        height = (20 + min(tick / 2, length - tick)) / 16
        positions = {"$root": [0, 0, 0], "$aim": aim, "crystal_core": [0, height, 0], "impact_origin": aim}
        rows.append(
            encode(
                {
                    "tick": tick,
                    "poseTick": tick,
                    "sockets": {k: dict(pos=p, axes=axes) for k, p in positions.items()},
                }
            )
        )
    files["poses/pulse.1.jsonl"] = b"\n".join(rows) + b"\n"
    files["hashes.json"] = encode({k: sha(v) for k, v in files.items()})
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as out:
        for name, payload in sorted(files.items()):
            info = zipfile.ZipInfo(name)
            info.create_system = 3
            out.writestr(info, payload)
    model = {
        "revision": meta["revision"],
        "palette": {"light": {"color": "#61ece0", "glow": 0.7}},
        "parts": {"lamp": [{"center": [0, 0, 0], "size": [9, 9, 9], "material": "light"}]},
    }
    return buf.getvalue(), model


def structure(folder):
    """One flat stone platform, with a complete footprint and a U-shaped path."""
    folder.mkdir()
    size, origin = [7, 4, 7], [-3, 64, -3]
    coords = [[x, 0, z] for x in range(7) for z in range(7)]
    data = nbt.encode(
        {
            "size": size,
            "palette": [{"Name": "minecraft:stone"}],
            "entities": [],
            "blocks": [{"state": 0, "pos": pos} for pos in coords],
        },
        compress=False,
    )
    (folder / "base.nbt").write_bytes(data)
    marks = {"slab": {"kind": "region", "uid": "platform", "at": [0, 0, 0], "to": [6, 0, 6], "data": {}}}
    ident = "demo:platform"
    path = {
        "uid": "edge",
        "closed": False,
        "points": [[1, 1, 1], [1, 1, 5], [5, 1, 5], [5, 1, 1]],
        "arcLength": [0, 4, 8, 12],
    }
    rev = revision([sha(data), origin, marks, path])
    base = dict(id=ident, size=size, origin=origin, revision=rev)
    part = dict(
        id="base",
        offset=[0, 0, 0],
        world=origin,
        size=size,
        blocks=len(coords),
        path="base.nbt",
        sha256=sha(data),
    )
    save(
        folder / "layout.json",
        dict(
            base,
            format="blockstudio.chunks/1",
            marker_sha256=revision(marks),
            records=len(coords),
            chunks=[part],
        ),
    )
    save(
        folder / "markers.json",
        dict(base, format="blockstudio.markers/1", sha256=revision(marks), markers=marks, count=len(marks)),
    )
    columns = [
        dict(x=x, z=z, bottom=0, role="bearing", markerUid="platform", maxDrop=1) for x, _, z in coords
    ]
    save(
        folder / "geometry.json",
        dict(
            base,
            format="web-geometry/1",
            structureId=ident,
            space="structure",
            units="block",
            paths=[path],
            dependencies=[],
            foundation={"coverage": "complete", "columns": columns},
        ),
    )
    deps = [
        record(folder / (key + ".json"), ident + "/" + key, rev) for key in ("layout", "markers", "geometry")
    ]
    save(
        folder / "bundle.json",
        dict(
            base,
            format="web-structure/1",
            space="structure",
            units="block",
            marker_sha256=revision(marks),
            dependencies=deps,
        ),
    )
    return base


def terrain(root):
    """An artificial readback has one water block absent from the authored map."""
    dim = "demo:valley"
    ids = ["minecraft:air", "minecraft:stone", "minecraft:water"]
    data = compact([16, 6, 16], ids, bytes([1, 0, 0, 0, 0, 0] * 256))
    (root / "map.nbt").write_bytes(data)
    save(
        root / "settings.json",
        {
            "id": dim,
            "origin": [0, 0, 0],
            "spawn": [1, 1, 1],
            "portals": {"gate": [14, 1, 14]},
            "clearance": {"passage": [[7, 1, 0], [7, 2, 15]]},
        },
    )
    partition(root / "map.nbt", root / "design", {"settings": root / "settings.json"})
    save(
        root / "designs.json",
        {
            "format": "world-designs/1",
            "sites": {"valley": {"path": "design/index.json", "connect": ["gate"]}},
        },
    )
    cols = [[0, 1, 5, 0]] * 256
    cols[8 * 16 + 7] = [0, 1, 1, 2, 5, 0]
    blob = pack_tile(
        {
            "palette": [[ids[0], True, False, ""], [ids[1], False, True, ""], [ids[2], False, False, ids[2]]],
            "columns": cols,
            "base": [[0, 1, 5, 0]] * 256,
            "biomes": ["demo:green"] * 256,
            "biomeY": 2,
            "references": [],
            "starts": [],
        }
    )
    (root / "tiles").mkdir()
    (root / "tiles" / (sha(blob) + ".json.gz")).write_bytes(blob)
    save(
        root / "sample.json",
        {
            "format": "world-readback/1",
            "seed": "771",
            "mods": {},
            "policy": "synthetic",
            "dimensions": {dim: {"minY": 0, "maxY": 5, "structuresEnabled": False}},
            "tiles": [{"dimension": dim, "cx": 0, "cz": 0, "sha256": sha(blob)}],
            "sites": [
                {
                    "name": "valley",
                    "dimension": dim,
                    "area": [0, 0, 15, 15],
                    "offset": [0, 0, 0],
                    "sha256": sha(data),
                }
            ],
            "targets": [],
        },
    )


def generate(root):
    root = Path(root).resolve()
    root.mkdir(parents=True, exist_ok=False)
    payload, model = interface()
    (root / "interface.zip").write_bytes(payload)
    core = root / "structure"
    info = structure(core)
    project = sample_project(load_structure(core), instance="plaza")
    save(root / "project.json", project)
    pack(core, root / "project.json", root / "site", preview=False)
    save(
        root / "line.json",
        {
            "format": "vfx-flow/1",
            "id": "demo:edge",
            "instanceId": "plaza",
            "structureId": info["id"],
            "structureRevision": info["revision"],
            "pathUid": "edge",
            "style": dict(speed=0.1, count=6, trail=1, glow=1, base="#32dfc2", tip="#ffe896"),
        },
    )
    save(
        root / "flow.json",
        {
            "format": "vfx-flow-project/1",
            "streams": [
                {
                    "placement": "site/placement.json",
                    "effect": "line.json",
                    "activation": [{"at": [0, 0, 0], "block": "minecraft:stone"}],
                }
            ],
        },
    )
    terrain(root)
    scene = {"zip": base64.b64encode(payload).decode(), "model": model}
    return {
        "VFXStudio/sockets-fixture.js": "// Generated by examples.generate\nwindow.ReefInput="
        + json.dumps(scene)
        + ";\n",
        "WorldStudio/site-fixture.js": fixture(
            [("plaza", "石台 · 路径与承重", root / "site/placement.json")]
        ),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="New example directory")
    parser.add_argument(
        "--refresh", action="store_true", help="Also update the two browser examples in this checkout"
    )
    args = parser.parse_args()
    for name, text in generate(args.output).items():
        if args.refresh:
            (ROOT / name).write_text(text, encoding="utf8", newline="\n")
    print(args.output.resolve())
