"""Self-contained workbench and an optional, single-document loopback editing session."""

from __future__ import annotations

import json
import secrets
import tempfile
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import studio_common
from studio_common.browser import choices, launch
from studio_common.notice import licensed_html

from .compiler import MAP_COLORS, SOUNDS
from .examples import chocolate, furnishing_materials, workshop
from .project import Project, save_bytes
from .templates import DOMAINS, FAMILY, FORMS, ZH, combinations, selector, shapes
from .textures import PATTERNS
from .validation import MAX_SOURCE, VERSION, decode, dump, mapping, number, require, string

VIEW = Path(__file__).parent / "view"
COMMON = Path(studio_common.__file__).parent


def resources(pack):
    return {
        "report": pack.report(),
        "images": pack.textures.images(),
        "inputs": pack.textures.inputs,
        "aliases": pack.textures.aliases,
        "domains": {b.key: b.domains for b in pack.blocks.values()},
    }


def payload(project, selected=None, *, live=False, template=None):
    pack = project.compile()
    if selected is not None:
        selected = string(selected, "block").removeprefix(pack.ns + ":")
        require(selected in pack.blocks, f"Unknown block {selected}")
    samples = workshop(pack.ns)
    cocoa = chocolate(pack.ns)
    sample_materials = furnishing_materials(cocoa)
    registry = {
        form: {selector(p): shapes(form, p) for p in combinations(domains)}
        for form, domains in DOMAINS.items()
    }
    return {
        "version": VERSION,
        "live": live,
        "source": project.document,
        "selected": selected,
        "label": template,
        "compiled": resources(pack),
        "registry": registry,
        "native": DOMAINS,
        "forms": FORMS,
        "family": FAMILY,
        "names": ZH,
        "patterns": PATTERNS,
        "sounds": SOUNDS,
        "mapColors": MAP_COLORS,
        "prefabs": samples.document["blocks"],
        "library": sample_materials.document["textures"],
        "chocolate": cocoa.document["families"]["milk_chocolate"],
        "libraryImages": sample_materials.compile().textures.images(),
    }


def html(project, selected=None, *, live=False, label=None):
    boot = payload(project, selected, live=live, template=label)
    data = (
        dump(boot, compact=True)
        .decode("utf-8")
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
    )
    base = (VIEW / "index.html").read_text("utf-8")
    script = "\n".join(
        path.read_text("utf-8")
        for path in (
            COMMON / "core.js",
            VIEW / "scene.js",
            VIEW / "viewport.js",
            VIEW / "behavior.js",
            VIEW / "editor.js",
        )
    )
    return licensed_html(
        base.replace("@STYLE@", (VIEW / "style.css").read_text("utf-8"))
        .replace("@SCRIPT@", script)
        .replace("@BOOT@", data)
    )


def preview(project, output, selected=None):
    path = Path(output)
    require(path.suffix.lower() == ".html", "Use an .html preview path")
    save_bytes(path, html(project, selected).encode())
    return {"ok": True, "path": str(path.resolve()), "revision": project.revision}


class Session:
    def __init__(self, source, selected=None):
        self.path = Path(source).resolve(strict=True)
        self.selected = selected
        self.token = "/" + secrets.token_urlsafe(24) + "/"
        self.project().compile()

    def project(self):
        return Project.read(self.path)

    def command(self, body):
        if isinstance(body, dict) and body.get("action") == "bundle":
            from .export import archive

            mapping(body, "request", ("action", "source", "mode", "package", "strict"))
            current = Project.from_dict(body.get("source"), base=self.path.parent)
            return archive(
                current.compile(strict=body.get("strict", False)),
                mode=body.get("mode", "standalone"),
                package=body.get("package"),
            )
        mapping(body, "request", ("action", "source", "expected"))
        action = body.get("action")
        require(action in ("validate", "save"), "Unknown editor request")
        current = Project.from_dict(body.get("source"), base=self.path.parent)
        result = resources(current.compile())
        if action == "save":
            expected = string(body.get("expected"), "expected")
            current.save(self.path, expected=expected)
        return {"ok": True, "compiled": result, "saved": action == "save"}


