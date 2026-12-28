"""Time-aligned model, moving socket, attack region, player and recorded-contact review."""

from __future__ import annotations

import math
from collections import Counter
from functools import lru_cache
from itertools import pairwise, product
from pathlib import Path

from . import geometry, trace_evidence
from .geometry import add, clean, mul, scaled
from .motion_check import _obb
from .pose import matrices, rotation, transform
from .schema import number, require, revision, validate
from .timeline import AIM, ROOT, sample_tick, schedule
from .trace_collision import box_axes, first_contact, intersects, touching
from .trace_tracks import RootTrack, fields, players, vector

FORMAT = "entitystudio.combat-trace/1"
POLICIES = ("legacy", "center", "aabb", "swept", "custom")


def _map(clock, t, *, inverse=False):
    if clock["hit"] is None:
        return t
    old = (clock["poseHit"], clock["poseLength"])
    new = (clock["hit"], clock["length"])
    return sample_tick(t, *new, *old) if inverse else sample_tick(t, *old, *new)


def _anchor(data, name, world, origin, yaw_axes, aim):
    p, basis = geometry.binding(data, name, world)
    pos = aim if name == AIM and aim is not None else add(origin, scaled(transform(yaw_axes, p), 1 / 16))
    axes = mul(yaw_axes, basis)
    return {"pos": clean(pos), "axes": [clean(a) for a in axes], "forward": clean(axes[2])}


def _history_sampler(data, clip, clock, track, socket):
    # Only cache local socket coordinates. Freezing the current root and replaying
    # the real roots must share the same authored curve, including retimed poses.
    @lru_cache(maxsize=16384)
    def local(pose):
        return geometry.at(data, clip, pose, socket)[0]

    def point(pose, root):
        pos, yaw, aim = root
        if socket == AIM and aim is not None:
            return clean(aim)
        p = transform(rotation([0, -yaw, 0]), local(pose))
        return clean(add(pos, scaled(p, 1 / 16)))

    def sample(v, pose, root, anchor):
        start = max(v.get("start", 0), pose - v["history"])
        steps = math.ceil((pose - start) * v["samples"])
        times = []
        moving = []
        frozen = []
        for i in range(steps):
            u = start + (pose - start) * i / steps
            t = _map(clock, u, inverse=True)
            times.append(t)
            moving.append(point(u, track.at(t)))
            frozen.append(point(u, root))
        times.append(_map(clock, pose, inverse=True))
        moving.append(anchor["pos"])
        frozen.append(anchor["pos"])
        return times, moving, frozen

    return sample


def _path_error(first, second):
    """Maximum vertex-to-polyline distance in both directions (different sample rates)."""

    def directed(a, b):
        if len(b) == 1:
            return max(math.dist(p, b[0]) for p in a)
        return max(min(math.dist(p, geometry.nearest_segment(p, x, y)) for x, y in pairwise(b)) for p in a)

    return round(max(directed(first, second), directed(second, first)), 7)


def _extent_error(a, b):
    """Symmetric landmark offsets in blocks, excluding the separate anchor drift."""

    def offsets(s):
        kind = s["kind"]
        if kind == "box":
            return [
                transform(s["axes"], [x * d / 2 for x, d in zip(signs, s["size"])])
                for signs in product((-1, 1), repeat=3)
            ]
        if kind in ("capsule", "ray"):
            return [scaled(s["axes"][2], s["length"])]
        if kind in ("cylinder", "sector"):
            tips = [scaled(s["axes"][1], sign * s["height"] / 2) for sign in (-1, 1)]
            if s.get("angle", 360) < 360:
                arc = math.radians(s["angle"]) / 2
                for angle in (-arc, 0, arc):
                    tips.append(
                        scaled(transform(s["axes"], [math.sin(angle), 0, math.cos(angle)]), s["radius"])
                    )
            return tips
        return []

    x, y = offsets(a), offsets(b)
    if not x:
        return 0
    return round(
        max(max(min(math.dist(p, q) for q in second) for p in first) for first, second in ((x, y), (y, x))), 7
    )


