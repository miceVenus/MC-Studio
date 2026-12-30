"""Offline reference frames and an independent replay through the exported Java 21 sampler."""

import io
import math
import struct
import subprocess
import tempfile
from pathlib import Path

from studio_common.jdk import find_jdk21
from studio_common.project import StudioError, read, save, sha, staged_directory

from . import player
from .beam import Beam, cross, declaration, sub, unit

LAYERS = ("warning", "core", "decoration", "afterglow", "feeder")
ROOT = Path(__file__).resolve().parent


def _java(kit, frames):
    home = find_jdk21()
    if not home:
        raise StudioError("Set JDK21_HOME to verify the exported Java geometry", "verify")
    src = kit / "src/main/java/studio/embedded/vfx"
    clip = read(kit / "player.json")["clips"][0]
    asset = kit / ("src/main/resources" + clip["beam"]["asset"])
    payload = bytearray(struct.pack(">I", len(frames)))
    for frame in frames:
        payload.extend(struct.pack(">d", frame["tick"]))
        for point in frame["inputs"]:
            payload.extend(struct.pack(">3d", *point))
    with tempfile.TemporaryDirectory() as tmp:

        def run(args, data=None):
            result = subprocess.run(args, input=data, capture_output=True, timeout=70)
            if result.returncode:
                raise StudioError(result.stderr.decode("utf8", "replace")[:1200], "verify")
            return result.stdout

        run(
            [
                home / "bin/javac",
                "--release",
                "21",
                "-encoding",
                "UTF-8",
                "-d",
                tmp,
                src / "HelixBeam.java",
                src / "Telegraph.java",
                ROOT / "qa/BeamProbe.java",
            ]
        )
        stream = io.BytesIO(
            run([home / "bin/java", "-cp", tmp, "BeamProbe", asset, clip["id"]], bytes(payload))
        )
    output = []
    for _ in frames:
        lines = []
        while (role := stream.read(1)) != b"\xff":
            if not role or role[0] >= len(LAYERS):
                raise StudioError("Invalid Java verification stream", "verify")
            data = struct.unpack(">7dI", stream.read(60))
            lines.append((LAYERS[role[0]], data[:3], data[3:6], data[6], data[7]))
        output.append(lines)
    if stream.read(1):
        raise StudioError("Trailing Java verification data", "verify")
    return output


def _project(camera, width, height):
    eye = camera["eye"]
    forward = unit(sub(camera["target"], eye))
    axis = (0, 1, 0) if abs(forward[1]) < 0.9999 else (0, 0, 1)
    right = unit(cross(forward, axis))
    up = cross(right, forward)
    focal = 0.5 * height / math.tan(math.radians(camera["fov"]) * 0.5)

    def point(p):
        d = sub(p, eye)

        def dot(v):
            return sum(x * y for x, y in zip(d, v))

        z = dot(forward)
        if z < 0.05:
            return None
        return (width * 0.5 + dot(right) * focal / z, height * 0.5 - dot(up) * focal / z, focal / z)

    return point


def render(lines, camera):
    from PIL import Image, ImageChops, ImageDraw, ImageFilter

    width, height = 1920, 1080
    project = _project(camera, width, height)
    canvas = Image.new("RGB", (width, height))
    draw = ImageDraw.Draw(canvas, "RGBA")
    for y in range(height):
        u = y / height
        draw.line((0, y, width, y), fill=(9 + int(11 * u), 12 + int(15 * u), 26 + int(20 * u)))
    cx, cy, cz = map(round, camera["target"])
    for j in range(-24, 25):
        for axis in (0, 1):
            points = []
            for i in range(-24, 25):
                pos = project((cx + (i if axis else j), cy - 3, cz + (j if axis else i)))
                if pos:
                    points.append(pos[:2])
            if len(points) > 1:
                draw.line(points, (127, 166, 228, 37 if j % 5 == 0 else 14), width=2)
    emission = Image.new("RGB", canvas.size)
    glow = ImageDraw.Draw(emission, "RGBA")
    projected = []
    for layer, a, b, w, color in lines:
        p, q = project(a), project(b)
        if p and q:
            projected.append(((p[2] + q[2]) * 0.5, p, q, w, color))
    for scale, p, q, w, color in sorted(projected, key=lambda r: r[0]):
        rgba = ((color >> 16) & 255, (color >> 8) & 255, color & 255, color >> 24)
        stroke = max(1, min(width, round(w * scale)))
        coords = [p[:2], q[:2]]
        draw.line(coords, rgba, width=stroke)
        glow.line(coords, rgba, width=stroke)
    image = canvas.resize((960, 540), Image.Resampling.LANCZOS)
    bloom = emission.resize((480, 270), Image.Resampling.LANCZOS).filter(ImageFilter.GaussianBlur(5))
    return ImageChops.add(image, bloom.resize(image.size).point(lambda x: x * 0.48))


