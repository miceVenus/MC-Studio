"""Optional offline wire guides. Never paint over a recorded frame or infer successful hits."""

import math
import re
from itertools import product

from studio_common.project import save, staged_directory

from .clock import check, fields


def _sub(a, b):
    return [x - y for x, y in zip(a, b, strict=True)]


def _dot(a, b):
    return sum(x * y for x, y in zip(a, b, strict=True))


def _cross(a, b):
    x, y, z = a
    u, v, w = b
    return [y * w - z * v, z * u - x * w, x * v - y * u]


def _unit(v):
    length = math.hypot(*v)
    check(length > 1e-8, "/camera", "distinct points", v)
    return [x / length for x in v]


def _basis(direction):
    up = [0, 1, 0] if abs(direction[1]) < 0.999 else [0, 0, 1]
    right = _unit(_cross(direction, up))
    return right, _cross(right, direction)


def projection(camera):
    fields(camera, "/camera", ("eye", "target", "fov"))
    for key in ("eye", "target"):
        check(_point(camera[key]), f"/camera/{key}", "[x,y,z] in world blocks", camera[key])
    eye = camera["eye"]
    forward = _unit(_sub(camera["target"], eye))
    right, up = _basis(forward)
    fov = camera["fov"]
    check(type(fov) in (float, int) and 1 <= fov < 180, "/camera/fov", "vertical degrees in [1,180)", fov)
    focal = 270 / math.tan(math.radians(fov) * 0.5)

    def project(point):
        d = _sub(point, eye)
        depth = _dot(d, forward)
        if depth > 0.01:
            return 480 + focal * _dot(d, right) / depth, 270 - focal * _dot(d, up) / depth

    return project


def _point(p):
    return (
        isinstance(p, (list, tuple))
        and len(p) == 3
        and all(type(v) in (int, float) and abs(v) <= 3.1e7 for v in p)
    )


def validate_guides(data, sockets, path):
    if not isinstance(data, dict):
        return
    for bounds in data.get("guideBoxes", []):
        check(_point(bounds[:3]) and _point(bounds[3:]), path + "/guideBoxes", "[x0,y0,z0,x1,y1,z1]", bounds)
    rows = data.get("guides", [])
    check(isinstance(rows, list), path + "/guides", "list of guide lines", type(rows).__name__)
    for i, line in enumerate(rows):
        here = f"{path}/guides/{i}"
        check(isinstance(line, dict), here, "object", line)
        if "points" in line:
            fields(line, here, ("points", "color"), ("width",))
            points = line["points"]
            check(
                isinstance(points, list) and len(points) >= 2 and all(_point(p) for p in points),
                here + "/points",
                "world points",
                points,
            )
        else:
            optional = ("turns", "radius", "phase", "speed")
            fields(line, here, ("from", "to", "color"), (*optional, "width"))
            for k in optional:
                check(type(line.get(k, 0)) in (int, float), here + "/" + k, "number", line.get(k))
            for k in ("from", "to"):
                check(
                    line[k] in sockets,
                    here + "/" + k,
                    sorted(sockets),
                    line[k],
                    "Select an available world anchor or native socket.",
                    "missing_socket",
                )
        color = line["color"]
        check(
            isinstance(color, str) and re.fullmatch("#[0-9a-fA-F]{6}", color),
            here + "/color",
            "#RRGGBB",
            color,
        )
        width = line.get("width", 2)
        check(type(width) is int and 1 <= width <= 80, here + "/width", "integer 1..80", width)


def _path(line, sockets, t):
    """A guide winds around the segment between two sampled anchors. No engine mesh is built."""
    if "points" in line:
        return line["points"]
    a, b = sockets[line["from"]], sockets[line["to"]]
    axis = _sub(b, a)
    if not line.get("radius") or math.hypot(*axis) < 1e-8:
        return [a, b]
    u, v = _basis(_unit(axis))
    points = []
    for i in range(129):
        s = i / 128
        angle = math.tau * (line.get("phase", 0) + line.get("turns", 0) * s + line.get("speed", 0) * t)
        points.append(
            [
                a[j] + axis[j] * s + line["radius"] * (math.cos(angle) * u[j] + math.sin(angle) * v[j])
                for j in range(3)
            ]
        )
    return points


def render(frame, camera, native, folder):
    from PIL import Image, ImageDraw

    image = Image.new("RGB", (960, 540), "#121a26")
    draw = ImageDraw.Draw(image)
    project = projection(camera)

    def stroke(points, color, width=2):
        previous = None
        for p in map(project, points):
            if p and previous:
                draw.line((previous, p), fill=color, width=width)
            previous = p

    def box(bounds, color):
        lo, hi = bounds[:3], bounds[3:]
        for vertex in product(*zip(lo, hi, strict=True)):
            for i in range(3):
                if vertex[i] == lo[i]:
                    stroke([vertex, (*vertex[:i], hi[i], *vertex[i + 1 :])], color)

    def lane(battle):
        for row in frame["tracks"]:
            if (row["lane"] == "battle") != battle:
                continue
            data = row.get("sample", row.get("recipe", row.get("data", {})))
            if not isinstance(data, dict):
                continue
            for bounds in data.get("guideBoxes", []):
                box(bounds, "#86b5df")
            for line in data.get("guides", []):
                stroke(_path(line, frame["sockets"], row["localTick"]), line["color"], line.get("width", 2))

    trace = frame["trace"]
    if trace:
        joints = {name: matrix[0] for name, matrix in zip(native.bones, trace["rig"], strict=True)}
        for bone in native.model["bones"]:
            if bone.get("parent"):
                stroke([joints[bone["parent"]], joints[bone["name"]]], "#90a2c3", 3)
    for p in frame["sockets"].values():
        if xy := project(p):
            x, y = xy
            draw.ellipse((x - 3, y - 3, x + 3, y + 3), fill="#8addec")
    lane(False)
    image.save(folder / "player.png")
    lane(True)
    if trace:
        for hit in trace["contacts"].values():
            box(hit["box"], "#ffa755" if hit["selected"] else "#43c999")
        if trace["shape"]:
            stroke(trace["shape"].get("path", []), "#ef798c", 4)
    labels = "  ".join(row["id"] for row in frame["tracks"])
    draw.text((14, 14), f"SIMULATED   t={frame['tick']}   {labels}", fill="#d2deed")
    image.save(folder / "overlay.png")


def publish(root, output, session, frames, report):
    camera = session.source.get("camera", {"eye": [2, 2, 7], "target": [0, 1, 0], "fov": 65})
    index = []
    with staged_directory(root) as folder:
        for i, frame in enumerate(frames):
            sub = f"{i:04d}"
            (folder / sub).mkdir()
            save(folder / sub / "frame.json", frame)
            render(frame, camera, session.native, folder / sub)
            recorded = (frame["observation"] or {}).get("view")
            index.append(
                dict(
                    tick=frame["tick"],
                    events=frame["events"],
                    frame=f"{sub}/frame.json",
                    simulated=dict(player=f"{sub}/player.png", overlay=f"{sub}/overlay.png"),
                    capture=recorded,
                )
            )
        save(folder / "index.json", dict(report, camera=camera, frames=index))
    return dict(report, output=output, index=f"{output}/index.json", count=len(index))