def _frame(data, clock, track, v, bones, sockets, history, t, events):
    pose = min(clock["poseLength"], round(_map(clock, t), 10))
    for boundary in (v.get("start"), v.get("end")):
        if boundary is not None and abs(_map(clock, boundary, inverse=True) - t) < 1e-9:
            pose = boundary
    origin, yaw, aim = root = track.at(t)
    basis = rotation([0, -yaw, 0])
    world = matrices(data, clock["clip"], pose)
    rig = []
    parts = []
    for b in data["bones"]:
        name = b["name"]
        pos, axes = world[name]
        joint = add(origin, scaled(transform(basis, pos), 1 / 16))
        oriented = [scaled(a, 1 / 16) for a in mul(basis, axes)]
        rig.append([clean(joint), *[clean(a) for a in oriented]])
        if name in bones:
            parts.extend((name, i, _obb((joint, oriented), box)) for i, box in enumerate(b["boxes"]))
    anchors = {key: _anchor(data, key, world, origin, basis, aim) for key in sockets}
    anchor = anchors[v["socket"]]
    shape = None
    frozen = None
    worst = None
    if v.get("start", 0) <= pose <= v.get("end", clock["poseLength"]):
        shape = geometry.shape_at(data, v, anchor, clock["stage"])
        if v["kind"] == "sweep":
            times, path, frozen = history(v, pose, root, anchor)
            shape["path"] = path
            shape["times"] = times
            idx = max(range(len(times)), key=lambda i: math.dist(path[i], frozen[i]))
            worst = {
                "tick": t,
                "pathTick": round(times[idx], 9),
                "distance": round(math.dist(path[idx], frozen[idx]), 7),
                "moving": path[idx],
                "legacy": frozen[idx],
            }
    for e in events:
        if e["kind"] in ("vfx", "sockets"):
            e["error"] = (
                round(math.dist(e["position"], anchors[e["socket"]]["pos"]), 7) if e["follow"] else None
            )
        if e["kind"] == "bones":
            joint = add(origin, scaled(transform(basis, world[e["bone"]][0]), 1 / 16))
            e["error"] = round(math.dist(e["position"], joint), 7)
        if e["kind"] == "server":
            e["anchorError"] = round(math.dist(e["shape"]["pos"], anchor["pos"]), 7)
            e["shapeMismatch"] = not shape or shape["kind"] != e["shape"]["kind"]
            if not e["shapeMismatch"]:
                observed = e["shape"]
                e["sizeError"] = max(
                    [_extent_error(shape, observed)]
                    + [abs(shape[k] - observed[k]) for k in ("radius", "height", "length") if k in shape]
                    + [abs(a - b) for a, b in zip(shape.get("size", []), observed.get("size", []))]
                )
                if shape["kind"] == "sweep":
                    e["pathError"] = _path_error(shape["path"], observed["path"])
    frame = {
        "tick": t,
        "poseTick": pose,
        "position": origin,
        "yaw": yaw,
        "rig": rig,
        "sockets": anchors,
        "shape": shape,
        "legacyPath": frozen,
        "pathError": worst,
        "observations": events,
        "damageCue": t == clock["hit"],
        "contacts": {},
    }
    return frame, parts


def _paired_entry(shape, track):
    """Synchronized sweep, intersecting with where the victim was, not where it ended."""
    from bisect import bisect_left, bisect_right

    radius = shape["radius"]
    times, path = shape["times"], shape["path"]
    for i, (a, b) in enumerate(pairwise(times)):
        breaks = track.times[bisect_right(track.times, a) : bisect_left(track.times, b)]
        p = path[i]
        for stop in [*breaks, b]:
            q = (
                path[i + 1]
                if stop == b
                else [x + (y - x) * (stop - times[i]) / (b - times[i]) for x, y in zip(path[i], path[i + 1])]
            )
            u = first_contact(p, q, radius, track.at(a), track.at(stop, before=True))
            if u is not None:
                return a + (stop - a) * u
            p, a = q, stop
    if first_contact(path[-1], path[-1], radius, track.at(times[-1])) is not None:
        return times[-1]
    return None