def make_server(source, selected=None, port=0):
    session = Session(source, selected)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, status, data, mime="application/json"):
            self.send_response(status)
            self.send_header("Content-Type", mime if mime == "application/zip" else mime + "; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
            )
            self.end_headers()
            self.wfile.write(data)

        def valid_path(self):
            return self.path == session.token and self.headers.get("Host") == self.server.host

        def do_GET(self):
            if not self.valid_path():
                return self.reply(404, b"{}")
            try:
                page = html(session.project(), session.selected, live=True, label=session.path.name)
                self.reply(200, page.encode(), "text/html")
            except (OSError, ValueError, RuntimeError) as exc:
                self.reply(400, dump({"ok": False, "error": str(exc)}))

        def do_POST(self):
            if not self.valid_path() or self.headers.get("Origin") != "http://" + self.server.host:
                self.reply(403, b"{}")
                # On Windows, closing with unread input can reset the socket before the
                # client gets the 403. Discard a bounded body without parsing or acting on it.
                try:
                    remaining = int(self.headers.get("Content-Length", "0"))
                    if 0 < remaining <= MAX_SOURCE:
                        self.connection.settimeout(0.5)
                        self.rfile.read(remaining)
                except (OSError, ValueError):
                    pass
                return
            try:
                require(self.headers.get_content_type() == "application/json", "Expected JSON")
                size = number(
                    int(self.headers.get("Content-Length", "-1")), "length", 1, MAX_SOURCE, integer=True
                )
                result = session.command(decode(self.rfile.read(size)))
                if isinstance(result, bytes):
                    self.reply(200, result, "application/zip")
                else:
                    self.reply(200, dump(result, compact=True))
            except (OSError, ValueError, RuntimeError) as exc:
                self.reply(409 if "conflict" in str(exc) else 400, dump({"ok": False, "error": str(exc)}))

    server = ThreadingHTTPServer(("127.0.0.1", number(port, "port", 0, 65535, integer=True)), Handler)
    server.host = "127.0.0.1:" + str(server.server_port)
    server.url = "http://" + server.host + session.token
    return server


def serve(source, *, selected=None, port=0, open_browser=True):
    with make_server(source, selected, port) as server:
        print(json.dumps({"ok": True, "url": server.url, "file": str(Path(source).resolve())}), flush=True)
        if open_browser:
            webbrowser.open(server.url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


def render(
    project,
    output,
    selected=None,
    *,
    width=1280,
    height=900,
    state=None,
    tick=0,
    clip=None,
    layers=None,
    editor=False,
):
    from playwright.sync_api import Error as BrowserError
    from playwright.sync_api import sync_playwright

    require(Path(output).suffix.lower() == ".png", "Use a .png output path")
    number(tick, "tick", 0, 1200)
    if clip is not None:
        string(clip, "clip")
    size = {
        "width": number(width, "width", 480, 4096, integer=True),
        "height": number(height, "height", 360, 4096, integer=True),
    }
    with tempfile.TemporaryDirectory() as temp, sync_playwright() as driver:
        path = Path(temp) / "editor.html"
        path.write_text(html(project, selected), "utf-8")
        browser = launch(driver, choices(), [])
        try:
            page = browser.new_page(viewport=size)
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(path.as_uri())
            details = page.evaluate(
                "async options => await window.propstudio.frame(options)",
                {"state": state or {}, "tick": tick, "clip": clip, "layers": layers, "editor": editor},
            )
            require(not errors, "Browser error: " + " ".join(errors))
            data = page.screenshot(type="png")
        except BrowserError as exc:
            raise ValueError(f"Could not render the preview: {str(exc).splitlines()[0]}") from exc
        finally:
            browser.close()
    out = save_bytes(output, data)
    return {"ok": True, "path": str(out), "view": details, **size}
