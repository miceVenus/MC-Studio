"""Offline reports with bounded detail and no external scripts or network access."""

import base64
from pathlib import Path

from .common import dumps


def page(report, png=None):
    folder = Path(__file__).parent / "view"
    doc = (folder / "audit.html").read_text(encoding="utf8")
    js = (folder / "audit.js").read_text(encoding="utf8")
    data = {k: v for k, v in report.items() if k not in ("request", "pools", "by_block")}
    if png is not None:
        data["png"] = "data:image/png;base64," + base64.b64encode(png).decode("ascii")
    else:
        data["omitted"] = max(0, len(data["blocks"]) - 20000)
        data["blocks"] = data["blocks"][:20000]
    payload = dumps(data).replace("<", r"\u003c").replace(">", r"\u003e").replace("&", r"\u0026")
    return doc.replace("@@SCRIPT@@", js).replace("@@PAYLOAD@@", payload)
