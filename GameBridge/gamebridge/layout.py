"""Protocol 1 adapter for BlockStudio chunk layouts. Default small arena remains independent."""

from __future__ import annotations

import json
import os
import uuid
from pathlib import Path

from .client import BridgeError, check_name, read
from .placements import add, digest, expect, marker_digest, point, resolved, translate


def member(folder, name):
    path = (folder / name).resolve()
    if (
        Path(name).is_absolute()
        or not path.is_relative_to(folder)
        or not path.is_file()
    ):
        raise ValueError(
            f"layout.json path {name!r}: expected a relative file under the layout folder. Restore the exported directory."
        )
    return path


def read_layout(layout, origin=None, revision=None):
    path = Path(layout).resolve()
    if path.is_dir():
        path = path / "layout.json"
    body = path.read_bytes()
    doc = json.loads(body)
    expect(doc["format"], "blockstudio.chunks/1", "layout.json.format")
    raw_hash = digest(body)
    bundle = path.parent / "bundle.json"
    if bundle.is_file():
        source = read(bundle)
        expect(source["format"], "web-structure/1", "bundle.json.format")
        expect(source["id"], doc["id"], "bundle.json.id")
        expect(source["revision"], revision, "bundle.json.revision")
        revision = source["revision"]
        deps = {dep["path"]: dep for dep in source["dependencies"]}
        if path.name not in deps:
            raise ValueError("bundle.json.dependencies missing layout.json")
        for name, dep in deps.items():
            expect(
                digest(member(path.parent, name).read_bytes()),
                dep["sha256"],
                "bundle.json.dependencies." + name,
            )
        if "markers.json" in deps:
            expect(
                read(path.parent / "markers.json")["markers"],
                doc["markers"],
                "markers.json.markers",
            )
    else:
        expect(raw_hash, revision, "layout.json.revision (content hash)")
        revision = raw_hash
    original = point(doc["origin"], "layout.origin")
    target = original if origin is None else point(origin, "target origin")
    size = point(doc["size"], "layout.size")
    if not all(0 < s <= 1024 for s in size):
        raise ValueError("layout.json.size invalid")
    if not 1 <= len(doc["chunks"]) <= 4096:
        raise ValueError("Expected 1..4096 chunks in layout.json")
    markers = doc.get("markers", {})
    expect(marker_digest(markers), doc["marker_sha256"], "layout.json.marker_sha256")
    translate(markers, [0, 0, 0], size=size)
    files = []
    records = 0
    ids = set()
    seen = set()
    height = doc.get("height")
    if height is not None and (type(height) is not int or not 1 <= height <= 1024):
        raise ValueError("layout.json.height must be null or a positive integer")
    for i, part in enumerate(doc["chunks"]):
        field = f"layout.json.chunks[{i}]"
        if not isinstance(part.get("id"), str) or not part["id"] or part["id"] in ids:
            raise ValueError(field + ".id must be present and unique")
        ids.add(part["id"])
        for count in ("blocks", "air"):
            n = part.get(count, 0)
            if type(n) is not int or n < 0:
                raise ValueError(field + "." + count + " is not a non-negative integer")
            records += n
        key = point(part["chunk"], field + ".chunk")
        if tuple(key) in seen:
            raise ValueError(field + " duplicates a chunk cell")
        seen.add(tuple(key))
        offset = point(part["offset"], field + ".offset")
        extent = point(part["size"], field + ".size")
        world = point(part["world"], field + ".world")
        expect(world, add(original, offset), field + ".world")
        for axis, unit in enumerate((16, height, 16)):
            lo = max(original[axis], key[axis] * unit) if unit else original[axis]
            hi = (
                min(original[axis] + size[axis], (key[axis] + 1) * unit)
                if unit
                else original[axis] + size[axis]
            )
            if not unit and key[axis] != 0:
                raise ValueError(field + " nonzero Y with unsplit height")
            if lo >= hi or world[axis] != lo or extent[axis] != hi - lo:
                raise ValueError(
                    f"{field}.size/world axis {axis}: expected [{lo},{hi}), got {world[axis]} + {extent[axis]}. Re-split the structure."
                )
        src = member(path.parent, part["path"])
        if src.suffix != ".nbt" or src.stat().st_size >= 8388608:
            raise ValueError(field + " invalid NBT path or size")
        expect(digest(src.read_bytes()), part["sha256"], field + ".sha256")
        files.append(src)
    if (
        type(doc.get("records")) is not int
        or records != doc["records"]
        or records > 2_100_000
    ):
        raise ValueError(
            f"layout.json.records expected {records} (maximum 2100000), got {doc.get('records')}. Re-export the layout."
        )
    return {
        "doc": doc,
        "origin": target,
        "body": body,
        "layoutSha256": raw_hash,
        "revision": revision,
        "files": files,
    }


def identity(status):
    return {k: status[k] for k in ("session", "instanceId", "layoutSha256", "revision")}


def step(bridge, receipt, action="next", **options):
    expect(bridge.meta["session"], receipt["session"], "layout.session")
    return bridge.call("layout", action=action, **identity(receipt), **options)


