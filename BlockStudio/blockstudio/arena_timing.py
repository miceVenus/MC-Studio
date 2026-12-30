"""Check the tick of the empty-to-wall transition without claiming a full combat test."""

from __future__ import annotations

import math
from pathlib import Path

from .arena import Arena, _world_arena
from .arena_check import READBACK, _compare_cast, _slot
from .common import StudioError, integer, items, mapping, number, require
from .markers import digest
from .state import pos
from .web_io import check, checked_path, context, read_doc


def _placement(arena, path):
    scene = read_doc(path, "world-arena-placement/1")
    # This checks the placement digest, orientation, anchors, scheduled patch and origin.
    placed = _world_arena(arena, scene, "dynamic", [arena.spec["wall_tick"]])
    check(
        "placement.json",
        "cover.placedRevision",
        placed["revision"],
        arena.revision,
        "Use the translated cover.json from the dynamic placement directory.",
        "arena_binding",
    )
    return scene


def _bound_capture(arena, scene, path, label):
    """GameBridge may measure a dynamic cast against the static wall after insertion."""
    data = read_doc(path)
    check(label, "original", scene["revision"], data["original"])
    variant = data["comparison"]
    require(variant in ("dynamic", "wall"), "Expected dynamic or wall comparison", "arena_binding")
    sibling = checked_path(path.parent, "observed/placement.json", label, "comparison")
    observed = read_doc(sibling, "world-arena-placement/1")
    check(label, "comparisonRevision", observed["revision"], data["comparisonRevision"])
    if variant == "dynamic":
        check(label, "original", scene["revision"], observed["revision"])
    else:
        for key in ("sourceRevision", "anchorRevision", "dayTime", "weather", "chunks", "bounds", "rays"):
            check(label, key, scene[key], observed[key])
    _world_arena(arena, observed, variant, [0])
    check(label, "cover.placedRevision", arena.revision, observed["cover"]["placedRevision"])
    for key in ("session", "instanceId", "layoutSha256", "revision"):
        value = data["layout"][key]
        require(isinstance(value, str) and value.strip(), "Missing layout identity", "arena_binding", at=key)
    index = checked_path(path.parent, "capture/readback/index.json", label, "capture")
    return data, observed, index


def _check_sample(data, frame, stamp, scene, positions, label):
    """Compare the independent slot and ray checks with the frozen tiles at this same tick."""
    check(label, "instance", stamp["instance"], data["instance"])
    sample = data["sample"]
    for key in ("tick", "gameTime"):
        check(label, "sample." + key, frame[key], sample[key])
    gate = _slot(sample, positions)
    check(label, "sample.slot", len(positions), len(gate))
    for cell in frame["slot"]:
        check(label, f"sample.slot.{cell['cell']}", cell["state"], gate[tuple(cell["cell"])])
    probe = sample["probe"]
    for key in ("seed", "dimension", "dayTime", "weather"):
        check(label, "probe." + key, scene[key], probe[key])
    check(label, "probe.gameTime", stamp["gameTime"], probe["gameTime"])
    if "first" in frame and frame.get("endpoint") is not None:
        beam = probe["rays"]["beam"]
        check(label, "beam.status", "blocked" if frame["first"] is not None else "clear", beam["status"])
        check(label, "beam.at", frame["first"], beam.get("at"))
        require(
            math.dist(frame["endpoint"], beam["end"]) <= 1e-5,
            "Independent clip endpoints disagree",
            "arena_ray",
            tick=frame["tick"],
        )
    center = probe["rays"].get("center", {}).get("status")
    if center in ("clear", "blocked"):
        frame["center_clear"] = center == "clear"