def _contact(track, frame, parts, policy, server, hits, last_contact):
    t = frame["tick"]
    box = track.at(t)
    target = box_axes(box)
    part = next(([name, i] for name, i, obb in parts if touching(obb, target)), None)
    if part:
        last_contact[track.name] = (t, part)
    shape = frame["shape"]
    legacy = dynamic = covered = instant = False
    entry = None
    if shape:
        dynamic = geometry.contains(shape, target[0])
        covered = intersects(shape, box)
        if shape["kind"] == "sweep":
            legacy = geometry.contains({**shape, "path": frame["legacyPath"]}, target[0])
            instant = first_contact(shape["pos"], shape["pos"], shape["radius"], box) is not None
            entry = _paired_entry(shape, track)
        else:
            legacy = dynamic
            instant = covered
            if shape.get("feetTest"):
                # StudioMob's unbound skill checks the victim's feet, not its center.
                x, y, z = shape["pos"]
                p = target[0]
                legacy = (p[0] - x) ** 2 + (p[2] - z) ** 2 <= shape["radius"] ** 2 + 1e-7 and abs(
                    box[1] - y
                ) <= shape["height"] / 2
    server_box = intersects(server, box) if server else None
    checks = {
        "legacy": legacy,
        "center": dynamic,
        "aabb": covered,
        "swept": entry is not None if shape and shape["kind"] == "sweep" else None,
        "custom": server_box,
    }
    result = checks[policy]
    if policy == "swept" and not shape:
        result = False
    # A synchronized sweep remembers earlier touch. A player who already
    # passed through the weapon should not count as a new false positive.
    reference = part
    if policy == "swept" and shape and track.name in last_contact:
        when, previous = last_contact[track.name]
        if when >= shape["times"][0] - 1e-9:
            reference = previous
    reason = None
    if result is not None and result != (reference is not None):
        reason = "modelOnly" if reference else "volumeOnly"
    # Only compare explicit geometric exclusions and successful hits. Cover,
    # immunity and generic rejections are not evidence of a geometry error.
    disagreement = any(
        (h["result"] == "hit" and result is False)
        or (h["result"] in ("outside", "height") and result is True)
        for h in hits
    )
    return {
        "box": clean(box),
        "part": part,
        "referencePart": reference,
        "instant": instant,
        **checks,
        "selected": result,
        "entry": None if entry is None else round(entry, 9),
        "issue": reason,
        "outcomeDiff": disagreement,
        "serverCenter": geometry.contains(server, target[0]) if server else None,
        "hits": hits,
    }


def _summary(frames, player, policy):
    rows = [f["contacts"][player] for f in frames]
    counts = Counter()
    intervals = []
    last = None
    first_model = first_region = first_hit = None
    for f, row in zip(frames, rows):
        t = f["tick"]
        if first_model is None and row["part"]:
            first_model = t
        if first_region is None and row["selected"]:
            first_region = row["entry"] if policy == "swept" else t
        if first_hit is None and any(h["result"] == "hit" for h in row["hits"]):
            first_hit = t
        if row["selected"] is None:
            counts["unknown"] += 1
        if row["part"]:
            counts["model"] += 1
        if row["selected"]:
            counts["covered"] += 1
        if row["legacy"] != row["center"]:
            counts["rootChangesDecision"] += 1
        if row["aabb"] != row["center"]:
            counts["boxChangesDecision"] += 1
        if row["custom"] is not None and row["custom"] != row["aabb"]:
            counts["serverGeometryDiff"] += 1
        if row["outcomeDiff"]:
            counts["outcomeDiff"] += 1
        for h in row["hits"]:
            counts["result." + h["result"]] += 1
        issue = row["issue"]
        if issue:
            counts[issue] += 1
            if last != issue:
                intervals.append({"kind": issue, "start": t, "part": row["referencePart"]})
            intervals[-1]["end"] = t
        last = issue
    return {
        "id": player,
        "firstModel": first_model,
        "firstRegion": first_region,
        "firstServerHit": first_hit,
        "delay": round(first_region - first_model, 9) if None not in (first_region, first_model) else None,
        "counts": dict(counts),
        "intervals": intervals,
    }


