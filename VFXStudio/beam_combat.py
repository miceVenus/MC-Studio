"""Explicit project registration for MC Studio. Standalone beam commands need no combat installation."""

from studio_common.combat_clock import Problem, validate_schedule

from .beam import COMPONENT, FORMAT, Beam, _fields, _require


def _compile(track, target):
    path = track["path"]
    _require(track["lane"] == "vfx", path + "/lane", "vfx", track["lane"])
    clocks = track["timing"]
    _fields(clocks, path + "/bindings", ["focus", "fire", "end"])
    _require(track["endTick"] is not None, path + "/end", "event after beam fade", None)
    timing = dict(
        start=track["startTick"],
        focus=clocks["focus"],
        fire=clocks["fire"],
        duration=clocks["end"] - clocks["fire"],
        fade=track["endTick"] - clocks["end"],
    )
    data = track.get("data", {})
    _fields(data, path + "/data", ["id", "inputs"], ["curves", "rayTrack"])
    if "rayTrack" in data:
        _require(
            isinstance(data["rayTrack"], str), path + "/data/rayTrack", "earlier track id", data["rayTrack"]
        )
    return dict(
        format=FORMAT,
        component=track["component"],
        id=data["id"],
        timing=timing,
        inputs=data["inputs"],
        params=track["params"],
        curves=data.get("curves", {}),
    )


def _sample(context, state):
    track = context["track"]
    beam = Beam(_compile(track, "offline"))
    points = dict(context["sockets"])
    upstream = track["data"].get("rayTrack")
    if upstream:
        sample = context["upstream"].get(upstream, {})
        _require(
            isinstance(sample, dict)
            and "origin" in sample.get("ray", {})
            and "endpoint" in sample.get("laser", {}),
            track["path"] + "/data/rayTrack",
            "active earlier battle track with ray.origin and laser.endpoint",
            upstream,
            "missing_ray",
        )
        points[beam.inputs[0]] = sample["ray"]["origin"]
        points[beam.inputs[1]] = sample["laser"]["endpoint"]
    frame = beam.sample(context["tick"], points, detail=True)
    # Guides are explicitly screen-space line widths. Radius evidence stays in world units.
    frame["guides"] = [
        dict(points=[list(a), list(b)], color=f"#{argb & 0xFFFFFF:06x}", width=max(1, min(12, round(w * 5))))
        for _, a, b, w, argb in frame.pop("lines")
    ]
    frame["component"] = COMPONENT
    return frame


def adapters():
    """Pass the returned mapping to mcstudio.cli.main or mcstudio.combat.run."""
    from mcstudio.combat import Adapter

    return {
        COMPONENT: Adapter(
            sample=_sample,
            export=_compile,
            validate=lambda track: Beam(_compile(track, "java")),
            inputs={"rayTrack": ("ray", "laser")},
        )
    }


def compiled_sources(schedule):
    """Only consume compiled VFX tracks. Never load a Python module specified in a project."""
    try:
        validate_schedule(schedule)
    except Problem as exc:
        detail = exc.details
        _require(False, detail["path"], detail["hint"], detail["actual"], detail["code"])
    rows = []
    for i, track in enumerate(schedule.get("tracks", [])):
        if track.get("lane") != "vfx" or track.get("component") != COMPONENT:
            continue
        path = f"/tracks/{i}"
        doc = track.get("compiled")
        _require(
            isinstance(doc, dict) and doc.get("component") == COMPONENT,
            path + "/compiled",
            "compiled vfx:HelixBeam via combat export",
            track.get("component"),
        )
        anchors = schedule.get("anchors", {})
        beam = Beam(doc)
        _require(
            beam.stop == track.get("endTick")
            and beam.start == track.get("startTick")
            and all(track.get("timing", {}).get(k) == beam.events[k] for k in ("focus", "fire", "end")),
            path + "/timing",
            "compiled beam matching the exported event times",
            track.get("timing"),
        )
        source = dict(
            doc, seed=schedule.get("seed", 0), anchors={k: anchors[k] for k in beam.inputs if k in anchors}
        )
        rows.append(dict(key=track["id"], source=source))
    _require(rows, "/tracks", "at least one compiled " + COMPONENT, [], "missing_implementation")
    return rows


if __name__ == "__main__":
    from mcstudio.cli import main

    raise SystemExit(main(adapters=adapters()))
