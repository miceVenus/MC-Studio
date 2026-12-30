"""Read-only world-space beam samples. Inputs are data, never module names or executable code."""

import math
import re
import struct
from bisect import bisect_right
from copy import deepcopy

from studio_common.project import StudioError, revision

COMPONENT = "vfx:HelixBeam@1.0.0"
FORMAT = "vfx-beam/1"
COLORS = ("color", "other", "core", "warning")
CHANNELS = ("width", "radius", "speed", "curvature", "opacity", *COLORS)
GEOMETRIES = ("HelixBeam", "Beam", "Helix")


def _scalar(default, unit, lo, hi):
    return dict(type="number", unit=unit, default=default, minimum=lo, maximum=hi)


PARAMS = {
    "geometry": dict(type="string", unit="none", default=GEOMETRIES[0], enum=list(GEOMETRIES)),
    "width": _scalar(0.96, "blocks", 0.001, 16),
    "radius": _scalar(1.09, "blocks", 0, 32),
    "speed": _scalar(-0.68, "rad/tick", -32, 32),
    "curvature": _scalar(0, "blocks", -64, 64),
    "opacity": _scalar(1, "ratio", 0, 1),
    "pitch": _scalar(0.97, "rad/block", -32, 32),
    "phase": _scalar(0, "rad", -10000, 10000),
    "spacing": _scalar(0.75, "blocks", 0.05, 8),
    "halo": dict(type="boolean", unit="none", default=True),
    "color": dict(type="string", unit="sRGB", default="#42FFE6"),
    "other": dict(type="string", unit="sRGB", default="#FF66BD"),
    "core": dict(type="string", unit="sRGB", default="#FFFFED"),
    "warning": dict(type="string", unit="sRGB", default="#FF1D61"),
}


def declaration(inputs=None):
    inputs = inputs or {"origin": "origin", "target": "target"}
    return dict(
        id=COMPONENT.split("@")[0],
        version=COMPONENT.split("@")[1],
        description="World-space Beam, two opposite Helix strands and an independent warning line",
        schema=dict(type="object", properties=deepcopy(PARAMS), additionalProperties=False),
        sockets=[inputs["origin"], inputs["target"], *inputs.get("feeders", [])],
        outputs=[
            "origin",
            "endpoint",
            "centerline",
            "coreRadius",
            "outerRadius",
            "warningRadius",
            "layers",
            "segments",
        ],
        dependencies=[],
        preview=["wire", "offline"],
        export=["java", "schedule"],
    )


def _require(ok, path, expected, value, code="invalid_field"):
    if not ok:
        hint = f"Supply {expected} at {path}."
        exc = StudioError(hint, path)
        exc.details = dict(code=code, path=path, expected=expected, actual=value, hint=hint)
        raise exc


def _fields(obj, path, required, optional=()):
    _require(isinstance(obj, dict), path, "object", type(obj).__name__)
    for key in required:
        _require(key in obj, path + "/" + key, "required field", None)
    for key in obj.keys() - set(required) - set(optional):
        _require(False, path + "/" + key, list(required) + list(optional), key, "unknown_field")


def _number(value, path, lo, hi, integer=False):
    _require(
        (type(value) is int or (not integer and type(value) is float)) and lo <= value <= hi,
        path,
        f"{'integer' if integer else 'number'} in [{lo}, {hi}]",
        value,
    )
    return value


def _param(name, value, path):
    spec = PARAMS[name]
    if "enum" in spec:
        _require(value in spec["enum"], path, spec["enum"], value)
        return value
    if name in COLORS:
        _require(isinstance(value, str) and re.fullmatch(r"#[0-9A-Fa-f]{6}", value), path, "#RRGGBB", value)
        return tuple(bytes.fromhex(value[1:]))
    if spec["type"] == "boolean":
        _require(type(value) is bool, path, "boolean", value)
        return value
    return _number(value, path, spec["minimum"], spec["maximum"])


def _point(value, path):
    _require(isinstance(value, (list, tuple)) and len(value) == 3, path, "world [x,y,z]", value)
    return tuple(_number(x, path, -30_000_000, 30_000_000) for x in value)


