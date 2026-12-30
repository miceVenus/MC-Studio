"""Reconstruct the captured camera. Never draw guides into the original screenshot."""

from __future__ import annotations

import itertools
import math
from pathlib import Path

from .take_plan import checksum, confirm_material_camera, material_camera, require, timeline


def local(folder, name):
    rel = Path(name)
    path = (folder / rel).resolve()
    require(
        not rel.is_absolute()
        and ".." not in rel.parts
        and path == folder / rel
        and path.is_relative_to(folder),
        "file",
        name,
        "relative path without links",
        "nonlocal_file",
    )
    return path


def checked(folder, name, signature):
    path = local(folder, name)
    require(path.is_file(), name, None, "recorded file", "missing_file")
    require(checksum(path) == signature, name, "different digest", signature, "modified_file")
    return path


def project(camera, point):
    v = [x - y for x, y in zip(point, camera["worldEye"], strict=True)] + [1]
    for key in ("modelView", "projection"):
        m = camera["matrices"][key]
        v = [sum(m[r + 4 * c] * v[c] for c in range(4)) for r in range(4)]
    if v[3] <= 0.05:
        return None
    return [(1 + v[0] / v[3]) * camera["width"] / 2, (1 - v[1] / v[3]) * camera["height"] / 2]


def bounds(camera, box):
    corners = list(itertools.product(*zip(box[:3], box[3:], strict=True)))
    pts = [project(camera, v) for v in corners]
    if any(p is None for p in pts):
        return None
    x, y = zip(*pts)
    return [round(i, 3) for i in (min(x), min(y), max(x), max(y))]


def overlay(path, dest, entry, ray):
    from PIL import Image, ImageDraw

    with Image.open(path) as image:
        canvas = image.convert("RGB")
    camera = entry["camera"]
    draw = ImageDraw.Draw(canvas)
    if box := entry.get("projectedBox"):
        draw.rectangle(box, outline="#35ebce", width=2)
    if ray:
        a, b = ray["origin"], ray["endpoint"]
        start = project(camera, a)
        end = project(camera, b)
        if start:
            if end is None:
                # The beam extends beyond the observer. Stop at the near plane.
                lo, hi = 0, 1
                end = start
                for _ in range(16):
                    at = (lo + hi) / 2
                    point = project(camera, [x + (y - x) * at for x, y in zip(a, b, strict=True)])
                    if point:
                        lo, end = at, point
                    else:
                        hi = at
            draw.line([tuple(start), tuple(end)], fill="#ffb55c", width=2)
            if ray["blocked"]:
                x, y = end
                draw.ellipse((x - 5, y - 5, x + 5, y + 5), outline="#ff6868", width=2)
    label = f"t {entry['tick']:03}   world {entry['gameTime']}   "
    if ray:
        label += f"{ray['phase']}   block {int(ray['blocked'])}   contact {int(ray['contact'])}   attempt {int(ray['attempt'])}"
    elif entry["action"]:
        label += f"{entry['action']['clip']}   frame {entry['action']['localTick']}   partial {entry['action']['partialTick']}"
    else:
        label += "ray not observed"
    draw.rectangle((7, 7, canvas.width - 8, 32), fill="#111e30")
    draw.text((16, 12), label, fill="white", font_size=14)
    dest.parent.mkdir(exist_ok=True)
    canvas.save(dest, compress_level=1)


def frozen(camera):
    return {k: v for k, v in camera.items() if k != "frame"}


def camera_matches(a, b):
    # Allow subpixel floating-point settling only. Compare actual matrices, not the requested pose.
    varying = {"worldEye", "worldFov", "matrices"}
    if a.keys() != b.keys() or any(a[k] != b[k] for k in a.keys() - varying):
        return False
    return (
        math.dist(a["worldEye"], b["worldEye"]) <= 1e-5
        and abs(a["worldFov"] - b["worldFov"]) <= 2e-5
        and all(
            abs(x - y) <= 1e-6
            for k in ("modelView", "projection")
            for x, y in zip(a["matrices"][k], b["matrices"][k], strict=True)
        )
    )


def _action(p, meta, t, s, draw, sample):
    if p["driver"] == "vanilla":
        color = "blue" if meta["variant"] == "B" else "red"
        require(draw.get("wool") == color, "wool", draw.get("wool"), color, "wrong_variant")
        require(
            draw["age"] == sample["subjectAge"], "draw/age", draw["age"], sample["subjectAge"], "clock_drift"
        )
        return dict(
            clip="sheep_turn",
            localTick=t,
            partialTick=draw["partialTick"],
            lod="vanilla_single",
            light=draw["packedLight"],
            bodyYaw=draw["bodyYaw"],
            headYaw=draw["headYaw"],
            model=draw["model"],
        )
    v = s["entities"]["subject"].get("visual") or {}
    transition = timeline(p)["transition"]
    c = p["clips"]
    at = t - transition if t >= transition else t
    clip = c["second"] if t >= transition else c["first"]
    for k, val in dict(
        cast=meta["cast"], skillTick=t, clip=clip, localTick=at, bridgeFrame=s["frame"]
    ).items():
        require(v.get(k) == val, "visual/" + k, v.get(k), val, "unsynced_render")
    require(
        v.get("frame") is not None and v.get("renderedFrame") == v["frame"],
        "visual/renderedFrame",
        v.get("renderedFrame"),
        "rendered frame",
        "missing_draw",
    )
    markers = v.get("markers", [])
    if t == transition + c["localTick"]:
        require(c["marker"] in markers, "visual/markers", markers, c["marker"], "missing_marker")
    action = dict(
        clip=clip,
        localTick=at,
        frame=v["frame"],
        markers=markers,
        lod=v.get("lod"),
        partialTick=v.get("partialTick"),
        light=v.get("packedLight", draw.get("packedLight")),
        pose=v.get("poseHash"),
    )
    require(
        all(action[k] is not None for k in ("lod", "partialTick", "light")),
        "visual",
        action,
        "LOD, light and partialTick",
        "missing_layer",
    )
    return action