def enrich(result, doc):
    ordered = doc["chunks"]
    end = result["placed"]
    result["completed"] = [p["id"] for p in ordered[:end]]
    result["remaining"] = [p["id"] for p in ordered[end:]]
    result["coordinates"] = [
        {
            "id": p["id"],
            "origin": add(result["origin"], p["offset"]),
            "size": p["size"],
            "chunkStart": [
                (result["origin"][j] + p["offset"][j]) // 16 for j in (0, 2)
            ],
        }
        for p in ordered
    ]
    result["status"] = "placed" if result["state"] == "complete" else result["state"]
    if result["state"] == "complete":
        result["resolved"] = resolved(doc.get("markers", {}), result["origin"])
    return result


def stage(bridge, plan, job, *, retry=False):
    root = bridge.io / check_name(job)
    if retry and (root.is_symlink() or root.resolve().parent != bridge.io.resolve()):
        raise ValueError("Invalid staged layout")
    root.mkdir(exist_ok=retry)
    for i, path in enumerate(plan["files"]):
        payload = path.read_bytes()
        expect(digest(payload), plan["doc"]["chunks"][i]["sha256"], str(path))
        tmp = root / ("pending" + uuid.uuid4().hex)
        tmp.write_bytes(payload)
        os.replace(tmp, root / f"part-{i}.nbt")
    if not retry:
        (root / "layout.json").write_bytes(plan["body"])


def start(
    bridge,
    layout,
    *,
    origin=None,
    revision=None,
    dimension="minecraft:overworld",
    policy="loaded",
    seed=None,
    changes=None,
    staged=None,
):
    capability = bridge.call("status").get("capabilities", {}).get("layout", {})
    if not capability.get("installed"):
        raise BridgeError(
            "Start a disposable test lab with --extended for layout placement."
        )
    if changes is not None:
        if not capability.get("guarded"):
            raise BridgeError("Server lacks guarded writes. Rebuild GameBridge and start a fresh session.")
        if seed is None or origin is not None or policy != "loaded":
            raise ValueError("Guarded layout requires seed, original coordinates and loaded chunks")
    plan = read_layout(layout, origin, revision)
    job = "layout" + uuid.uuid4().hex
    stage(bridge, plan, job)
    args = {
        "layoutSha256": plan["layoutSha256"],
        "revision": plan["revision"],
        "instanceId": job,
        "dimension": dimension,
        "policy": policy,
        "markerSha256": plan["doc"]["marker_sha256"],
    }
    if seed is not None:
        args["seed"] = str(seed)
    if origin is not None:
        args["origin"] = plan["origin"]
    if changes is not None:
        args.update(session=bridge.meta["session"], changes=changes)
    if staged:
        staged(identity({**args, "session": bridge.meta["session"]}))
    return bridge.call("layout", action="begin", **args), plan["doc"]


def place_layout(bridge, layout, *, retry=None, batch=4, progress=None, **options):
    if type(batch) is not int or not 1 <= batch <= 16:
        raise ValueError("layout.batch must be 1..16")
    if retry is None:
        receipt, doc = start(bridge, layout, **options)
    else:
        if options.get("changes") is not None:
            raise ValueError("Do not add preconditions to a retry. Reset and start a new guarded job.")
        receipt = read(Path(retry)) if isinstance(retry, (str, Path)) else retry
        expect(receipt["session"], bridge.meta["session"], "layout.session")
        active = bridge.call("layout", action="status")
        if active.get("state") == "idle":
            raise ValueError("No failed layout in this session. Use a fresh placement.")
        expect(identity(active), identity(receipt), "layout identity")
        expect(active["state"], "failed", "layout.state")
        plan = read_layout(layout, receipt["origin"], receipt["revision"])
        expect(plan["layoutSha256"], receipt["layoutSha256"], "layout SHA-256")
        if "origin" in options:
            expect(options["origin"], active["origin"], "retry.origin")
        if "dimension" in options:
            expect(options["dimension"], active["dimension"], "retry.dimension")
        if "seed" in options and options["seed"] is not None:
            expect(str(options["seed"]), active["seed"], "retry.seed")
        if "policy" in options:
            expect(options["policy"], active["policy"], "retry.policy")
        if "revision" in options and options["revision"] is not None:
            expect(options["revision"], active["revision"], "retry.revision")
        stage(bridge, plan, receipt["instanceId"], retry=True)
        doc = plan["doc"]
        receipt = step(bridge, receipt, "retry", batch=batch)
    while receipt["state"] in ("preflight", "placing", "restoring"):
        if progress and progress(receipt) is False:
            return reset_layout(bridge, receipt, batch=batch)
        receipt = step(bridge, receipt, batch=batch)
    return enrich(receipt, doc)


def reset_layout(bridge, receipt, *, batch=4):
    if isinstance(receipt, (str, Path)):
        receipt = read(Path(receipt))
    result = step(bridge, receipt, "reset", batch=batch)
    while result["state"] == "restoring":
        result = step(bridge, result, batch=batch)
    return result
