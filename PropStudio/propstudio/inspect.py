"""Small agent replies, state-resolved geometry and an offline approximation of use rays.

Positions in a sample are local sixteenths after facing. The world-space socket conversion is
returned separately. A ray cannot authorize use. Reach, intervening neighbours, the inventory,
the actor, and mod permissions are the live server's responsibility.
"""

from __future__ import annotations

import math
from itertools import product

from studio_common import rig as pose

from .custom import condition
from .editing import field
from .motion import _base_box, matrices
from .templates import FACES, selector, turn
from .validation import FORMAT, array, choice, mapping, number, require, string, vector


def source_path(block):
    if block.origin.startswith("blocks."):
        return block.origin
    family, form = block.origin.split("/")
    return f"families.{family}.forms.{form}"


def details(block):
    return {
        "id": block.id,
        "path": source_path(block),
        "template": block.form,
        "name": block.zh,
        "level": block.report()["level"],
        "states": block.states,
        "components": sorted(block.components),
    }


def resolve(pack, key, state):
    local = string(key, "block").removeprefix(pack.ns + ":")
    require(local in pack.blocks, f"Unknown block {key}. Inspect the project first")
    block = pack.blocks[local]
    props = {**block.defaults, **condition({} if state is None else state, block.domains, "state")}
    return block, props


def inspect(project, block=None, *, path=None, state=None, offset=0, limit=32):
    source = mapping(project.document, "source")
    require(source.get("format") == FORMAT, f"Expected format {FORMAT}")
    result = {"ok": True, "namespace": source.get("namespace"), "revision": project.revision}
    if path is not None:
        require(block is None and state is None, "Choose either a source path or a compiled block")
        return {**result, "path": path, "value": field(source, path)}
    pack = project.compile()
    result.update(packRevision=pack.revision, warnings=pack.warnings[:20], warningCount=len(pack.warnings))
    if block is None:
        require(state is None, "Select a block before applying a state")
        number(limit, "limit", 1, 128, integer=True)
        number(offset, "offset", 0, len(pack.blocks), integer=True)
        data = list(pack.blocks.values())
        return {
            **result,
            "total": len(data),
            "offset": offset,
            "items": [details(b) for b in data[offset : offset + limit]],
            "states": sum(b.states for b in data),
            "families": sorted(source.get("families", {})),
            "textures": sorted(source.get("textures", {})),
            "next": offset + limit if offset + limit < len(data) else None,
        }
    b, props = resolve(pack, block, state)
    view = b.views.get(selector(props))
    slots = b.cfg.get("sockets", {})
    return {
        **result,
        **details(b),
        "properties": b.domains,
        "default": b.defaults,
        "state": props,
        "cost": b.report(),
        "physical": b.physical(props),
        "material": view.textures if view else b.textures,
        "behaviors": b.components,
        "clips": list(b.rig.get("clips", {})),
        "parts": b.rig.get("summary", []),
        "regions": b.cfg.get("regions", []),
        "sockets": slots,
        "cubes": [c["id"] for c in view.model] if view else [],
        "defaultAction": b.cfg.get("default_action", ""),
    }


def _round(values):
    return [round(v, 6) for v in values]


def _turn(coord, steps):
    return turn([*coord, *coord], steps)[:3]


def _bounds(boxes):
    return [min(b[i] for b in boxes) for i in range(3)] + [max(b[i] for b in boxes) for i in range(3, 6)]


def _hit(box, start, end):
    """First segment parameter intersecting an axis-aligned box, including an interior origin."""
    near, far = 0.0, 1.0
    for k in range(3):
        a, d = start[k], end[k] - start[k]
        if abs(d) < 1e-9:
            if not box[k] <= a <= box[k + 3]:
                return None
            continue
        low, high = sorted(((box[k] - a) / d, (box[k + 3] - a) / d))
        near, far = max(near, low), min(far, high)
        if near > far:
            return None
    return near


