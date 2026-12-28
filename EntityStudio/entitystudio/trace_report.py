"""Portable combat replay, JSON and flattened contacts. Never overwrite previous runs."""

from __future__ import annotations

import csv
import tempfile
import uuid
from pathlib import Path

from .compiler import home, publish_atomic
from .schema import encode, require, revision


def _rows(report):
    for f in report["frames"]:
        for name, c in f["contacts"].items():
            # Avoid treating user-provided identifiers as spreadsheet formulas.
            key = "'" + name if name.lstrip().startswith(("=", "+", "-", "@")) else name
            yield {
                "tick": f["tick"],
                "pose": f["poseTick"],
                "player": key,
                "part": ".".join(map(str, c["part"])) if c["part"] else None,
                **{
                    k: c[k]
                    for k in (
                        "legacy",
                        "center",
                        "aabb",
                        "instant",
                        "swept",
                        "entry",
                        "selected",
                        "issue",
                        "outcomeDiff",
                        "serverCenter",
                        "custom",
                    )
                },
                "damageCue": f["damageCue"],
                "observed": " | ".join(h["result"] for h in c["hits"]),
                "damage": " | ".join(str(h["damage"]) if h["damage"] is not None else "?" for h in c["hits"]),
                "pathDelta": (f["pathError"] or {}).get("distance"),
            }


def _render(data, r, folder):
    (folder / "results.json").write_bytes(encode(r))
    with (folder / "contacts.csv").open("w", newline="", encoding="utf-8-sig") as file:
        w = csv.DictWriter(file, fieldnames=list(next(_rows(r))))
        w.writeheader()
        w.writerows(_rows(r))

    def template(name):
        return Path(__file__).with_name(name).read_text("utf8")

    model = []
    for b in data["bones"]:
        parts = []
        for box in b["boxes"]:
            material = data.get("palette", {}).get(box.get("material"), {})
            parts.append([box["center"], box["size"], material.get("color", "#61717a")])
        model.append([b["name"], b["parent"], parts])
    payload = encode({**r, "model": model}).decode().replace("<", r"\u003c")
    page = template("combat_trace.html").replace("/*SCRIPT*/", template("combat_trace.js"))
    (folder / "index.html").write_bytes(page.replace("/*DATA*/null", payload).encode("utf8"))


def export(data, r, out=None):
    require(r["revision"] == revision(data), "Report belongs to a different source")
    dest = Path(out or home() / "out" / ("trace-" + uuid.uuid4().hex[:10])).resolve()
    require(not dest.exists(), "Choose a new output folder")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent, prefix=".trace-") as tmp:
        folder = Path(tmp) / "report"
        folder.mkdir()
        _render(data, r, folder)
        publish_atomic(folder, dest, replace=False)
    return dest
