"""Compact, standalone height map. Uses saved tile summaries only."""

from pathlib import Path

from studio_common.notice import licensed_html
from studio_common.project import encode, fresh


def overview(folder, meta, name, changed=(), dirty=(), cases=None, delta=()):
    data = {k: meta[k] for k in ("origin", "size", "id", "palette", "revision", "stride")}
    data.update(
        name=name,
        changed=changed,
        dirty=dirty,
        cases=meta["checks"] if cases is None else cases,
        chunks=[[r["cx"], r["cz"], r["surface"], r["missing"]] for r in meta["tiles"]],
    )
    data["columns"] = sorted({(d["at"][0], d["at"][2]) for d in delta})
    html = Path(__file__).with_name("atlas.html").read_text(encoding="utf8")
    fresh(
        folder / "overview.html",
        licensed_html(html.replace("/*ATLAS*/{}", encode(data).replace("<", r"\u003c"))).encode("utf8"),
    )
