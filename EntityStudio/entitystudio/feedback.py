"""Offline, deterministic WebGL capture with an unfiltered per-face identification buffer."""

from __future__ import annotations

import base64
import io
import json
import math
import os
import shutil
import subprocess
import tempfile
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from .compiler import home, png, save_atomic
from .preview import export
from .schema import encode, number, read, require, revision, validate
from .timeline import schedule

VIEWS = ("angle", "front", "side", "top", "back", "right", "reverse")
LAYERS = ("circle", "regions", "rig", "bounds", "anchors", "trail", "player", "dark")


def parse_size(value):
    w, h = map(int, value.lower().split("x"))
    number(w, 128, 4096, "width", integer=True)
    number(h, 128, 4096, "height", integer=True)
    require(w * h <= 12_000_000, "Image exceeds 12 megapixels")
    return w, h


def _decode(uri):
    return base64.b64decode(uri.split(",", 1)[1], validate=True)


def _browser(playwright):
    from playwright.sync_api import Error as DriverError

    engine = playwright.chromium
    options = {
        "headless": True,
        "args": ["--enable-unsafe-swiftshader", "--use-angle=swiftshader", "--disable-background-networking"],
    }
    exe = os.getenv("ENTITYSTUDIO_BROWSER")
    if exe:
        require(Path(exe).is_file(), "ENTITYSTUDIO_BROWSER must refer to Chromium")
        return engine.launch(executable_path=exe, **options)
    failures = []
    for choice in (
        {"channel": "chrome"},
        {"channel": "msedge"},
        {},
        *(
            {"executable_path": str(p)}
            for p in [shutil.which("chromium"), shutil.which("chromium-browser")]
            if p
        ),
    ):
        try:
            return engine.launch(**choice, **options)
        except DriverError as err:
            failures.append(str(err).splitlines()[0])
    raise RuntimeError(
        "Install Chrome or Edge, or run python -m playwright install chromium in the toolkit venv. "
        + " | ".join(failures)
    )


@contextmanager
def scenes(*sources):
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as ex:
        raise RuntimeError("Missing Playwright. Install the EntityStudio dependencies from pyproject.toml.") from ex
    with tempfile.TemporaryDirectory(prefix="entitystudio-") as work, sync_playwright() as driver:
        browser = _browser(driver)
        try:
            pages = {}
            for i, data in enumerate(sources):
                key = revision(data)
                if key in pages:
                    continue
                path = Path(export(data, Path(work) / str(i))["preview"])
                page = browser.new_page(
                    viewport={"width": 1024, "height": 768}, reduced_motion="reduce", offline=True
                )
                page.goto(path.as_uri())
                page.wait_for_function(
                    "!!window.EntityStudio || !!document.getElementById('warn').textContent", timeout=15000
                )
                require(page.evaluate("!!window.EntityStudio"), page.locator("#warn").inner_text())
                pages[key] = page
            yield pages
        finally:
            browser.close()


def _options(
    data, clip, tick, view, size, *, stage=1, layers=(), socket=None, volume=None, bone=None, zoom=1
):
    clock = schedule(data, clip, stage=stage)
    number(tick, 0, clock["length"], "tick")
    number(zoom, 0.1, 6, "zoom")
    require(view in VIEWS, "Unknown view")
    require(set(layers) <= set(LAYERS), "Unknown layer. Use " + ", ".join(LAYERS))
    if bone:
        require(bone in {b["name"] for b in data["bones"]}, "Unknown bone")
    if socket:
        require(socket in ("$root", "$aim") or socket in data.get("sockets", {}), "Unknown socket")
    if volume:
        require(volume in data.get("volumes", {}), "Unknown volume")
    layers = list(layers)
    if socket and "anchors" not in layers:
        layers.append("anchors")
    if volume and "regions" not in layers:
        layers.append("regions")
    w, h = parse_size(size)
    return {
        "clip": clip,
        "tick": tick,
        "view": view,
        "width": w,
        "height": h,
        "stage": stage,
        "layers": layers,
        "socket": socket,
        "volume": volume,
        "bone": bone,
        "zoom": zoom,
    }


def _frame(page, options, *, ids=True, faces=False):
    result = page.evaluate("o=>window.EntityStudio.render(o)", {**options, "ids": ids, "faces": faces})
    return result["pose"], _decode(result["png"]), _decode(result["ids"]) if ids else None, result["faces"]


def _digest(content):
    return sha256(content).hexdigest()


def output(data, file, suffix=".png"):
    target = Path(file).resolve()
    require(target.suffix.lower() == suffix, f"Expected {suffix} as output suffix")
    return target


def folder(data):
    return home() / "out" / data["id"].split(":")[1] / "review"


