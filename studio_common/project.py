"""Portable project API. Browser and agent share one JS validator/simulation."""

from __future__ import annotations

import base64
import copy
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from importlib.util import find_spec
from pathlib import Path

from .atomic import publish_atomic
from .browser import choices

HERE = Path(__file__).resolve().parent
ROOTS = {"vfx": HERE.parent / "VFXStudio", "world": HERE.parent / "WorldStudio"}
MB = 1_048_576


class StudioError(ValueError):
    def __init__(self, message, field=None):
        self.field = field
        super().__init__(message)


def _pairs(seq):
    out = {}
    for k, v in seq:
        if k in out:
            raise StudioError(f"Duplicate key: {k}")
        out[k] = v
    return out


def loads(text):
    def reject(value):
        raise StudioError(f"Invalid number: {value}")

    data = json.loads(text, parse_constant=reject, object_pairs_hook=_pairs)
    json.dumps(data, allow_nan=False)
    return data


def read(path):
    path = Path(path)
    if not path.is_file() or path.stat().st_size > 48 * MB:
        raise StudioError(f"Expected a local JSON file, at most 48 MiB: {path}")
    return loads(path.read_text(encoding="utf-8-sig"))


def encode(doc):
    return json.dumps(doc, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def revision(doc):
    return sha(encode(doc).encode("utf-8"))


def readable(data):
    return (json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")


def fresh(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as out:
        out.write(data)


def save(path, doc):
    fresh(path, readable(doc))


@contextmanager
def staged_directory(output):
    """Publish a new directory only after all writes and checks succeed."""
    target = Path(output).absolute()
    if os.path.lexists(target):
        raise FileExistsError(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as temp:
        staged = Path(temp) / "output"
        staged.mkdir()
        yield staged
        publish_atomic(staged, target, replace=False)


def run_js(studio, action, source, options=None, *, reference=None, timeout=135):
    if studio not in ROOTS:
        raise StudioError("Unknown Studio")
    task = {
        "studio": studio,
        "action": action,
        "source": source,
        "options": options or {},
        "reference": reference,
    }
    if action != "capture":
        return node_request(HERE / "dispatch.cjs", task, timeout=timeout)
    task["browsers"] = choices()
    backend = os.getenv("MCSTUDIO_CAPTURE", "auto")
    if backend not in {"auto", "node", "python"}:
        raise StudioError("MCSTUDIO_CAPTURE must be auto, node or python")
    if backend == "python":
        return _python_capture(task, timeout)
    try:
        return node_request(HERE / "capture.cjs", task, timeout=timeout)
    except _BrowserUnavailable as node_error:
        if backend == "node":
            raise StudioError(
                f"{node_error}. Install npm playwright or use MCSTUDIO_CAPTURE=auto"
            ) from node_error
        try:
            return _python_capture(task, timeout)
        except StudioError as exc:
            raise StudioError(f"Node Playwright: {node_error}. Python Playwright: {exc}") from exc


class _BrowserUnavailable(StudioError):
    """Only driver discovery or launch can trigger a backend switch."""


def node_binary():
    if node := shutil.which("node"):
        return node
    # The Python wheel can also supply Node for the shared validation/simulation engine.
    spec = find_spec("playwright")
    if spec and spec.origin:
        bundled = Path(spec.origin).parent / "driver" / ("node.exe" if os.name == "nt" else "node")
        if bundled.is_file():
            return str(bundled)
    return None


def _python_capture(task, timeout):
    return _request([sys.executable, "-m", "studio_common.capture"], task, HERE.parent, timeout)


def node_request(filename, task, *, timeout=135):
    node = node_binary()
    if not node:
        error = _BrowserUnavailable if filename.name == "capture.cjs" else StudioError
        raise error("Install Node.js 20+ or Python Playwright with its bundled Node runtime.")
    return _request([node, str(filename)], task, HERE, timeout)


def _request(command, task, directory, timeout):
    # File data is passed on stdin, never as code, command lines or module names.
    env = {k: v for k, v in os.environ.items() if k.upper() != "NODE_OPTIONS"}
    p = subprocess.run(
        command,
        cwd=directory,
        input=encode(task).encode("utf-8"),
        capture_output=True,
        timeout=timeout,
        env=env,
    )
    try:
        reply = json.loads(p.stdout)
    except (ValueError, UnicodeError) as e:
        raise StudioError(
            p.stderr.decode("utf-8", "replace")[-1500:] or "The simulation did not complete"
        ) from e
    if not reply.get("ok") or p.returncode:
        if reply.get("code") == "browser_unavailable":
            raise _BrowserUnavailable(reply["error"])
        if reply.get("file") and reply.get("hint"):
            from .exchange import ExchangeError

            raise ExchangeError(
                reply["file"], reply.get("field"), reply.get("expected"), reply.get("actual"), reply["hint"]
            )
        raise StudioError(reply.get("error", "Unexpected error"), reply.get("field"))
    return reply["result"]


def _select(parent, part, final):
    if isinstance(parent, list):
        if part.isdecimal():
            index = int(part)
        else:
            matches = [
                i for i, node in enumerate(parent) if isinstance(node, dict) and node.get("id") == part
            ]
            if len(matches) != 1:
                raise StudioError("Expected a unique element ID", part)
            index = matches[0]
        if index >= len(parent):
            raise StudioError("List index out of bounds", part)
        return index
    if (
        isinstance(parent, dict)
        and (part in parent or final)
        and part not in {"__proto__", "constructor", "prototype"}
    ):
        return part
    raise StudioError("Field does not exist", part)


def update(doc, path, val):
    if not isinstance(path, str) or not path or not re.fullmatch(r"[a-zA-Z0-9_./~-]{1,256}", path):
        raise StudioError("Expected a dotted path or JSON pointer", path)
    parts = path[1:].split("/") if path.startswith("/") else path.split(".")
    if not all(parts):
        raise StudioError("Empty path component", path)
    if doc.get("format") == "studio-grid/1":
        raise StudioError("Sampled columns are read-only. Generate a new capture.")
    if doc.get("format") == "world-review/1" and not (
        parts[0] == "view" or parts[:2] in (["scene", "environment"], ["scene", "camera"])
    ):
        raise StudioError("Only view, environment and camera are editable on a sampled project.")
    obj = doc
    for part in parts[:-1]:
        obj = obj[_select(obj, part, False)]
    key = _select(obj, parts[-1], True)
    was = obj[key] if isinstance(obj, list) or key in obj else None
    obj[key] = copy.deepcopy(val)
    return {"path": path, "before": was, "after": val}


def inline_html(studio, doc):
    from .notice import licensed_html

    base = ROOTS[studio]
    html = (base / "index.html").read_text(encoding="utf-8")
    html = re.sub(r'<a class="studio-link [^"]*"[^>]*>[^<]*</a>', "", html)

    def insert(match):
        path = (base / match[1]).resolve()
        if path.parent not in (HERE, base):
            raise StudioError(f"Unexpected component: {path}")
        text = path.read_text(encoding="utf-8")
        if path.suffix == ".css":
            return "<style>\n" + text + "\n</style>"
        return "<script>\n" + text.replace("</script", r"<\/script") + "\n</script>"

    html = re.sub(r'<link rel="stylesheet" href="([^"]+)">', insert, html)
    html = re.sub(r'<script src="([^"]+)"></script>', insert, html)
    # Parse as data. The closing tag and Unicode separators cannot be injected by a user label.
    payload = json.dumps(encode(doc), ensure_ascii=True).replace("<", r"\u003c").replace(">", r"\u003e")
    boot = "<script>window.STUDIO_SOURCE=JSON.parse(" + payload + ");</script>"
    return licensed_html(html.replace("<!-- STUDIO_SOURCE -->", boot)).encode("utf-8")


def renderer_revision(studio):
    """Include capture code and project-specific drawing code. Ignore fixture data unrelated to this scene."""
    base = ROOTS[studio]
    common = [HERE / item for item in ("core.js", "view.js", "capture.cjs", "capture-page.js", "ui.js")]
    files = ["engine.js", "renderer.js", "app.js", "presets.js"]
    if studio == "world":
        files.extend(["density.js", "maps.js"])
    return revision(
        {p.name: sha(p.read_bytes().replace(b"\r\n", b"\n")) for p in [*common, *(base / f for f in files)]}
    )


@contextmanager
def edit_lock(path):
    lock = path.with_name("." + path.name + ".editing")
    try:
        with lock.open("x", encoding="utf-8") as fd:
            fd.write(str(os.getpid()))
    except FileExistsError as e:
        raise StudioError(f"Concurrent edit: {lock}") from e
    try:
        yield
    finally:
        lock.unlink(missing_ok=True)


def history_dir(path):
    return path.parent / ("." + path.name + ".history")


def replace_versioned(path, previous, doc):
    with edit_lock(path):
        rev = revision(previous)
        if revision(read(path)) != rev:
            raise StudioError("Revision conflict: source changed on disk")
        folder = history_dir(path)
        if folder.is_symlink() or folder.resolve().parent != path.parent.resolve():
            raise StudioError("The revision directory must be adjacent to the document")
        snapshot = folder / (rev + ".json")
        if not snapshot.exists():
            save(snapshot, previous)
        elif revision(read(snapshot)) != rev:
            raise StudioError("Invalid prior revision snapshot")
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
            tmp.write(readable(doc))
        try:
            publish_atomic(tmp.name, path)
        finally:
            Path(tmp.name).unlink(missing_ok=True)


class Project:
    """An immutable source snapshot. Construct a fresh instance after accepting a patch."""

    studio: str

    def __init__(self, source):
        self.path = Path(source).absolute() if isinstance(source, (Path, str)) else None
        self.doc = read(self.path) if self.path is not None else copy.deepcopy(source)
        if not isinstance(self.doc, dict):
            raise StudioError("The root document must be an object")
        self.revision = revision(self.doc)

    @classmethod
    def example(cls, preset=None, **opts):
        return cls(run_js(cls.studio, "init", None, {"preset": preset, **opts}))

    def request(self, action, **params):
        return run_js(self.studio, action, self.doc, params)

    def validate(self):
        return {**self.request("validate"), "revision": self.revision}

    def write(self, output):
        result = self.validate()
        save(output, self.doc)
        return {**result, "path": str(Path(output).absolute())}

    def inspect(self, **opts):
        return self.request("inspect", **opts)

    def analyze(self, **opts):
        return self.request("analyze", **opts)

    def patch(self, changes, *, expect=None, output=None, dry_run=False):
        if not isinstance(changes, dict) or not 1 <= len(changes) <= 256:
            raise StudioError("Provide 1 to 256 field updates")
        candidate = copy.deepcopy(self.doc)
        edits = [update(candidate, key, val) for key, val in changes.items()]
        return self._accept(candidate, expect, output, dry_run, edits=edits)

    def history(self):
        if self.path is None:
            raise StudioError("An on-disk source is required for history")
        folder = history_dir(self.path)
        if folder.is_symlink() or folder.resolve().parent != self.path.parent.resolve():
            raise StudioError("Invalid history directory")
        paths = [
            p
            for p in folder.glob("*.json")
            if re.fullmatch("[0-9a-f]{64}", p.stem) and not p.is_symlink() and p.is_file()
        ]
        return {
            "current": self.revision,
            "revisions": [p.stem for p in sorted(paths, key=lambda p: p.stat().st_mtime_ns, reverse=True)],
        }

    def restore(self, prefix, *, expect=None, output=None, dry_run=False):
        if len(prefix) < 8:
            raise StudioError("Revision prefix must be at least 8 characters")
        candidates = [r for r in self.history()["revisions"] if r.startswith(prefix)]
        if len(candidates) != 1:
            raise StudioError("No unique matching revision")
        path = history_dir(self.path) / (candidates[0] + ".json")
        if path.is_symlink() or path.resolve().parent.parent != self.path.parent.resolve():
            raise StudioError("Invalid snapshot path")
        doc = read(path)
        if revision(doc) != candidates[0]:
            raise StudioError("Invalid revision snapshot")
        return self._accept(doc, expect, output, dry_run, restored=candidates[0])

    def _accept(self, doc, expect, output, dry_run, **metadata):
        if expect is not None and (
            not isinstance(expect, str) or len(expect) < 8 or not self.revision.startswith(expect)
        ):
            raise StudioError("Revision conflict: expected " + str(expect) + ", observed " + self.revision)
        new = type(self)(doc)
        info = new.validate()
        if not dry_run:
            if output:
                save(output, doc)
            elif self.path is not None:
                if not expect:
                    raise StudioError(
                        "For in-place edits supply --expect REV from validate, or write a new --out"
                    )
                if new.revision != self.revision:
                    replace_versioned(self.path, self.doc, doc)
            else:
                raise StudioError("Choose an output for this in-memory project")
        return {
            "previous": self.revision,
            "dry_run": dry_run,
            "path": str(output or self.path or ""),
            **metadata,
            **info,
        }

    def preview(self, output):
        self.validate()
        fresh(output, inline_html(self.studio, self.doc))
        return {"preview": str(Path(output).absolute()), "revision": self.revision}

    def build(self, directory):
        check = self.validate()
        report = self.analyze()
        target = Path(directory).absolute()
        with staged_directory(target) as folder:
            kind = self.doc["format"].split("/")[0]
            save(folder / f"source.{kind}.json", self.doc)
            fresh(folder / "preview.html", inline_html(self.studio, self.doc))
            save(folder / "analysis.json", report)
            manifest = {
                "studio": self.studio,
                "format": self.doc["format"],
                "revision": self.revision,
                "checks": check,
                "files": {p.name: sha(p.read_bytes()) for p in sorted(folder.iterdir())},
            }
            save(folder / "manifest.json", manifest)
        return {"directory": str(target), **manifest}

    def render(self, output, *, reference=None, **kwargs):
        self.validate()
        options = render_options(self.studio, self.doc, kwargs)
        if reference:
            reference.validate()
            if reference.studio != self.studio:
                raise StudioError("Comparison requires two projects from the same Studio")
            if self.studio == "vfx" and any(t > reference.doc["duration"] for t in options["ticks"]):
                raise StudioError("Select ticks within both timelines", "ticks")
            if self.studio == "vfx":
                filtered = set(options.get("mute", []))
                if "solo" in options:
                    filtered.add(options["solo"])
                if filtered - {t["id"] for t in reference.doc["tracks"]}:
                    raise StudioError("Filtered tracks must exist in both projects")
        file = Path(output)
        sidecar = file.with_suffix(file.suffix + ".json")
        if file.exists() or sidecar.exists():
            raise StudioError("Select a fresh output filename")
        renderer = renderer_revision(self.studio)
        response = run_js(
            self.studio, "capture", self.doc, options, reference=reference.doc if reference else None
        )
        data = base64.b64decode(response.pop("png").split(",", 1)[1], validate=True)
        if not data.startswith(b"\x89PNG\r\n\x1a\n"):
            raise StudioError("No PNG was returned; reduce image count or resolution")
        metadata = {
            "format": "studio-capture/1",
            "studio": self.studio,
            "renderer": renderer,
            "revision": self.revision,
            "reference": reference.revision if reference else None,
            "options": options,
            "sha256": sha(data),
            **response,
        }
        metadata["metadataSha256"] = revision(metadata)
        fresh(file, data)
        save(sidecar, metadata)
        return {
            "png": str(file.absolute()),
            "metadata": str(sidecar.absolute()),
            "pixels": metadata["pixels"],
            "revision": self.revision,
        }

    def probe(self, image, pixel, radius=5):
        self.validate()
        file = Path(image)
        sidecar = file.with_suffix(file.suffix + ".json")
        if file.is_symlink() or sidecar.is_symlink() or file.resolve().parent != sidecar.resolve().parent:
            raise StudioError("Keep the original render and its metadata together")
        meta = read(sidecar)
        if not isinstance(meta, dict) or meta.get("revision") != self.revision:
            raise StudioError("This image was captured from a different source revision")
        if meta.get("format") != "studio-capture/1" or meta.get("studio") != self.studio:
            raise StudioError("Re-render this image with the current studio-capture/1 metadata")
        if meta.pop("metadataSha256", None) != revision(meta):
            raise StudioError("Camera or capture metadata changed. Re-render the image.")
        if meta.get("renderer") != renderer_revision(self.studio):
            raise StudioError("The renderer changed. Re-render the source before sampling its pixels.")
        if file.stat().st_size > 128 * MB or sha(file.read_bytes()) != meta["sha256"]:
            raise StudioError("PNG was modified; use the original render")
        if meta.get("reference") or len(meta["details"]) != 1 or meta["options"].get("caption"):
            raise StudioError("Select a single uncropped render, not a comparison or contact sheet")
        opts = render_options(self.studio, self.doc, meta["options"])
        if not (
            isinstance(pixel, (list, tuple))
            and len(pixel) == 2
            and all(
                type(v) is int and 0 <= v < maximum
                for v, maximum in zip(pixel, (opts["width"], opts["height"]), strict=True)
            )
        ):
            raise StudioError("Pixel outside the original image")
        if type(radius) is not int or radius < 0 or radius > 100:
            raise StudioError("Radius must be 0 to 100 pixels")
        opts.update(camera=meta["camera"], pixel=pixel, radius=radius)
        return run_js(self.studio, "capture", self.doc, opts)


def render_options(studio, doc, options):
    args = {k: v for k, v in options.items() if v is not None}
    allowed = {"width", "height", "columns", "camera", "caption"}
    if studio == "vfx":
        allowed.update(("tick", "ticks", "solo", "mute", "stage", "bloom"))
        if args.get("stage", "altar") not in ("altar", "empty", "grid"):
            raise StudioError("Expected stage altar, empty or grid")
        if "tick" in args and "ticks" in args:
            raise StudioError("Choose tick or ticks")
        args.setdefault("ticks", [args.pop("tick", int(doc["duration"] * 0.65))])
        frames = args["ticks"]
        if not isinstance(frames, list) or not all(
            type(t) in (float, int) and 0 <= t <= doc["duration"] for t in frames
        ):
            raise StudioError("Ticks must be inside the timeline")
        ids = {a["id"] for a in doc["tracks"]}
        for name in ([args["solo"]] if "solo" in args else []) + list(args.get("mute", [])):
            if name not in ids:
                raise StudioError("No track " + str(name))
        if "bloom" in args and not 0 <= args["bloom"] <= 3:
            raise StudioError("Bloom outside [0, 3]")
        size = (1200, 675) if len(frames) == 1 else (448, 252)
    else:
        allowed.update(("view", "mode", "raw", "environments", "names", "time"))
        frames = args.get("environments", [{}])
        if not isinstance(frames, list) or not all(isinstance(row, dict) for row in frames):
            raise StudioError("Expected an array of environment overrides")
        if "mode" in args and args["mode"] not in ("map", "terrain", "slice", "noise"):
            raise StudioError("Unknown world view")
        size = (1024, 1024) if args.get("mode") == "map" else ((800, 490) if len(frames) > 1 else (1200, 740))
    if set(args) - allowed:
        raise StudioError("Unexpected render options " + str(sorted(set(args) - allowed)))
    width, height = args.setdefault("width", size[0]), args.setdefault("height", size[1])
    cols = args.setdefault("columns", 4 if studio == "vfx" else 2)
    if not all(type(v) is int for v in (width, height, cols)) or not (
        1 <= cols <= 12 and 1 <= len(frames) <= 48
    ):
        raise StudioError("Expected integer dimensions, 1–12 columns and 1–48 frames")
    cols = min(cols, len(frames))
    if not (
        128 <= width <= 4096
        and 96 <= height <= 4096
        and width * cols <= 8192
        and (height + 36) * ((len(frames) + cols - 1) // cols) <= 8192
        and width * height * len(frames) <= 24_000_000
    ):
        raise StudioError("Invalid render size or image larger than 24 MP")
    return args