def inspect(data, plan, *, captures=()):
    """Read-only combat inspection. Modeled policy results never populate real hit fields."""
    validate(data)
    fields(
        plan,
        "entity animation movement attack player players grid sampling stage hit duration tolerance",
        "plan",
    )
    require(plan.get("entity", data["id"]) in (data["id"], data["id"].split(":")[1]), "Plan entity mismatch")
    clip = plan.get("animation", data["attack"]["clip"])
    clock = schedule(
        data, clip, stage=plan.get("stage", 1), hit=plan.get("hit"), duration=plan.get("duration")
    )
    attack = plan.get("attack", {})
    fields(attack, "bones volume window policy children sockets", "attack")
    cue = next((e for e in clock["events"] if e["track"] == "combat" and e["action"] == "damage"), {})
    key = attack.get("volume", cue.get("volume"))
    if key is None and cue and not cue.get("volume"):
        key = "$default"
        v = {
            "kind": "cylinder",
            "role": "attack",
            "socket": AIM,
            "useAttackRadius": True,
            "height": 32 * data["attack"]["vertical"],
            "start": clock["poseHit"],
            "end": clock["poseHit"],
            "feetTest": True,
        }
    else:
        require(key in data.get("volumes", {}), "Select an authored attack.volume")
        v = data["volumes"][key]
    require(v.get("clip", clip) == clip, "Volume belongs to another animation")
    policy = attack.get("policy", "aabb")
    require(policy in POLICIES, "Unknown attack policy")
    require(policy != "swept" or v["kind"] == "sweep", "swept requires a sweep volume")
    cfg, events, meta = trace_evidence.merge(plan, captures, data, clip, clock["length"], key)
    default_bone = data.get("sockets", {}).get(v["socket"], {}).get("bone")
    requested = attack.get("bones", [default_bone])
    require(
        isinstance(requested, list) and requested and set(requested) <= {b["name"] for b in data["bones"]},
        "Select valid attack.bones (required for $aim and $root)",
    )
    names = set(requested)
    require(type(attack.get("children", True)) is bool, "children must be boolean")
    if attack.get("children", True):
        for b in data["bones"]:
            if b["parent"] in names:
                names.add(b["name"])
    part_count = sum(len(b["boxes"]) for b in data["bones"] if b["name"] in names)
    require(part_count, "Attack bones have no geometry")
    extra = attack.get("sockets", [])
    require(
        isinstance(extra, list) and set(extra) <= {ROOT, AIM, *data.get("sockets", {})},
        "Unknown attack sockets",
    )
    sockets = {v["socket"], *extra}
    for obs in events.values():
        sockets.update(e["socket"] for e in obs if e["kind"] in ("vfx", "sockets"))
    track = RootTrack(cfg.get("movement", [{"tick": 0, "position": [0, 0, 0], "yaw": 0}]), clock["length"])
    targets, cells = players(cfg, clock["length"])
    ids = {p.name for p in targets}
    require(
        all(e["player"] in ids for rows in events.values() for e in rows if e["kind"] == "hits"),
        "Hit for unknown player",
    )
    sampling = cfg.get("sampling", {})
    fields(sampling, "substeps", "sampling")
    steps = sampling.get("substeps", 8)
    number(steps, 1, 64, "substeps", integer=True)
    tolerance = cfg.get("tolerance", 0.1)
    number(tolerance, 0, 100, "tolerance")
    active = [_map(clock, t, inverse=True) for t in (v.get("start", 0), v.get("end", clock["poseLength"]))]
    start, end = vector(attack.get("window", active), "window", 2)
    require(0 <= start <= end <= clock["length"], "Window outside scheduled clip")
    require((end - start) * steps <= 12000, "Narrow the trace window")
    times = {start, end, *active, *track.times, *events}
    times.update(e["tick"] for e in clock["events"])
    for p in targets:
        times.update(p.times)
    times.update(i / steps for i in range(math.ceil(start * steps), math.floor(end * steps) + 1))
    times = sorted({round(x, 9) for x in times if start - 1e-9 <= x <= end + 1e-9})
    require(
        len(times) * len(data["bones"]) <= 300000
        and len(times) * len(targets) <= 150000
        and len(times) * len(targets) * (part_count + v.get("samples", 1) * v.get("history", 1)) <= 4000000,
        "Trace too large. Reduce grid, window, substeps or bones.",
    )
    chosen = set(times)
    meta["outsideWindow"] = sum(len(rows) for t, rows in events.items() if t not in chosen)
    if meta["outsideWindow"]:
        meta["warnings"].append("observationsOutsideWindow")
    if key != "$default" and key != cue.get("volume"):
        meta["warnings"].append("reviewVolumeDiffersFromDamageCue")
    if v["socket"] == AIM and "aim" not in track.frames[0]:
        meta["warnings"].append("estimatedAim")
    if "movement" in meta["overrides"] and (start < track.times[0] or end > track.times[-1]):
        meta["warnings"].append("heldRootOutsideCapture")
    if "players" in meta["overrides"] and any(
        (start < p.times[0] or end > p.times[-1]) for p in targets if len(p.times) > 1
    ):
        meta["warnings"].append("heldPlayerOutsideCapture")
    if policy == "swept" and start > active[0] + 1e-9:
        meta["warnings"].append("partialSweepWindow")
    history = _history_sampler(data, clip, clock, track, v["socket"])
    frames = []
    last_contact = {}
    for t in times:
        frame, parts = _frame(data, clock, track, v, names, sorted(sockets), history, t, events.get(t, []))
        for name, anchor in frame["sockets"].items():
            if frames:
                prior = frames[-1]
                delta = geometry.sub(anchor["pos"], prior["sockets"][name]["pos"])
                anchor["velocity"] = clean(scaled(delta, 1 / (t - prior["tick"])))
            else:
                anchor["velocity"] = None
        server = next((e["shape"] for e in frame["observations"] if e["kind"] == "server"), None)
        hits = {}
        for e in frame["observations"]:
            if e["kind"] == "hits":
                hits.setdefault(e["player"], []).append(e)
        for target in targets:
            frame["contacts"][target.name] = _contact(
                target, frame, parts, policy, server, hits.get(target.name, []), last_contact
            )
        frames.append(frame)
    summaries = [_summary(frames, p.name, policy) for p in targets]
    worst = max((f["pathError"] for f in frames if f["pathError"]), key=lambda r: r["distance"], default=None)
    issues = Counter()
    for s in summaries:
        for issue in s["intervals"]:
            issues[issue["kind"]] += 1
        if s["counts"].get("serverGeometryDiff"):
            issues["serverGeometryDiff"] += 1
        if s["counts"].get("outcomeDiff"):
            issues["outcomeDiff"] += s["counts"]["outcomeDiff"]
    for f in frames:
        for o in f["observations"]:
            if (o.get("error") or 0) > tolerance:
                issues[{"vfx": "vfxDrift", "sockets": "socketDrift", "bones": "boneDrift"}[o["kind"]]] += 1
            if o.get("anchorError", 0) > tolerance:
                issues["serverDrift"] += 1
            if o.get("shapeMismatch") or max(o.get("sizeError", 0), o.get("pathError", 0)) > tolerance:
                issues["serverShapeDiff"] += 1
    if worst and worst["distance"] > tolerance:
        issues["legacyPathDrift"] += 1
    if policy == "custom" and any(s["counts"].get("unknown") for s in summaries):
        meta["warnings"].append("missingServerSamples")
    return {
        "format": FORMAT,
        "entity": data["id"],
        "revision": revision(data),
        "animation": clip,
        "volume": key,
        "policy": policy,
        "attackBones": sorted(names),
        "socket": v["socket"],
        "clock": clock,
        "window": [start, end],
        "substeps": steps,
        "activeWindow": active,
        "tolerance": tolerance,
        "evidence": meta,
        "frames": frames,
        "players": summaries,
        "grid": cells,
        "worstPath": worst,
        "issues": dict(issues),
    }