def _snapshots(arena, scene, paths):
    """Read the original hashed tiles via WorldStudio, never the design or mismatch examples."""
    require(
        scene is not None, "Provide the dynamic placement.json with the frozen snapshots.", "arena_binding"
    )
    require(1 <= len(items(paths)) <= 256, "Provide 1 to 256 frozen snapshot indexes", "limit")
    try:
        from WorldStudio.arena_review import recorded
    except ImportError as exc:
        raise StudioError(
            "arena_dependency",
            "Use MC Studio with WorldStudio for raw tiles, or supply a blockstudio.arena-readback/1 file.",
        ) from exc

    with context("placement.json"):
        x, y, z, u, v, w = scene["bounds"]
        sizes = [integer(hi) - integer(lo) + 1 for lo, hi in ((x, u), (y, v), (z, w))]
        require(
            min(sizes) > 0 and max(sizes) <= 256 and math.prod(sizes) <= 65536,
            "Invalid arena bounds",
            "limit",
        )
        require(1 <= len(items(scene["chunks"])) <= 256, "Invalid arena chunk count", "limit")
    positions = [tuple(arena.world(p)) for p, _ in arena.slot]
    frames = []
    binding = None
    unloaded = {}
    indices = {}
    comparisons = {}
    for i, path in enumerate(paths):
        label = f"snapshots[{i}]"
        with context(
            label, hint="Use one frozen capture per tick, with the same placement and cast instance."
        ):
            index, observed, link = Path(path), scene, None
            if index.name == "binding.json":
                link, observed, index = _bound_capture(arena, scene, index, label)
            cells, missing, stamp, meta = recorded(index, observed)
            who = mapping(stamp["instance"])
            scope = stamp["scope"]
            for key in ("dayTime", "weather"):
                check(label, "arena." + key, scene[key], stamp[key], "Keep the arena environment fixed.")
            identity = {
                "instance": who,
                "scope": scope,
                "layout": link["layout"] if link else None,
                **{k: meta[k] for k in ("mods", "dimension", "policy")},
            }
            if binding is None:
                binding = identity
            check(
                label,
                "cast",
                digest(binding),
                digest(identity),
                "Keep the same actor, cast, start clock and environment.",
                "arena_binding",
            )
            t = integer(stamp["skillTick"], 0, 36000)
            indices[t] = meta["indexRevision"]
            if missing:
                unloaded[t] = missing
            frame = {
                "tick": t,
                "gameTime": stamp["gameTime"],
                "slot": [{"cell": list(p), "state": cells[p]} for p in positions if p in cells],
            }
            # A column prediction is not an observed clip. Unknown and absent readings stay missing.
            beam = stamp.get("rays", {}).get("beam")
            if t >= arena.spec["lock_tick"] and beam and beam.get("status") != "unknown":
                require(beam["status"] in ("blocked", "clear"), "Unexpected beam status", "arena_ray")
                if beam["status"] == "blocked":
                    if beam.get("at") is not None:
                        frame["first"] = list(pos(beam["at"]))
                else:
                    require("at" not in beam, "Clear ray cannot carry a collision cell", "arena_ray")
                    frame["first"] = None
                if "end" in beam:
                    frame["endpoint"] = beam["end"]
            if link is not None:
                _check_sample(link, frame, stamp, scene, positions, label)
                comparisons[t] = observed["revision"]
            frames.append(frame)
    readback = {
        "format": READBACK,
        "source": "server" if binding["scope"] == "worldprobe" else "synthetic",
        "id": arena.spec["id"],
        "revision": arena.revision,
        "variant": "dynamic",
        "instance": binding["layout"]["instanceId"]
        if binding["layout"]
        else "world:" + digest(binding["instance"]),
        **{k: binding["instance"][k] for k in ("actor", "cast", "startGameTime", "dimension")},
        "frames": frames,
    }
    provenance = {
        "snapshot_scope": binding["scope"],
        "index_revisions": {str(t): indices[t] for t in sorted(indices)},
    }
    if comparisons:
        provenance["comparison_revisions"] = {str(t): comparisons[t] for t in sorted(comparisons)}
    return readback, unloaded, provenance


def check_arena_timing(
    source, readback=None, *, placement=None, snapshots=None, tolerance=0.0001, require_server=False
):
    """Check the tick before, at and after insertion. Supply a cast record or WorldStudio frozen indexes."""
    require(
        (readback is None) != (snapshots is None), "Supply exactly one of readback or snapshots", "arguments"
    )
    require(0 <= number(tolerance) <= 0.25, "Use 0 to 0.25 blocks of endpoint tolerance", "arena_tolerance")
    require(type(require_server) is bool, "require_server must be a boolean", "arguments")
    arena = Arena(source)
    tick = arena.spec["wall_tick"]
    require(tick < 36000, "The tick after insertion must fit within 36000 cast ticks", "arena_tick")
    scene = _placement(arena, placement) if placement is not None else None
    unloaded = {}
    provenance = {}
    if snapshots is not None:
        data, unloaded, provenance = _snapshots(arena, scene, snapshots)
    else:
        data = read_doc(readback, READBACK) if isinstance(readback, (str, Path)) else mapping(readback)
    window = [tick - 1, tick, tick + 1]
    result = _compare_cast(
        arena, data, tolerance, window=window, unloaded=unloaded, require_server=require_server
    )
    result["require_server"] = require_server
    if scene is not None:
        result["placement_revision"] = scene["revision"]
    result.update(provenance)
    return result
