"""Shared Chromium selection. Import Playwright only when a capture is requested."""

import os
import shutil
import sys
from pathlib import Path


def choices(*, entity=False):
    """Playwright launch options in order, preserving the module-specific override."""
    override = "ENTITYSTUDIO_BROWSER" if entity and os.getenv("ENTITYSTUDIO_BROWSER") else "MCSTUDIO_BROWSER"
    path = os.getenv(override)
    if path:
        if not Path(path).is_file():
            raise ValueError(f"{override} must point to an installed Chromium-based browser")
        return [{"executable_path": str(Path(path).resolve())}]
    channels = (
        ("chrome", "msedge", None)
        if entity
        else (("msedge", "chrome", None) if sys.platform == "win32" else (None, "chrome"))
    )
    result = [{"channel": name} if name else {} for name in channels]
    for name in ("chromium", "chromium-browser"):
        if exe := shutil.which(name):
            result.append({"executable_path": exe})
    return result


def launch(driver, candidates, args):
    from playwright.sync_api import Error

    errors = []
    for choice in candidates:
        try:
            return driver.chromium.launch(headless=True, args=args, **choice)
        except Error as exc:
            errors.append(str(exc).partition("\n")[0])
    raise RuntimeError(
        "Cannot start Chromium. Set MCSTUDIO_BROWSER or run python -m playwright install chromium. "
        + " | ".join(errors)
    )