def register(sub):
    p = sub.add_parser(
        "combat-trace", help="Trace a moving attack against animated geometry, player AABBs and observations"
    )
    src = p.add_mutually_exclusive_group(required=True)
    src.add_argument("id", nargs="?")
    src.add_argument("--source", type=Path)
    p.add_argument("--plan", type=Path, required=True)
    p.add_argument("--capture", action="append", type=Path, default=[])
    p.add_argument("--out", type=Path)
    p.add_argument("--strict", action="store_true")


def load_plan(path):
    from .schema import read, unique

    if path.suffix.lower() not in (".yaml", ".yml"):
        return read(path)
    import yaml

    class Loader(yaml.SafeLoader):
        def construct_mapping(self, node, deep=False):
            return unique(self.construct_pairs(node, deep=deep))

    require(path.stat().st_size <= 4 * 1024 * 1024, "Plan exceeds 4 MiB")
    return yaml.load(path.read_text("utf-8-sig"), Loader=Loader)


def execute(a):
    from . import workspace
    from .schema import read
    from .trace_report import export

    data = read(a.source) if a.source else workspace.source(a.id)
    r = inspect(data, load_plan(a.plan), captures=[read(path) for path in a.capture])
    folder = export(data, r, a.out)
    return {
        "ok": not a.strict or not (r["issues"] or r["evidence"]["warnings"]),
        "samples": len(r["frames"]),
        "players": len(r["players"]),
        "issues": r["issues"],
        "evidence": r["evidence"],
        "worstPath": r["worstPath"],
        "report": str(folder / "index.html"),
        "results": str(folder / "results.json"),
        "csv": str(folder / "contacts.csv"),
    }