def _keys(rows, path, convert, limit):
    _require(
        isinstance(rows, list) and 1 <= len(rows) <= limit, path, f"1 to {limit} keys", type(rows).__name__
    )
    keys = []
    for i, row in enumerate(rows):
        here = f"{path}/{i}"
        _require(isinstance(row, list) and len(row) == 2, here, "[tick, value]", row)
        t = _number(row[0], here + "/0", -20000, 20000)
        _require(not keys or t > keys[-1][0], here + "/0", "strictly increasing ticks", t)
        keys.append((t, convert(row[1], here + "/1")))
    return keys


def add(a, b):
    return tuple(x + y for x, y in zip(a, b))


def mul(a, k):
    return tuple(x * k for x in a)


def sub(a, b):
    return tuple(x - y for x, y in zip(a, b))


def mix(a, b, k):
    if isinstance(a, tuple):
        return tuple(x + (y - x) * k for x, y in zip(a, b))
    return a + (b - a) * k


def cross(a, b):
    x, y, z = a
    u, v, w = b
    return (y * w - z * v, z * u - x * w, x * v - y * u)


def unit(a):
    length = math.sqrt(sum(x * x for x in a))
    return mul(a, 1 / length) if length > 1e-10 else (0, 0, 0)


def _at(keys, t, step=False):
    i = bisect_right(keys, t, key=lambda k: k[0])
    if not i or step or i == len(keys):
        return keys[max(i - 1, 0)][1]
    x, a = keys[i - 1]
    y, b = keys[i]
    return mix(a, b, (t - x) / (y - x))


def _angle(keys, t):
    # Integrate the piecewise-linear speed across every key, including reverse seeks before fire.
    low, high = sorted((0, t))
    knots = [low, *(x for x, _ in keys if low < x < high), high]
    value = sum((_at(keys, a) + _at(keys, b)) * (b - a) * 0.5 for a, b in zip(knots, knots[1:]))
    return value if t >= 0 else -value


def _anchor(value, path):
    step = isinstance(value, dict)
    if step:
        _fields(value, path, ["step"])
        value = value["step"]
    if not step and isinstance(value, list) and len(value) == 3 and not isinstance(value[0], list):
        return [(0, _point(value, path))], False
    return _keys(value, path, _point, 2048), step


def _rgb(value):
    r, g, b = (int(x + 0.5) for x in value)
    return (r << 16) | (g << 8) | b


