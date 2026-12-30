"""Join actual beam draw submissions and registered on/off/repeat photos. Never infer damage."""

import math
from pathlib import Path

from studio_common.exchange import digest, local
from studio_common.project import MB, read, sha

from .beam import _number, _point, _require
from .sight import measure_pixels

# HBX1 emits six sides with one side quad and two cap quads per side.
TUBE_VERTICES = 72


def compare(beam, capture):
    capture = Path(capture)
    doc = read(capture)
    _require(isinstance(doc, dict), "/", "capture object", type(doc).__name__)
    _require(doc.get("format") == "vfx-beam-capture/1", "/format", "vfx-beam-capture/1", doc.get("format"))
    if doc.get("revision") != beam.revision:
        return dict(status="stale", revision=beam.revision, captureRevision=doc.get("revision"))
    runtime = sha(beam.encode())
    if "runtimeHash" in doc and doc["runtimeHash"] != runtime:
        return dict(status="stale", runtimeHash=runtime, captureHash=doc["runtimeHash"])
    instance = doc.get("instance")
    _require(isinstance(instance, dict), "/instance", "cast identity", instance)
    for key in ("actor", "cast", "dimension", "startGameTime"):
        _require(key in instance, "/instance/" + key, "cast identity", None)
    base = _number(instance["startGameTime"], "/instance/startGameTime", 0, 2**53 - 1, True)
    source = doc.get("frames")
    _require(
        isinstance(source, list) and 1 <= len(source) <= 48, "/frames", "1 to 48 registered triples", None
    )
    frames = []
    jobs = []
    used = set()
    previous = -1
    for i, row in enumerate(source):
        path = f"/frames/{i}"
        _require(isinstance(row, dict), path, "frame", row)
        t = _number(row.get("tick"), path + "/tick", 0, 20000, True)
        _require(t > previous, path + "/tick", "ordered unique skill ticks", t)
        previous = t
        expected = beam.sample(t, detail=True)
        record = dict(
            tick=t,
            expectedPhase=expected["phase"],
            origin=expected["origin"],
            endpoint=expected["endpoint"],
            expectedVertices=TUBE_VERTICES * len(expected["lines"]),
            expectedWarningVertices=TUBE_VERTICES * expected["layers"].get("warning", 0),
            problems=[],
            missing=[],
            files=[],
        )
        frames.append(record)
        problems = record["problems"]
        missing = record["missing"]
        if not all(isinstance(row.get(key), dict) for key in ("on", "off", "repeat")):
            missing.append("camera triple")
            continue
        camera = row["on"].get("camera")
        _require(
            isinstance(camera, dict)
            and all(key in camera for key in ("eye", "yaw", "pitch", "fov", "view", "particles")),
            path + "/on/camera",
            "fixed camera and particle settings",
            camera,
        )
        paths = []
        for key in ("on", "off", "repeat"):
            obs = row[key]
            if (
                obs.get("camera") != camera
                or obs.get("muted") is not (key == "off")
                or obs.get("gameTime") != base + t
                or obs.get("sceneTick") != row["on"].get("sceneTick")
                or obs.get("cast") != instance["cast"]
            ):
                missing.append("camera/clock/control mismatch: " + key)
                continue
            file = local(capture.parent, obs.get("file"))
            _require(
                file not in used
                and file.suffix.lower() == ".png"
                and not any(c in str(file) for c in "\n\r\t")
                and file.stat().st_size <= 16 * MB
                and digest(file) == obs.get("sha256"),
                path + "/" + key,
                "distinct PNG with recorded digest",
                key,
            )
            used.add(file)
            paths.append(str(file))
            record["files"].append(obs["file"])
        if len(paths) != 3:
            continue
        jobs.append(("\t".join(paths), record))
        draw = row.get("draw")
        if not draw:
            if expected["lines"]:
                missing.append("client submission")
            continue
        _require(isinstance(draw, dict), path + "/draw", "client submission", draw)
        if (
            draw.get("gameTime") != base + t
            or draw.get("cast") != instance["cast"]
            or draw.get("tick") != t
            or draw.get("id") != beam.doc["id"]
        ):
            missing.append("wrong draw identity")
            continue
        record["vertices"] = _number(draw.get("vertices"), path + "/draw/vertices", 0, 2**31 - 1, True)
        record["warningVertices"] = _number(
            draw.get("warnings"), path + "/draw/warnings", 0, record["vertices"], True
        )
        record["drawEndpoint"] = draw.get("target")
        for field, actual in [("origin", "origin"), ("endpoint", "target")]:
            delta = math.dist(expected[field], _point(draw.get(actual), path + "/draw/" + actual))
            record[field + "Error"] = delta
            if delta > 1e-4:
                problems.append(field)
        errors = []
        for name, pos in zip(beam.inputs[2:], expected["inputs"][2:]):
            if name not in draw.get("sockets", {}):
                missing.append("socket " + name)
            else:
                errors.append(math.dist(pos, _point(draw["sockets"][name], path + "/draw/sockets/" + name)))
        if errors:
            record["socketError"] = max(errors)
            if max(errors) > 1e-4:
                problems.append("socket")
        if type(draw.get("budget")) is not bool:
            missing.append("vertex budget status")
        elif draw["budget"]:
            problems.append("vertex budget")
        if draw["warnings"] != record["expectedWarningVertices"]:
            problems.append("warning vertices")
        if draw["vertices"] != record["expectedVertices"]:
            problems.append("geometry vertices")
    if jobs:
        measure_pixels([p for p, _ in jobs], [r for _, r in jobs])
    for record in frames:
        if "metrics" in record:
            metrics = record["metrics"]
            record["screenSignal"] = metrics["pixels"] > 0
            # A positive mask covers the whole effect, not just the warning or damage region.
            if not record["screenSignal"] and record.get("vertices", 0):
                record["missing"].append("no stable screen signal (occluded or not visible)")
            if record["screenSignal"] and record["expectedPhase"] == "off":
                record["problems"].append("unexpected screen signal")
        record["status"] = (
            "failed" if record["problems"] else "insufficient" if record["missing"] else "passed"
        )
    first = next((r["tick"] for r in frames if r["problems"]), None)
    missing = [r["tick"] for r in frames if r["missing"]]
    return dict(
        format="vfx-beam-comparison/1",
        source=digest(capture),
        revision=beam.revision,
        instance=instance,
        status="failed" if first is not None else "insufficient" if missing else "passed",
        firstFailedTick=first,
        insufficientTicks=missing,
        frames=frames,
        toleranceBlocks=0.0001,
        scope="submitted geometry and stable whole-effect pixels only",
    )
