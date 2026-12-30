"""Validate host visual observations against a single WorldStudio cast, never a planned tier."""

from __future__ import annotations

from .arena_link import _angle, _close, _point
from .schema import number, require
from .trace_tracks import fields, vector


def observations(report, doc):
    fields(
        doc, "format placementRevision clockRevision sourceRevision instance frames synthetic", "arena draws"
    )
    require(doc.get("format") == "entitystudio.arena-draws/1", "Expected entitystudio.arena-draws/1")
    for k in ("placementRevision", "clockRevision", "sourceRevision"):
        require(doc[k] == report[k], f"Stale {k}")
    require(doc.get("synthetic", False) is False, "Synthetic frames cannot supply actual LOD")
    identity = report["identity"]
    for k in ("actor", "cast", "dimension", "startGameTime"):
        require(doc["instance"][k] == identity[k], "Wrong instance " + k)
    samples = {f["skillTick"]: f for f in report["frames"]}
    cameras = {c["distance"]: c for c in report["scene"]["cameras"]}
    records = []
    seen = set()
    require(isinstance(doc["frames"], list) and doc["frames"], "Expected captured frames")
    for row in doc["frames"]:
        t, d = row["tick"], row["distance"]
        number(t, 0, 12000, "capture tick", integer=True)
        require(d in cameras and t in samples and (t, d) not in seen, "Unknown or duplicate shot")
        seen.add((t, d))
        s = row["shot"]
        context = s["context"]
        require(
            s["dimension"] == context["dimension"] == identity["dimension"]
            and context["caseTick"] == t
            and context["gameTime"] == identity["startGameTime"] + t,
            "Wrong dimension or cast time",
        )
        c = cameras[d]["camera"]
        scene = report["scene"]
        require(s["dayTime"] % 24000 == scene["dayTime"], "Arena day time drift")
        require(
            (s["rain"], s["thunder"]) == (scene["weather"] != "clear", scene["weather"] == "thunder"),
            "Arena weather drift",
        )
        require(s["cameraMode"] == "free", "Expected a free camera")
        _point(s["worldEye"], c["worldPos"], "camera eye")
        _angle(s["yaw"], c["yaw"], "camera yaw")
        _close(s["pitch"], c["pitch"], "camera pitch", 2e-5)
        for k in ("fov", "worldFov"):
            _close(s[k], c["fov"], k, 2e-5)
        require(
            [s["width"], s["height"]] == report["views"][cameras[d]["id"]]["resolution"], "Resolution drift"
        )
        subject = s["entities"]["subject"]
        visual = subject["visual"]
        require(
            subject["uuid"] == identity["actor"] and visual["cast"] == identity["cast"], "Wrong actor or cast"
        )
        expected = samples[t]
        require(
            visual["skillTick"] == t
            and visual["clip"] == expected["clip"]
            and visual["localTick"] == expected["clipTick"],
            "Action clock drift",
        )
        require(
            s["frame"] is not None
            and s["renderFrame"] == s["frame"] == visual["bridgeFrame"]
            and visual["frame"] is not None
            and visual["frame"] == visual["renderedFrame"],
            "Stale draw frame",
        )
        _close(visual["partialTick"], expected["partial"], "partialTick")
        number(visual.get("lod"), 0, 255, "observed lod", integer=True)
        number(visual.get("packedLight"), 0, 2**31 - 1, "packedLight", integer=True)
        # GameBridge's subject.pos is relative to the experiment platform.
        # TakeLens.draw.feet and the optional host callback use absolute world points.
        draw = subject.get("draw") or {}
        if draw:
            require(
                draw["frame"] == s["frame"]
                and draw["uuid"] == identity["actor"]
                and not draw.get("invisible"),
                "Wrong or hidden draw",
            )
        feet = draw.get("feet", visual.get("feet"))
        yaw = draw.get("bodyYaw", visual.get("bodyYaw"))
        require(feet is not None and yaw is not None, "Expected draw.feet and bodyYaw or host equivalents")
        _point(feet, scene["anchors"]["boss"], "root")
        _angle(yaw, scene["bossYaw"], "bodyYaw")
        record = {
            "skillTick": t,
            "distance": d,
            "gameTime": context["gameTime"],
            "bridgeFrame": s["frame"],
            "renderedFrame": visual["renderedFrame"],
            "level": visual["lod"],
            "source": "host.visual",
            "feet": feet,
            "bodyYaw": yaw,
            "clip": visual["clip"],
            "clipTick": visual["localTick"],
            "packedLight": visual["packedLight"],
        }
        if visual.get("poseTick") is not None:
            number(visual["poseTick"], 0, 12000, "draw poseTick")
            record["poseTick"] = visual["poseTick"]
            record["poseDelta"] = visual["poseTick"] - expected["poseTick"]
        if "mouthWorld" in visual:
            record["mouthWorld"] = vector(visual["mouthWorld"], "mouthWorld")
            record["mouthDelta"] = [a - b for a, b in zip(record["mouthWorld"], expected["mouth"]["world"])]
        records.append(record)
    return records
