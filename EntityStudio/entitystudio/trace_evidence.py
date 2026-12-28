"""Import cast-scoped, normalized observations. No assumption that overlap means damage."""

from __future__ import annotations

import math
from collections import defaultdict

from .geometry import add, dot, scaled
from .schema import number, require, revision
from .timeline import SHAPES
from .trace_tracks import fields, vector

INPUT = "entitystudio.combat-trace-input/1"
IDENTITY = ("actor", "cast", "dimension", "startGameTime")
OUTCOMES = {"hit", "outside", "cover", "height", "rejected", "blocked", "immune", "miss", "unknown"}


def region(src):
    """Read a normalized world shape or a StudioDebug.timeline contact object."""
    require(isinstance(src, dict), "Missing server region")
    if "shapePx" in src:
        require(src.get("space") == "world" and src.get("units") == "block", "Expected a world-space contact")
        anchor, spec = src["anchor"], src["shapePx"]
        kind = src["kind"]
        dst = {
            "kind": kind,
            "pos": anchor["position"],
            "axes": [anchor[k] for k in ("right", "up", "forward")],
        }
        if kind == "sweep":
            dst["path"] = src["path"]
        for key in SHAPES[kind] - {"history", "samples"}:
            value = spec[key]
            dst[key] = scaled(value, 1 / 16) if key == "size" else value if key == "angle" else value / 16
        src = dst
    kind = src.get("kind")
    require(kind in SHAPES, "Unknown server region kind")
    fields(src, "kind pos axes size path radius height length angle", "server region")
    pos = vector(src.get("pos"), "region.pos")
    axes = src.get("axes")
    if axes is None and kind in ("sweep", "sphere"):
        axes = [[1, 0, 0], [0, 1, 0], [0, 0, 1]]
    require(isinstance(axes, list) and len(axes) == 3, "Expected region.axes")
    for i, axis in enumerate(axes):
        vector(axis, "axis")
        require(
            abs(math.hypot(*axis) - 1) < 1e-4 and all(abs(dot(axis, a)) < 1e-4 for a in axes[:i]),
            "Expected orthonormal region axes",
        )
    shape = {"pos": pos, "axes": axes, "kind": kind}
    for key in SHAPES[kind] - {"history", "samples"}:
        value = src.get(key)
        if key == "size":
            require(all(n > 0 for n in vector(value, "region.size")), "Invalid region.size")
        else:
            number(value, 1e-8, 360 if key == "angle" else 1e5, key)
        shape[key] = value
    if "length" in shape:
        shape["tip"] = add(pos, scaled(axes[2], shape["length"]))
    if kind == "sweep":
        path = src.get("path")
        require(isinstance(path, list) and 1 <= len(path) <= 4096, "Invalid server sweep")
        shape["path"] = [vector(p, "path point") for p in path]
        require(math.dist(path[-1], pos) <= 1e-4, "Server sweep must end at pos")
    return shape


def merge(plan, captures, data, clip, length, volume):
    cfg = dict(plan)
    identity = None
    overrides = set()
    events = defaultdict(list)
    seen = set()
    warnings = []
    for doc in captures:
        fields(
            doc,
            "format entity revision animation actor cast dimension startGameTime movement players server hits vfx bones sockets synthetic",
            "capture",
        )
        require(
            doc.get("format") == INPUT and doc.get("entity") == data["id"] and doc.get("animation") == clip,
            "Capture schema, entity or animation mismatch",
        )
        if "revision" in doc:
            require(doc["revision"] == revision(data), "Capture source revision mismatch")
        elif "unverifiedRevision" not in warnings:
            warnings.append("unverifiedRevision")
        require(type(doc.get("synthetic", False)) is bool, "Expected synthetic boolean")
        if doc.get("synthetic") and "synthetic" not in warnings:
            warnings.append("synthetic")
        for k in ("actor", "dimension"):
            require(isinstance(doc.get(k), str) and doc[k], "Missing " + k)
        require(type(doc.get("cast")) in (str, int) and str(doc["cast"]), "Missing cast")
        number(doc.get("startGameTime"), 0, 2**53 - 1, "startGameTime", integer=True)
        key = {k: doc[k] for k in IDENTITY}
        require(
            identity is None or identity == key, "Cannot merge different casts, actors, dimensions or clocks"
        )
        identity = key
        for k in ("movement", "players"):
            if k in doc:
                require(k not in overrides, "Duplicate recorded " + k)
                overrides.add(k)
                if k == "players":
                    cfg.pop("player", None)
                cfg[k] = doc[k]
        valid_bones = {b["name"] for b in data["bones"]}
        for k in ("server", "hits", "vfx", "bones", "sockets"):
            rows = doc.get(k, [])
            require(isinstance(rows, list) and len(rows) <= 12000, "Invalid " + k + " records")
            for row in rows:
                require(
                    isinstance(row, dict) and ("tick" in row) != ("gameTime" in row),
                    "Supply tick or gameTime",
                )
                if "gameTime" in row:
                    number(row["gameTime"], 0, 2**53 - 1, "gameTime")
                    t = row["gameTime"] - key["startGameTime"]
                else:
                    t = row["tick"]
                number(t, 0, length, "observation tick")
                t = round(t, 9)
                obs = {"kind": k}
                if k == "hits":
                    fields(row, "tick gameTime player result damage", "hit")
                    require(
                        isinstance(row.get("player"), str) and row.get("result") in OUTCOMES,
                        "Invalid hit record",
                    )
                    if "damage" in row:
                        number(row["damage"], 0, 1e12, "damage")
                    obs.update(player=row["player"], result=row["result"], damage=row.get("damage"))
                elif k == "server":
                    fields(row, "tick gameTime volume region", "server")
                    require(row.get("volume") == volume, "Server volume mismatch")
                    obs["shape"] = region(row.get("region"))
                elif k == "bones":
                    fields(row, "tick gameTime bone position", k)
                    require(row.get("bone") in valid_bones, "Unknown recorded bone")
                    obs.update(bone=row["bone"], position=vector(row.get("position")))
                else:
                    fields(row, "tick gameTime socket position" + (" follow" if k == "vfx" else ""), k)
                    socket = row.get("socket")
                    require(
                        socket in ("$aim", "$root") or socket in data.get("sockets", {}), "Unknown VFX socket"
                    )
                    require(type(row.get("follow", True)) is bool, "Expected follow boolean")
                    obs.update(
                        socket=socket, position=vector(row.get("position")), follow=row.get("follow", True)
                    )
                ident = (t, k, obs.get("player"))
                if k == "server":
                    require(ident not in seen, "Duplicate server region at tick")
                seen.add(ident)
                events[t].append(obs)
    return cfg, events, {"identity": identity, "overrides": sorted(overrides), "warnings": warnings}
