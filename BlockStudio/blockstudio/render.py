"""Headless screenshots of the *same* HTML viewer used for manual review."""

from __future__ import annotations

import base64
import hashlib
import html as markup
import json
import os
import re
import shutil
import struct
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import urlencode

from .common import StudioError, dumps, integer, keys, number, require, resource, save
from .picking import sidecar, snapshot
from .preview import html

VIEWS = ("hero", "front", "top", "right", "left", "back", "iso", "walk", "night", "clay", "cut")
STANDARD = VIEWS


def browser_binary():
    candidates = [os.getenv("BLOCKSTUDIO_BROWSER"), os.getenv("MCSTUDIO_BROWSER")]
    candidates += [
        shutil.which(name) for name in ("chromium", "chromium-browser", "google-chrome", "chrome", "msedge")
    ]
    for env in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
        if root := os.getenv(env):
            candidates += [
                Path(root) / "Google/Chrome/Application/chrome.exe",
                Path(root) / "Microsoft/Edge/Application/msedge.exe",
            ]
    candidates += [
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/Applications/Chromium.app/Contents/MacOS/Chromium",
    ]
    for browser in candidates:
        if browser and Path(browser).is_file():
            return str(Path(browser).resolve())
    raise StudioError("no_browser", "Install Chrome/Edge/Chromium or set BLOCKSTUDIO_BROWSER to its binary.")


def _render(page: str, query, *, timeout=90):
    # Never open a supplied file or arbitrary URL. Use a generated document and a fresh profile.
    with tempfile.TemporaryDirectory(prefix="blockstudio-", ignore_cleanup_errors=True) as scratch:
        root = Path(scratch)
        path = save(root / "view.html", page)
        cmd = [
            browser_binary(),
            "--headless",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-background-networking",
            "--disable-component-update",
            "--disable-sync",
            "--disable-extensions",
            "--user-data-dir=" + str(root / "profile"),
            "--use-gl=angle",
            "--use-angle=swiftshader",
            "--enable-unsafe-swiftshader",
            "--virtual-time-budget=6000",
            "--dump-dom",
            path.as_uri() + "?" + urlencode(query),
        ]
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                timeout=timeout,
                check=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except subprocess.TimeoutExpired as exc:
            raise StudioError(
                "render_timeout", "Render timed out. Try fewer views or a smaller group."
            ) from exc
    match = re.search(rb'<pre id="report">([^<]+)</pre>', proc.stdout)
    if not match:
        diag = re.search(rb'<div id="loading"[^>]*>([^<]+)', proc.stdout)
        detail = markup.unescape((diag[1] if diag else proc.stderr[-500:]).decode("utf8", "replace"))
        error = StudioError("renderer", "No screenshot returned by the 3D viewer", detail=detail)
        error.add_note(f"{Path(cmd[0]).name} exited with code {proc.returncode}\n{detail.strip()}")
        raise error
    return json.loads(markup.unescape(match[1].decode()))