def _cast(ray, origin, hits):
    distance, name = min(((d, name) for d, name in hits if d is not None), default=(None, None))
    if distance is None:
        return {"hit": False}
    p = [a + (b - a) * distance for a, b in zip(*ray)]
    return {
        "hit": True,
        "element": name,
        "point": _round(p),
        "world": _round([a + b / 16 for a, b in zip(origin, p)]),
    }


def _clip_part(block, clip):
    # Each clip owns at least one bone, and two parts cannot drive the same bone.
    return next((p for p in block.rig.get("summary", []) if p["clip"] == clip), None)


def _events(part, opening):
    binding = part["collision"]
    name, length = part["name"], part["length"]
    threshold = binding["open_from"]
    return [
        {"event": "motion_start", "tick": 0, "part": name},
        {
            "event": "collision_commit",
            "part": name,
            "tick": threshold if opening else length - threshold + 1,
            "property": binding["property"],
            "value": opening,
        },
        {"event": "visual_open" if opening else "visual_closed", "tick": length, "part": name},
    ]


class Frame:
    def __init__(self, block, state, clip, tick, direction="open"):
        self.block = block
        self.rig = block.rig
        self.elapsed = tick
        self.closing = direction == "close"
        length = self.rig["clips"][clip]["length"] if clip else 0
        # Discrete collision samples hold the last whole server tick during partial frames.
        phase = length - int(tick) if self.closing else int(tick)
        if self.closing:
            tick = length - tick
        part = _clip_part(block, clip)
        self.binding = part.get("collision") if part else None
        if self.binding:
            opened = phase >= self.binding["open_from"]
            state = {**state, self.binding["property"]: str(opened).lower()}
        self.state = state
        self.view = block.views.get(selector(state))
        self.turns = (FACES.index(state.get("facing", "south")) - 2) if self.view else 0
        self.bones = self.rig.get("bones", {})
        self.matrices = matrices(self.rig, clip, tick) if self.rig else {}
        self.tick = tick
        self.clip = clip
        self.regions = [r for r in block.cfg.get("regions", []) if r["when"].items() <= state.items()]

    def world(self, v, bone=None):
        if bone:
            base = self.bones[bone]["pivot"]
            p, m = self.matrices[bone]
            v = pose.add(p, pose.transform(m, [a - b for a, b in zip(v, base)]))
        return _turn(v, self.turns)

    def local(self, v, bone=None):
        v = _turn(v, -self.turns)
        if bone:
            p, m = self.matrices[bone]
            v = pose.add(
                self.bones[bone]["pivot"], pose.transform(list(zip(*m)), [a - b for a, b in zip(v, p)])
            )
        return v

    def transformed(self, box, bone=None):
        corners = [self.world(p, bone) for p in product(*zip(box[:3], box[3:]))]
        return _round([min(c) for c in zip(*corners)] + [max(c) for c in zip(*corners)])

    def cube_hit(self, cube, ray):
        # Intersect the actual oriented cuboid. A world AABB overestimates the arc of a hinge.
        points = [self.local(p, cube["bone"]) for p in ray]
        if rotation := cube["rotation"]:
            pivot = rotation["origin"]
            axis = "xyz".index(rotation["axis"])
            angles = [0, 0, 0]
            angles[axis] = -rotation["angle"]
            inverse = pose.rotation(angles)
            scale = math.cos(math.radians(rotation["angle"])) if rotation["rescale"] else 1
            for i, p in enumerate(points):
                v = [(a - b) * (1 if k == axis else scale) for k, (a, b) in enumerate(zip(p, pivot))]
                points[i] = pose.add(pivot, pose.transform(inverse, v))
        return _hit(cube["box"], *points)

    def opened(self, part):
        spec = self.rig.get("parts", {}).get(part)
        return bool(
            spec
            and not self.closing
            and spec["mode"] == "toggle"
            and self.clip == spec["clip"]
            and self.tick == self.rig["clips"][self.clip]["length"]
        )

    def eligible(self, r):
        if r["action"] in ("take", "insert"):
            return self.opened(r["part"])
        if r["action"] == "inventory":
            key = self.block.components["inventory"].get("requires")
            return not key or self.opened(key)
        return True

    def ray(self, start, end):
        def first(boxes, a=start, b=end):
            return min((d for box in boxes if (d := _hit(box, a, b)) is not None), default=2.0)

        outline = first(self.block.physical(self.state)["boxes"])
        actions = []
        obstacle = 2.0
        if self.rig and self.regions:
            fixed = []
            for cube in self.view.model:
                if not cube["bone"]:
                    ranges = _base_box(cube)
                    fixed.append([lo for lo, hi in ranges] + [hi for lo, hi in ranges])
            obstacle = first(fixed, self.local(start), self.local(end))
        if outline <= 1 and not self.regions and self.block.cfg.get("default_action"):
            actions.append(
                (
                    outline,
                    {
                        "action": self.block.cfg["default_action"],
                        "part": self.block.cfg.get("default_part", ""),
                    },
                )
            )
        for r in self.regions:
            bone = r.get("bone")
            d = _hit(r["box"], self.local(start, bone), self.local(end, bone))
            if d is None or d > obstacle + 1e-6 or not self.eligible(r):
                continue
            if not self.rig:
                if outline > 1:
                    continue
                pt = [a + (b - a) * outline for a, b in zip(start, end)]
                if not all(
                    lo - 1e-4 <= x <= hi + 1e-4 for lo, x, hi in zip(r["box"], self.local(pt), r["box"][3:])
                ):
                    continue
                d = outline
            actions.append((d, r))
        if not actions:
            return {"hit": False, "blockedByBody": obstacle <= 1}
        nearest = min(d for d, r in actions)
        matches = [
            {k: r[k] for k in ("name", "action", "part") if k in r}
            for d, r in actions
            if abs(nearest - d) < 1e-7
        ]
        return {
            "hit": True,
            "point": _round([a + (b - a) * nearest for a, b in zip(start, end)]),
            "candidates": matches,
        }

    def sample(self, origin, ray):
        data = {"tick": self.elapsed}
        if self.binding or self.closing:
            data.update(phase=self.tick, state=self.state, physical=self.block.physical(self.state))
        sockets = {}
        for name, s in self.block.cfg.get("sockets", {}).items():
            p = self.world(s["pos"], s.get("bone"))
            sockets[name] = {"local": _round(p), "world": _round([a + b / 16 for a, b in zip(origin, p)])}
        data["sockets"] = sockets
        data["regions"] = {
            r["name"]: {
                "action": r["action"],
                "bounds": self.transformed(r["box"], r.get("bone")),
                "availableByPose": self.eligible(r),
            }
            for r in self.regions
        }
        by_part = {}
        if self.rig:
            for cube in self.view.model:
                if bone := cube["bone"]:
                    intervals = _base_box(cube)
                    box = [lo for lo, hi in intervals] + [hi for lo, hi in intervals]
                    by_part.setdefault(self.rig["owners"][bone], []).append(self.transformed(box, bone))
        data["partBounds"] = {name: _bounds(boxes) for name, boxes in by_part.items()}
        if ray:
            data["ray"] = self.ray(*ray)
            if self.binding:
                data["collisionRay"] = _cast(
                    ray, origin, ((_hit(b, *ray), i) for i, b in enumerate(self.view.collision))
                )
                data["modelRay"] = _cast(
                    ray, origin, ((self.cube_hit(cube, ray), cube["id"]) for cube in self.view.model)
                )
                data["blockingMismatch"] = data["collisionRay"]["hit"] != data["modelRay"]["hit"]
        return data