def _save(path, image, buffer, parts, tables):
    ids = path.with_suffix(".ids.png")
    meta = path.with_suffix(".frame.json")
    manifest = {
        "format": "entitystudio.frame/1",
        "imageHash": _digest(image),
        "idHash": _digest(buffer),
        "origin": "top-left",
        "frames": parts,
        "faces": tables,
    }
    save_atomic(path, image)
    save_atomic(ids, buffer)
    save_atomic(meta, encode(manifest))
    return {
        "image": str(path),
        "ids": str(ids),
        "metadata": str(meta),
        "frames": len(parts),
        "sha256": manifest["imageHash"],
    }


def render(data, clip="idle", tick=0, *, view="angle", size="1024x768", out=None, **params):
    opts = _options(data, clip, tick, view, size, **params)
    path = output(data, out or folder(data) / f"{clip}-{tick:g}-{view}.png")
    with scenes(data) as pages:
        key = revision(data)
        pose, image, buffer, faces = _frame(pages[key], opts, faces=True)
        tile = {"x": 0, "y": 0, "id": data["id"], "view": view, **pose}
        result = _save(path, image, buffer, [tile], {key: faces})
    return {
        **result,
        "revision": key,
        "clip": clip,
        "tick": tick,
        "poseTick": pose["poseTick"],
        "events": pose["events"],
        "sockets": {k: [round(v, 1) for v in p["screen"]] for k, p in pose["sockets"].items()},
    }


def pick(path, x, y):
    path = Path(path).resolve()
    require(path.suffix.lower() == ".png", "Use the original PNG with its generated sidecars")
    meta = json.loads(path.with_suffix(".frame.json").read_bytes())
    require(meta["format"] == "entitystudio.frame/1", "Unknown frame format")
    image = path.read_bytes()
    buffer = path.with_suffix(".ids.png").read_bytes()
    require(
        _digest(image) == meta["imageHash"] and _digest(buffer) == meta["idHash"],
        "Edited or stale image or ID buffer",
    )
    with Image.open(io.BytesIO(buffer)) as ids:
        number(x, 0, ids.width - 1, "x", integer=True)
        number(y, 0, ids.height - 1, "y", integer=True)
        r, g, b = ids.getpixel((x, y))[:3]
        code = r + 256 * g + 65536 * b
    info = {"image": str(path), "x": x, "y": y, "hit": False}
    for index, frame in enumerate(meta["frames"]):
        if not (0 <= x - frame["x"] < frame["width"] and 0 <= y - frame["y"] < frame["height"]):
            continue
        info.update(index=index, **{k: frame[k] for k in ("id", "clip", "tick", "stage", "view", "revision")})
        if code:
            info.update(hit=True, **meta["faces"][frame["revision"]][code])
        return info
    return info


def keyframes(data, clip, stage=1, all_keys=False):
    clock = schedule(data, clip, stage=stage)
    ticks = {0, clock["length"], *(e["tick"] for e in clock["events"])}
    if all_keys or not clock["events"]:
        from .timeline import event_tick

        for track in data["clips"][clip]["tracks"].values():
            for frame in track:
                t = frame[0]
                if stage == 2:
                    t = event_tick(t, clock["poseHit"], clock["poseLength"], clock["hit"], clock["length"])
                ticks.add(t)
    return sorted(ticks)