def _compare(lines, actual, image, java_image):
    from PIL import ImageChops

    wrong = sum(1 for a, b in zip(lines, actual) if a[0] != b[0] or a[-1] != b[-1]) + abs(
        len(lines) - len(actual)
    )
    error = max(
        (max(math.dist(a[1], b[1]), math.dist(a[2], b[2]), abs(a[3] - b[3])) for a, b in zip(lines, actual)),
        default=0,
    )
    diff = ImageChops.difference(image, java_image)
    red, green, blue = diff.split()
    pixels = (
        diff.width * diff.height - ImageChops.lighter(ImageChops.lighter(red, green), blue).histogram()[0]
    )
    return dict(
        status="passed" if not wrong and error < 1e-7 and pixels == 0 else "failed",
        maxErrorBlocks=error,
        styleOrCountErrors=wrong,
        changedPixels=pixels,
    )


def _preview(beam, ticks, output, verify):
    from PIL import Image, ImageDraw, ImageFont

    frames = [beam.sample(t, detail=True) for t in ticks]
    with staged_directory(output) as root:
        kit = root / "player"
        player.build(beam.doc, kit, substeps=1)
        java = _java(kit, frames) if verify else None
        sheet = Image.new("RGB", (960, 300 * ((min(len(frames), 12) + 1) // 2)), (8, 11, 21))
        draw = ImageDraw.Draw(sheet)
        font = ImageFont.load_default(size=15)
        for i, row in enumerate(frames):
            lines = row.pop("lines")
            image = render(lines, beam.camera)
            name = f"{i:03d}"
            image.save(root / (name + ".png"))
            save(root / (name + ".json"), dict(**row, lines=lines))
            row.update(
                image=name + ".png", data=name + ".json", sha256=sha((root / (name + ".png")).read_bytes())
            )
            if java is not None:
                replay = render(java[i], beam.camera)
                replay.save(root / (name + "-java.png"))
                row.update(javaImage=name + "-java.png", comparison=_compare(lines, java[i], image, replay))
            if i < 12:
                x, y = i % 2 * 480, i // 2 * 300
                sheet.paste(image.resize((480, 270), Image.Resampling.LANCZOS), (x, y + 30))
                label = f"T {row['tick']:g}    {row['phase'].upper()}     {row['length']:.2f} blocks"
                draw.text((x + 12, y + 6), label, font=font, fill=(171, 239, 244))
        sheet.save(root / "overview.png")
        failed = next((r["tick"] for r in frames if r.get("comparison", {}).get("status") == "failed"), None)
        status = "not_tested" if not verify else "failed" if failed is not None else "passed"
        report = dict(
            format="vfx-beam-preview/1",
            revision=beam.revision,
            id=beam.doc["id"],
            component=beam.doc["component"],
            seed=beam.seed,
            events=beam.events,
            camera=beam.camera,
            space="world_blocks",
            interval="[start,stop)",
            frames=frames,
            geometryComparison=status,
            firstFailedTick=failed,
            clientVisibility="unobserved",
            projection="Both sets of line primitives projected by the same offline rasterizer.",
        )
        save(root / "index.json", report)
    return dict(
        directory=str(output),
        index=str(output / "index.json"),
        overview=str(output / "overview.png"),
        frames=len(frames),
        revision=beam.revision,
        geometryComparison=status,
        firstFailedTick=failed,
        clientVisibility="unobserved",
    )


def dispatch(
    verb, source, output=None, *, ticks=None, describe=False, detail=False, verify=False, capture=None
):
    if capture and (ticks or describe or detail):
        raise StudioError("Capture contains its own observations and ticks", "capture")
    if describe and not source:
        info = dict(
            declaration=declaration(),
            format="vfx-beam/1",
            example=dict(
                format="vfx-beam/1",
                id="demo:sample",
                component="vfx:HelixBeam@1.0.0",
                timing=dict(start=0, focus=2, fire=8, duration=10, fade=4),
                inputs=dict(origin="origin", target="target"),
                anchors={"origin": [0, 3, 0], "target": [0, 3, 14]},
            ),
        )
        if output:
            save(output, info)
            return dict(output=str(output))
        return info
    doc = read(source)
    if isinstance(doc, dict) and doc.get("format") == "mcstudio.schedule/1":
        from .beam_combat import compiled_sources

        entries = compiled_sources(doc)
        if len(entries) != 1:
            raise StudioError("For preview, select a schedule with one beam track", "tracks")
        doc = entries[0]["source"]
    beam = Beam(doc)
    if capture:
        from .beam_evidence import compare

        report = compare(beam, capture)
        if output:
            save(output, report)
            return {k: v for k, v in report.items() if k != "frames"} | {"output": str(output)}
        return report
    ticks = ticks or [beam.focus, beam.fire - 1, beam.fire, beam.end - 1, beam.end, beam.stop - 1, beam.stop]
    if verb == "beam_preview":
        return _preview(beam, ticks, output, verify)
    result = dict(revision=beam.revision, events=beam.events, component=beam.doc["component"])
    if describe:
        result.update(
            declaration=declaration(beam.doc["inputs"]),
            unit="world blocks, radians, ticks",
            curves="Linear [offset from fire in ticks, value]. Speed integrated from fire.",
        )
    else:
        result["frames"] = [beam.sample(t, detail=detail) for t in ticks]
    if output:
        save(output, result)
        return dict(output=str(output), revision=beam.revision)
    return result