def _align(schedule, event, offset, length, samples, events):
    from studio_common.combat_clock import LIMIT, validate_schedule

    validate_schedule(schedule)
    require(isinstance(event, str) and event in schedule["events"], "Select a declared --event in --schedule")
    require(type(offset) is int, "Expected an integer --offset")
    start = schedule["events"][event] + offset
    require(0 <= start and start + length <= LIMIT, "Action interval outside the skill clock")
    instance = schedule["instance"]
    for row in [*events, *samples]:
        row["skillTick"] = start + row["tick"]
        row["gameTime"] = instance["startGameTime"] + row["skillTick"]
    return dict(
        skill=schedule["skill"],
        instance=instance,
        seed=schedule["seed"],
        revision=schedule["revision"],
        event=event,
        offset=offset,
        startTick=start,
        evidence="offline_prediction",
        hostOcclusion="not_measured",
        actualDamage="not_measured",
    )


def probe(
    project,
    block,
    *,
    state=None,
    clip=None,
    ticks=None,
    origin=None,
    ray=None,
    direction="open",
    schedule=None,
    event=None,
    offset=0,
):
    pack = project.compile()
    target, props = resolve(pack, block, state)
    origin = vector([0, 0, 0] if origin is None else origin, "origin", -30000000, 30000000)
    clips = target.rig.get("clips", {})
    if clip is None and len(clips) == 1:
        clip = next(iter(clips))
    if clip is not None:
        choice(clip, "clip", clips)
    choice(direction, "direction", ("open", "close"))
    part = _clip_part(target, clip)
    if direction == "close":
        require(part and part["mode"] == "toggle", "direction=close requires a toggle clip")
    length = clips[clip]["length"] if clip else 0
    events = _events(part, direction == "open") if part and "collision" in part else []
    if ticks is None:
        ticks = [0, length / 2, length] if length else [0]
        if events:
            switch = events[1]["tick"]
            ticks = sorted({*ticks, switch - 1, switch, min(length, switch + 1)})
    ticks = [number(t, "tick", 0, length) for t in array(ticks, "ticks", 1, 32)]
    if ray is not None:
        ray = [vector(pt, "ray", -512, 512) for pt in array(ray, "ray", 2, 2)]
        require(ray[0] != ray[1], "Use two distinct ray endpoints")
    frames = [Frame(target, props, clip, t, direction) for t in ticks]
    samples = [f.sample(origin, ray) for f in frames]
    require(
        schedule is not None or (event is None and offset == 0), "Supply --schedule with --event or --offset"
    )
    timing = {}
    if schedule is not None:
        timing["timeline"] = _align(schedule, event, offset, length, samples, events)
        if events and ray:
            # Compare both orderings at integer simulation boundaries. Do not infer host damage.
            for sample in samples:
                t = sample["tick"]
                if t != int(t):
                    continue
                before = Frame(target, props, clip, max(0, t - 1), direction).sample(origin, ray)
                sample["timerOrder"] = {
                    "beforeTimers": before["collisionRay"]["hit"],
                    "afterTimers": sample["collisionRay"]["hit"],
                }
    evidence = {}
    if events:
        props = {**props, part["collision"]["property"]: str(direction == "close").lower()}
        evidence = {
            "predictedEvents": events,
            "serverReadback": "not_measured",
            "collisionScope": "Unobstructed playback after each server tick. Model uses cuboids, ignoring texture alpha.",
        }
        if ray:
            evidence["firstSampledMismatch"] = min(
                (s["tick"] for s in samples if s["blockingMismatch"]), default=None
            )
    return {
        "ok": True,
        "revision": project.revision,
        "packRevision": pack.revision,
        "block": target.id,
        "state": props,
        "clip": clip,
        "direction": direction,
        **evidence,
        **timing,
        "clips": list(clips),
        "origin": origin,
        "physical": target.physical(props),
        "units": "local sixteenths after facing, world sockets in blocks",
        "scope": "Single block. Other parts at bind pose. Ray candidates do not check the world, actor, inventory or permissions.",
        "sweeps": {s["name"]: turn(s["sweep"], frames[0].turns) for s in target.rig.get("summary", [])},
        "frames": samples,
    }