def _font(size):
    for name in ("consola.ttf", "DejaVuSansMono.ttf", "LiberationMono-Regular.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            pass
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def contact(
    data,
    clip,
    *,
    views=("angle",),
    ticks=None,
    size="480x340",
    cols=3,
    out=None,
    all_keys=False,
    before=None,
    before_clip=None,
    before_tick=None,
    **params,
):
    stage = params.get("stage", 1)
    if ticks is None:
        ticks = keyframes(data, clip, stage, all_keys)
    require(ticks and views and len(ticks) * len(views) <= 256, "Choose 1..256 cells or split the sheet")
    number(cols, 1, 16, "columns", integer=True)
    jobs = [(data, clip, t, v, "") for t in ticks for v in views]
    if before is not None:
        require(len(jobs) == 1, "Comparison takes a single tick and perspective")
        jobs = [
            (
                before,
                before_clip or clip,
                before_tick if before_tick is not None else ticks[0],
                views[0],
                "BEFORE",
            ),
            (data, clip, ticks[0], views[0], "AFTER"),
        ]
        cols = 2
    items = [(src, _options(src, c, t, v, size, **params), title) for src, c, t, v, title in jobs]
    w, h = parse_size(size)
    cols = min(cols, len(jobs))
    rows = math.ceil(len(jobs) / cols)
    gap = 8
    caption = 37
    total = (cols * (w + gap) + gap, rows * (h + caption + gap) + gap)
    require(
        max(total) <= 24576 and math.prod(total) <= 64_000_000,
        "Sheet is too large. Reduce size or tick count.",
    )
    out = output(
        data, out or folder(data) / (clip + ("-compare" if before is not None else "-sheet") + ".png")
    )
    image = Image.new("RGB", total, "#08121a")
    buffer = Image.new("RGB", total)
    draw = ImageDraw.Draw(image)
    font = _font(min(16, max(10, w // 25)))
    frames = []
    tables = {}
    with scenes(data, *([before] if before is not None else [])) as pages:
        extent = None
        if before is not None:
            extents = [page.evaluate("d.extent") for page in pages.values()]
            extent = [(min if i < 3 else max)(row[i] for row in extents) for i in range(6)]
        for i, (src, opts, title) in enumerate(items):
            key = revision(src)
            if extent:
                opts["extent"] = extent
            if extent and frames:
                opts["camera"] = frames[0]["camera"]
            pose, img, ids, faces = _frame(pages[key], opts, faces=key not in tables)
            if faces:
                tables[key] = faces
            x = gap + (i % cols) * (w + gap)
            y = gap + (i // cols) * (h + caption + gap)
            image.paste(Image.open(io.BytesIO(img)), (x, y))
            buffer.paste(Image.open(io.BytesIO(ids)), (x, y))
            events = [e["action"] for e in pose["events"] if e["track"] == "combat"]
            label = title + "  " + key[:8] if title else (", ".join(events) or opts["clip"])
            tick = f"{opts['tick']:g} T"
            view = opts["view"].upper()
            draw.rectangle([x, y + h, x + w - 1, y + h + caption - 1], fill="#122632")
            draw.text((x + 12, y + h + 8), tick, font=font, fill="#81e6cf")
            if w > 205:
                while draw.textlength(label, font) > w - 158 and len(label):
                    label = label[:-1]
                draw.text((x + 76, y + h + 8), label, font=font, fill="#f4e7cc")
            draw.text((x + w - draw.textlength(view, font) - 12, y + h + 8), view, font=font, fill="#95b6c1")
            frames.append({"x": x, "y": y, "id": src["id"], "view": opts["view"], **pose})
    return _save(out, png(image), png(buffer), frames, tables)


def previous(data, value):
    """Named entity or an archived source with content verified against its revision."""
    import re

    from .workspace import source

    if re.fullmatch(r"[0-9a-f]{64}", value):
        if revision(data) == value:
            return data
        old = read(home() / ".local/revisions" / data["id"].split(":")[1] / (value + ".json"))
        require(revision(old) == value and old["id"] == data["id"], "Invalid revision")
        validate(old)
        return old
    return source(value)


def loop(data, clip, *, view="angle", size="800x600", fps=20, repeats=1, out=None, **params):
    import imageio_ffmpeg

    number(fps, 1, 60, "fps", integer=True)
    number(repeats, 1, 12, "repeats", integer=True)
    opts = _options(data, clip, 0, view, size, **params)
    length = schedule(data, clip, stage=opts["stage"])["length"]
    frames = math.ceil(length * fps / 20) * repeats
    require(frames <= 3600, "Recording too long. Reduce fps or repeats")
    w, h = opts["width"], opts["height"]
    path = Path(out or folder(data) / (clip + "-loop.mp4")).resolve()
    gif = path.suffix.lower() == ".gif"
    require(gif or path.suffix.lower() == ".mp4", "Use .gif or .mp4")
    require(gif or w % 2 == h % 2 == 0, "MP4 dimensions must be even")
    path.parent.mkdir(parents=True, exist_ok=True)
    key = revision(data)
    with scenes(data) as pages, tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        dst = Path(tmp) / ("silent" + path.suffix)
        args = [
            imageio_ffmpeg.get_ffmpeg_exe(),
            "-v",
            "error",
            "-nostdin",
            "-f",
            "image2pipe",
            "-vcodec",
            "png",
            "-framerate",
            str(fps),
            "-i",
            "pipe:0",
            "-an",
        ]
        if gif:
            args += [
                "-loop",
                "0",
                "-vf",
                "split[a][b];[a]palettegen=stats_mode=diff[p];[b][p]paletteuse=dither=bayer",
            ]
        else:
            args += ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "17", "-movflags", "+faststart"]
        with (
            tempfile.TemporaryFile() as log,
            subprocess.Popen(
                [*args, str(dst)], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=log
            ) as writer,
        ):
            try:
                for i in range(frames):
                    opts["tick"] = length * (i % (frames // repeats)) / (frames // repeats)
                    _, blob, _, _ = _frame(pages[key], opts, ids=False)
                    writer.stdin.write(blob)
                writer.stdin.close()
                writer.wait(timeout=120)
            except BrokenPipeError:
                writer.wait(timeout=10)
            except BaseException:
                writer.kill()
                raise
            if writer.returncode:
                log.seek(0)
                raise RuntimeError(log.read(1024).decode(errors="replace"))
        os.replace(dst, path)
    return {
        "file": str(path),
        "frames": frames,
        "fps": fps,
        "seconds": frames / fps,
        "clip": clip,
        "revision": key,
        "audio": False,
        "repeats": repeats,
    }
