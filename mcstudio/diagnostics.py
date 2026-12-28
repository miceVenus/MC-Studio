"""Offline capability checks. Never launch Gradle, install packages or open a game."""

import os
import shutil
import subprocess
from importlib.util import find_spec

from studio_common import browser, jdk, project


def _node():
    binary = project.node_binary()
    result = {"path": binary, "source": "PATH" if shutil.which("node") else "playwright" if binary else None}
    try:
        result.update(project.node_request(project.HERE / "capture.cjs", {"action": "probe"}, timeout=8))
        result["ok"] = int(result["version"].split(".")[0]) >= 20
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        result.update(ok=False, error=str(exc))
    return result


def _java(assets):
    result = {"ok": False}
    try:
        home = jdk.find_jdk21()
        if home:
            ext = ".exe" if os.name == "nt" else ""
            version = next(
                line
                for line in (home / "release").read_text(encoding="utf-8-sig").splitlines()
                if line.startswith("JAVA_VERSION=")
            )
            result.update(
                home=str(home),
                version=version.split("=", 1)[1].strip('"'),
                ok=all((home / "bin" / (exe + ext)).is_file() for exe in ("java", "javac")),
            )
    except (OSError, ValueError, StopIteration) as exc:
        result["error"] = str(exc)
    wrappers = []
    for folder in ("EntityStudio/runtime", "GameBridge", "BlockStudio/bridge"):
        base = assets / folder
        script = base / ("gradlew.bat" if os.name == "nt" else "gradlew")
        if script.is_file() and all(
            (base / "gradle/wrapper" / ("gradle-wrapper." + ext)).is_file() for ext in ("jar", "properties")
        ):
            wrappers.append(str(script))
    return result, {"path": shutil.which("gradle"), "wrappers": wrappers}


def _test_frame():
    try:
        from VFXStudio import Project

        doc = Project.example().doc
        options = project.render_options("vfx", doc, {"width": 320, "height": 220})
        frame = project.run_js("vfx", "capture", doc, {**options, "diagnostic": True})
        return {"ok": frame["png"].startswith("data:image/png;base64,iVBOR"), **frame["driver"]}
    except (ImportError, OSError, ValueError, subprocess.TimeoutExpired) as exc:
        return {"ok": False, "error": str(exc)}


def environment(assets, *, check_browser=False):
    node = _node()
    java, gradle = _java(assets)
    hints = []
    backend = os.getenv("MCSTUDIO_CAPTURE", "auto")
    capture = {
        "mode": backend,
        "pythonPlaywright": find_spec("playwright") is not None,
        "nodePlaywright": bool(node.get("playwright")),
    }
    if backend not in ("node", "python", "auto"):
        hints.append("Set MCSTUDIO_CAPTURE to auto, node or python.")
    elif backend == "node" and not capture["nodePlaywright"]:
        hints.append("Install npm playwright or use MCSTUDIO_CAPTURE=auto.")
    elif not capture["pythonPlaywright"] and (backend == "python" or not capture["nodePlaywright"]):
        hints.append("Install Python Playwright to enable PNG capture.")
    for key in ("vfxWorld", "entity"):
        try:
            capture[key] = browser.choices(entity=key == "entity")
        except ValueError as exc:
            hints.append(str(exc))
    try:
        from blockstudio.render import browser_binary

        capture["block"] = browser_binary()
    except (ImportError, OSError, ValueError) as exc:
        hints.append(str(exc))
    if not node["ok"]:
        hints.append(
            "VFX/World headless processing needs Node.js 20+ on PATH or bundled with Python Playwright."
        )
    if not java["ok"]:
        hints.append("For Java exports and game builds, set JDK21_HOME to a full JDK 21.")
    if not gradle["path"] and not gradle["wrappers"]:
        hints.append("Use a Gradle wrapper in the target mod or install Gradle.")
    if check_browser:
        capture["test"] = _test_frame()
        if not capture["test"]["ok"]:
            hints.append("Check MCSTUDIO_BROWSER or run python -m playwright install chromium.")
    return {
        "node": node,
        "capture": capture,
        "jdk21": java,
        "gradle": gradle,
        "hints": list(dict.fromkeys(hints)),
    }