def frames(page, query):
    views = query["shots"].split(",")
    w, h = query["w"], query["h"]
    batch = max(1, 14_000_000 // (w * h))
    for i in range(0, len(views), batch):
        subset = views[i : i + batch]
        result = _render(page, {**query, "shots": ",".join(subset)}, timeout=180)
        for view in subset:
            frame = result[view]
            blob = base64.b64decode(frame["png"], validate=True)
            raw = base64.b64decode(frame["pixels"], validate=True)
            require(
                blob.startswith(b"\x89PNG\r\n\x1a\n")
                and len(blob) > 24
                and struct.unpack(">II", blob[16:24]) == (w, h),
                f"Invalid render for {view}",
                "renderer",
            )
            yield view, blob, raw, frame["camera"]


def capture(page, query):
    return {view: blob for view, blob, _, _ in frames(page, query)}


def shot_files(scene, page, query):
    index = snapshot(scene)
    taken = set()
    for view, png, runs, camera in frames(page, query):
        stem = view.replace("/", "__")
        # Flat paths, including nested Unicode markers and reserved Windows names.
        if len(stem.encode("utf8")) > 96:
            stem = "view_" + hashlib.sha256(view.encode("utf8")).hexdigest()[:20]
        try:
            resource("frame:" + stem.lower())
        except StudioError:
            stem = "view_" + str(len(taken)) + "_" + stem.rstrip(".")
        while stem.casefold() in taken:
            stem = "_" + stem
        taken.add(stem.casefold())
        yield (
            view,
            stem,
            {
                ".png": png,
                ".camera.json": (dumps(camera, pretty=True) + "\n").encode("utf8"),
                ".bspick": sidecar(index, png, runs, camera),
            },
        )


def render(
    scene,
    output,
    *,
    assets=(),
    views=None,
    width=None,
    height=None,
    layer=None,
    group=None,
    night=False,
    grid=False,
    eye=None,
    target=None,
    fov=None,
    zoom=None,
    gray=False,
    clip=None,
    ortho_height=None,
    through=False,
    camera=None,
):
    if camera is not None:
        keys(
            camera,
            "eye target projection ortho_height fov width height group grid gray clip night through inverted",
            "eye target",
        )
        require(eye is None and target is None, "Choose either a camera file or an eye/target pair")
        eye, target = camera["eye"], camera["target"]
        require(
            camera.get("projection", "perspective") in ("ortho", "perspective"), "Invalid camera projection"
        )
        if camera.get("projection") == "ortho":
            ortho_height = ortho_height if ortho_height is not None else camera["ortho_height"]
        fov = fov if fov is not None else camera.get("fov")
        width = width if width is not None else camera.get("width")
        height = height if height is not None else camera.get("height")
        clip = clip if clip is not None else camera.get("clip")
        group = group if group is not None else camera.get("group")
        night = night or camera.get("night", False)
        grid = grid or camera.get("grid", False)
        gray = gray or camera.get("gray", False)
        through = through or camera.get("through", False)
    width = 1280 if width is None else width
    height = 896 if height is None else height
    if views is None:
        views = ["hero"] if eye is not None else STANDARD
    require(1 <= len(views) <= 32 and len(set(views)) == len(views), "Provide 1–32 distinct views")
    for view in views:
        require(
            view in VIEWS or view in scene.source.get("cameras", {}) or view in scene.markers,
            f"Unknown view {view!r}",
            "unknown_view",
            allowed=list(VIEWS),
        )
    require((eye is None) == (target is None), "Custom camera needs --eye and --target")
    query = {
        "w": integer(width, 128, 4096),
        "h": integer(height, 128, 4096),
        "shots": ",".join(views),
        "night": int(night),
        "grid": int(grid),
        "gray": int(gray),
        "through": int(through),
    }
    if camera is not None and camera.get("inverted"):
        query["inverted"] = 1
    if clip is not None:
        require(len(clip) == 6, "Expected six clip bounds")
        for i, n in enumerate(scene.size):
            integer(clip[i], 0, n - 1)
            integer(clip[i + 3], clip[i], n - 1)
        query["clip"] = ",".join(map(str, clip))
    if ortho_height is not None:
        require(
            eye is not None and 0.01 <= number(ortho_height) <= 1e6,
            "Use --eye --target with a positive --ortho-height",
        )
        query["ortho"] = ortho_height
    if eye is not None:
        require(
            len(views) == 1 and len(eye) == len(target) == 3 and tuple(eye) != tuple(target),
            "Use one view for an explicit eye and a distinct target",
        )
        for k, vector in (("eye", eye), ("target", target)):
            query[k] = ",".join(str(number(n)) for n in vector)
    if fov is not None:
        require(15 <= number(fov) <= 120, "FOV must be between 15 and 120")
        query["fov"] = fov
    if zoom is not None:
        require(0.15 <= number(zoom) <= 35, "Zoom must be between 0.15 and 35")
        query["zoom"] = zoom
    if layer is not None:
        query["y"] = integer(layer, 0, scene.size[1] - 1)
    if group:
        require(group in scene.groups, f"Unknown group {group}", "unknown_group")
        query["group"] = group
    require(len(views) * width * height <= 80_000_000, "Reduce screenshot count or resolution", "limit")
    report = {}
    page = html(scene, assets=assets, report=report, clip=clip, group=group)
    if gray or set(views) == {"clay"}:
        report["gray"] = True
        report["texture_hint"] = "灰模视图已启用，材质统计仅表示可用资源。"
    shots = {}
    for view, stem, files in shot_files(scene, page, query):
        for suffix, content in files.items():
            save(Path(output) / (stem + suffix), content)
        shots[view] = str(Path(output) / (stem + ".png"))
    return {
        "id": scene.id,
        "shots": shots,
        "width": width,
        "height": height,
        "sidecars": [".camera.json", ".bspick"],
        "static_adapters": report.get("static_adapters", []),
        **{k: v for k, v in report.items() if k not in ("fallback", "manual_states")},
    }