class Beam:
    """A compiled recipe, keyed in ticks relative to fire. Sample at arbitrary cast-local times."""

    def __init__(self, doc):
        _fields(
            doc,
            "",
            ["format", "id", "component", "timing", "inputs"],
            ["params", "curves", "anchors", "camera", "seed"],
        )
        _require(doc["format"] == FORMAT, "/format", FORMAT, doc["format"])
        _require(
            doc["component"] == COMPONENT, "/component", COMPONENT, doc["component"], "missing_implementation"
        )
        ident = doc["id"]
        _require(
            isinstance(ident, str)
            and len(ident) <= 120
            and re.fullmatch(r"[a-z][a-z0-9_.-]*:[a-z0-9_-]+([/.][a-z0-9_-]+)*", ident),
            "/id",
            "namespace:path",
            ident,
        )
        self.doc = deepcopy(doc)
        self.revision = revision(doc)
        self.seed = _number(doc.get("seed", 0), "/seed", -(2**53), 2**53, True)
        timing = doc["timing"]
        _fields(timing, "/timing", ["start", "focus", "fire", "duration", "fade"])
        for k, v in timing.items():
            _number(v, "/timing/" + k, 1 if k in ("duration", "fade") else 0, 20000, True)
        self.start, self.focus, self.fire = (timing[k] for k in ("start", "focus", "fire"))
        self.end = self.fire + timing["duration"]
        self.stop = self.end + timing["fade"]
        _require(
            self.start <= self.focus < self.fire and self.stop <= 20000,
            "/timing",
            "start <= focus < fire and stop <= 20000",
            timing,
        )
        self.events = dict(start=self.start, focus=self.focus, fire=self.fire, end=self.end, stop=self.stop)
        inputs = doc["inputs"]
        _fields(inputs, "/inputs", ["origin", "target"], ["feeders"])
        feed = inputs.get("feeders", [])
        _require(isinstance(feed, list) and len(feed) <= 32, "/inputs/feeders", "up to 32 sockets", feed)
        self.inputs = [inputs["origin"], inputs["target"], *feed]
        for name in self.inputs:
            _require(
                isinstance(name, str) and re.fullmatch(r"[a-zA-Z_$][a-zA-Z_0-9.$-]{0,63}", name),
                "/inputs",
                "socket identifier",
                name,
            )
        anchors = doc.get("anchors", {})
        _fields(anchors, "/anchors", [], self.inputs)
        self.anchors = {k: _anchor(v, "/anchors/" + k) for k, v in anchors.items()}
        params = doc.get("params", {})
        _fields(params, "/params", [], PARAMS)
        self.params = {k: _param(k, params.get(k, s["default"]), "/params/" + k) for k, s in PARAMS.items()}
        self.curves = {k: [(0, self.params[k])] for k in CHANNELS}
        curves = doc.get("curves", {})
        _fields(curves, "/curves", [], CHANNELS)
        for name, rows in curves.items():
            self.curves[name] = _keys(rows, "/curves/" + name, lambda v, p, key=name: _param(key, v, p), 64)
        camera = doc.get("camera", dict(eye=[13, 8, 21], target=[0, 3, 13], fov=52))
        _fields(camera, "/camera", ["eye", "target", "fov"])
        eye, target = (_point(camera[k], "/camera/" + k) for k in ("eye", "target"))
        _require(math.dist(eye, target) > 0.001, "/camera", "distinct eye and target", camera)
        self.camera = dict(eye=eye, target=target, fov=_number(camera["fov"], "/camera/fov", 10, 150))

    def markers(self):
        """Keep the real beam events in VFX1, including the exclusive end for skipped-frame playback."""
        return dict(
            format="vfx/1",
            id=self.doc["id"],
            name="HelixBeam",
            duration=self.stop,
            seed=str(self.seed),
            anchors=[],
            camera=dict(target=[0, 0, 0], distance=8, yaw=0, pitch=0, fov=45),
            tracks=[
                dict(kind="event", name=k, id=k, event=k, start=t, end=t) for k, t in self.events.items()
            ],
        )

    def encode(self):
        """HBX1 has no executable fields or file references. All identifiers are validated ASCII."""

        def utf(s):
            return struct.pack(">H", len(s)) + s.encode("ascii")

        p = self.params
        buf = bytearray(b"HBX1" + utf(self.doc["id"]))
        buf.extend(
            struct.pack(
                ">5i3dBB",
                *self.events.values(),
                p["pitch"],
                p["phase"],
                p["spacing"],
                int(p["halo"]) | (GEOMETRIES.index(p["geometry"]) << 1),
                len(self.inputs),
            )
        )
        for name in self.inputs:
            buf.extend(utf(name))
        for name, keys in self.curves.items():
            for c in range(3 if name in COLORS else 1):
                buf.append(len(keys))
                for t, v in keys:
                    buf.extend(struct.pack(">dd", t, v[c] if name in COLORS else v))
        return bytes(buf)

    def points(self, t, sockets=None):
        sockets = sockets or {}
        result = []
        for name in self.inputs:
            if name in sockets:
                result.append(_point(sockets[name], "/sockets/" + name))
            else:
                _require(
                    name in self.anchors,
                    "/anchors/" + name,
                    "world point or bound socket",
                    name,
                    "missing_socket",
                )
                keys, step = self.anchors[name]
                result.append(_at(keys, t, step))
        return result

    def sample(self, t, sockets=None, *, detail=False):
        _number(t, "/tick", 0, 20000)
        points = self.points(t, sockets)
        a, b = points[:2]
        length = math.dist(a, b)
        phase = (
            "off"
            if t < self.start or t >= self.stop
            else "charge"
            if t < self.focus
            else "warning"
            if t < self.fire
            else "beam"
            if t < self.end
            else "afterglow"
        )
        f = dict(
            tick=t,
            phase=phase,
            origin=a,
            endpoint=b,
            length=length,
            segments=0,
            centerline=[],
            outerRadius=0,
            coreRadius=0,
            warningRadius=0,
            layers={},
            clientVisibility="unobserved",
        )
        lines = []
        if detail:
            f["lines"] = lines
            f["inputs"] = points
        if phase == "off" or length < 1e-6:
            return f
        dt = t - self.fire
        p = {k: _at(v, dt) for k, v in self.curves.items()}
        color, other, core, warning = (_rgb(p[k]) for k in COLORS)
        fade = min(1, (self.stop - t) / (self.stop - self.end))
        opacity = fade * p["opacity"]
        width = p["width"] * fade
        n = unit(sub(b, a))
        right = unit((n[2], 0, -n[0])) if math.hypot(n[0], n[2]) > 1e-7 else (1, 0, 0)
        up = unit(cross(n, right))

        def rim(center, angle, radius):
            return add(center, add(mul(right, radius * math.cos(angle)), mul(up, radius * math.sin(angle))))

        def line(role, x, y, w, rgb, alpha):
            alpha = int(alpha * opacity + 0.5)
            if not alpha or w < 1e-6 or math.dist(x, y) < 1e-7:
                return
            f["layers"][role] = f["layers"].get(role, 0) + 1
            if detail:
                lines.append((role, x, y, w, (alpha << 24) | rgb))

        if t >= self.focus:
            count = min(384, max(1, math.ceil(length / self.params["spacing"])))
            path = [
                add(mix(a, b, i / count), mul(up, 4 * p["curvature"] * (i / count) * (1 - i / count)))
                for i in range(count + 1)
            ]
            path[0], path[-1] = a, b
            f.update(segments=count, centerline=path)
            axis = path if p["curvature"] else [a, b]
            if t < self.fire:
                for x, y in zip(axis, axis[1:]):
                    line("warning", x, y, 0.13, warning, 145)
                    line("warning", x, y, 0.037, core, 255)
                if f["layers"]:
                    f.update(warningRadius=0.065, outerRadius=0.065)
            else:
                role = "afterglow" if t >= self.end else "core"
                decor = "afterglow" if t >= self.end else "decoration"
                r = p["radius"] * fade
                spin = self.params["phase"] + _angle(self.curves["speed"], dt)
                mode = self.params["geometry"]
                if mode == "Helix":
                    axis = []
                strands = {"Beam": (), "Helix": (color,), "HelixBeam": (color, other)}[mode]
                for x, y in zip(axis, axis[1:]):
                    if self.params["halo"]:
                        line(decor, x, y, 2.07 * width, other, 40)
                        line(decor, x, y, 1.36 * width, other, 144)
                    line(role, x, y, 0.94 * width, core, 185)
                    line(role, x, y, 0.59 * width, core, 255)
                for i, (x, y) in enumerate(zip(path, path[1:])):
                    for j, tint in enumerate(strands):
                        angle = spin + self.params["pitch"] * length * i / count + j * math.pi
                        next_angle = spin + self.params["pitch"] * length * (i + 1) / count + j * math.pi
                        line(decor, rim(x, angle, r), rim(y, next_angle, r), 0.18 * width, tint, 239)
                if f["layers"]:
                    f.update(
                        coreRadius=0.47 * width if axis else 0,
                        outerRadius=max(
                            (1.035 if self.params["halo"] else 0.47) * width if axis else 0,
                            r + 0.09 * width if strands else 0,
                        ),
                    )

        # The feeder sockets are visual attachments, never the laser origin or collision volume.
        charge = min(1, max(0, (t - self.start) / (self.fire - self.start)))
        for i, jaw in enumerate(points[2:]):
            old = jaw
            for j in range(1, 8):
                u = j / 7
                at = mix(jaw, add(a, mul(n, min(1.1, length))), u)
                point = rim(
                    at,
                    i * math.tau / (len(points) - 2) + t * 0.14 + u * 2.6,
                    math.sin(math.pi * u) * (0.68 - 0.31 * charge),
                )
                role = "afterglow" if t >= self.end else "feeder"
                line(role, old, point, (0.084 + charge * 0.105) * fade, other if i % 2 == 0 else color, 139)
                line(role, old, point, (0.029 + charge * 0.06) * fade, core, 218)
                old = point
        return f
