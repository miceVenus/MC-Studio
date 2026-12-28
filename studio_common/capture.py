"""Python Playwright worker. Keep optional dependencies and event loops out of the calling process."""

import json
import re
import sys
from pathlib import Path

from .browser import launch

HERE = Path(__file__).resolve().parent


def render(request):
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise RuntimeError("Install Python Playwright with python -m pip install playwright") from exc

    folder = {"vfx": "VFXStudio", "world": "WorldStudio"}[request["studio"]]
    entry = (HERE.parent / folder / "index.html").as_uri()
    options = request["options"]

    def one(source, camera):
        page = browser.new_page(viewport={"width": 1320, "height": 820})
        errors = []
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        page.route(re.compile("^https?:"), lambda route: route.abort())
        page.add_init_script(path=HERE / "capture-page.js")
        # Quote the serialized document as a string, including any script-like user data.
        encoded = json.dumps(json.dumps(source, allow_nan=False))
        page.add_init_script(script=f"window.STUDIO_SOURCE = JSON.parse({encoded})")
        page.goto(entry)
        if errors:
            raise RuntimeError("; ".join(errors))
        result = page.evaluate("o => window.studioCaptureFrame(o)", {**options, "camera": camera})
        if errors:
            raise RuntimeError("; ".join(errors))
        return page, result

    with sync_playwright() as driver:
        browser = launch(
            driver, request["browsers"], ["--disable-background-networking", "--disable-extensions"]
        )
        try:
            page, frame = one(request["source"], options.get("camera"))
            if options.get("pixel"):
                return frame
            other = None
            if request["reference"] is not None:
                second, other = one(request["reference"], frame["camera"])
                second.close()
                frame["other"] = other["details"]
            stats = page.evaluate(
                "m => window.studioCaptureMetrics(m)",
                {"a": frame["png"], "b": other["png"] if other else None},
            )
            frame["png"] = stats.pop("png", frame["png"])
            frame["pixels"] = stats
            if options.get("diagnostic"):
                frame["driver"] = {"backend": "python", "version": browser.version}
            return frame
        finally:
            browser.close()


if __name__ == "__main__":
    try:
        result = render(json.load(sys.stdin.buffer))
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc)[:2000]}))
        raise SystemExit(1) from None
    print(json.dumps({"ok": True, "result": result}, allow_nan=False))