def analyze_frame(p, meta, frame, sample, folder):
    from PIL import Image

    t = frame["tick"]
    name = f"raw/{t:04}.png"
    require(
        not frame.get("missing") and frame.get("image") == name,
        name,
        frame.get("attempts"),
        "captured frame",
        "missing_frame",
    )
    path = checked(folder, name, frame["sha256"])
    s = frame["shot"]
    context = s["context"]
    for k in ("session", "traceId", "dimension"):
        require(context[k] == meta[k], "context/" + k, context[k], meta[k], "mixed_capture")
    expected = meta["startGameTime"] + t
    require(
        context["caseTick"] == t
        and context["gameTime"] == expected
        and s["tick"] == context["tick"] == meta["startSceneTick"] + t,
        "context",
        context,
        expected,
        "clock_drift",
    )
    require(
        s["observer"] == meta["observer"] and s["dimension"] == meta["dimension"],
        "observer",
        s["observer"],
        meta["observer"],
        "mixed_capture",
    )
    require(
        s.get("renderFrame") == s["frame"] and not s["boxes"] and not s.get("guides"),
        "frame",
        s["frame"],
        "unmarked same-frame image",
        "missing_layer",
    )
    with Image.open(path) as img:
        require(
            img.format == "PNG" and img.size == (s["width"], s["height"]),
            name,
            img.size,
            "original PNG size",
            "resolution_drift",
        )
        img.verify()
    camera = {
        k: s[k]
        for k in (
            "worldEye",
            "yaw",
            "pitch",
            "fov",
            "worldFov",
            "width",
            "height",
            "matrices",
            "frame",
            "cameraMode",
            "dayTime",
            "rain",
            "thunder",
            "particles",
            "renderSettings",
            "gameMode",
        )
    }
    mat = s["matrices"]
    require(
        mat["order"] == "column_major"
        and mat["space"] == "camera_relative"
        and all(
            len(mat[k]) == 16 and all(math.isfinite(n) for n in mat[k]) for k in ("modelView", "projection")
        ),
        "matrices",
        None,
        "camera-relative view and projection",
        "missing_camera",
    )
    subject = s["entities"].get("subject", {})
    draw = subject.get("draw") or {}
    if subject:
        require(subject["uuid"] == meta["actor"], "subject", subject["uuid"], meta["actor"], "mixed_capture")
    if draw:
        require(
            draw["frame"] == s["frame"] and draw["uuid"] == meta["actor"],
            "draw",
            draw.get("frame"),
            s["frame"],
            "mixed_capture",
        )
    require(s["fov"] == p["camera"]["fov"], "fov", s["fov"], p["camera"]["fov"], "camera_drift")
    action = None
    if meta["kind"] == "material":
        require(
            s["renderSettings"].get("clouds") == "off" and "shader" in s["renderSettings"],
            "renderSettings",
            s["renderSettings"],
            "fixed sky and recorded shader",
            "configuration_drift",
        )
        confirm_material_camera(s, material_camera(p, meta["subjectFeet"], meta["distance"]))
        if "arena" in p["camera"]:
            site = p["camera"]["arena"]["placement"]
            require(
                s["dayTime"] == site["dayTime"] and not s["rain"] and not s["thunder"],
                "setting",
                s["dayTime"],
                site["dayTime"],
                "configuration_drift",
            )
        require(
            subject and not draw.get("invisible") and (draw or subject.get("visual")),
            "draw",
            None,
            "visible subject",
            "missing_draw",
        )
        action = _action(p, meta, t, s, draw, sample)
        require(0 <= action["partialTick"] <= 1, "partialTick", action["partialTick"], "[0,1]", "clock_drift")
    else:
        require(
            s["cameraMode"] == "first"
            and s["gameMode"] == sample["mode"] == "survival"
            and abs(s["pitch"]) < 0.01
            and abs(abs(s["yaw"]) - 180) < 0.01
            and math.dist(s["worldEye"], sample["eye"]) < 0.06,
            "eye",
            s["worldEye"],
            sample["eye"],
            "camera_drift",
        )
    box = draw.get("box") or (subject.get("visual") or {}).get("worldBox")
    return dict(
        tick=t,
        gameTime=expected,
        sceneTick=s["tick"],
        clientTime=s["clientTime"],
        clientOffset=s["clientTime"] - expected,
        camera=camera,
        action=action,
        projectedBox=bounds(camera, box) if box else None,
        player=name,
        overlay=f"overlay/{t:04}.png",
        captureMs=s["captureMs"],
        sha256=frame["sha256"],
        attempts=frame["attempts"],
    )
