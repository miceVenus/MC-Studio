"""Review pages and visibility deltas for images from a fixed camera."""

from __future__ import annotations

import base64
import html
import math
import re
from collections import Counter
from pathlib import Path

from .common import dumps, integer, require, save
from .picking import RUN, PickMap
from .preview import VIEW

NAMES = {
    "hero": "主视图",
    "top": "正交俯视",
    "front": "南立面",
    "right": "东立面",
    "back": "北立面",
    "left": "西立面",
    "iso": "等距视图",
    "night": "夜间",
    "clay": "灰模",
    "cut": "水平剖面",
    "walk": "第一人称",
    "portrait": "全景",
    "approach": "入口",
    "bud": "花苞",
    "balcony": "露台",
    "pool": "水池",
    "oculus": "天窗",
    "hall": "大厅",
    "north": "北侧",
}


def _page(name, **values):
    template = (VIEW / name).read_text(encoding="utf8")
    return re.sub(r"@@([A-Z]+)@@", lambda m: values[m[1]], template)


def gallery(scene, shots, preview=True):
    entries = [
        {
            "key": key,
            "label": NAMES.get(key, key),
            "image": Path(path).name,
            "command_path": Path(path).as_posix(),
        }
        for key, path in shots.items()
    ]
    doc = dumps(entries).replace("<", r"\u003c").replace(">", r"\u003e")
    return _page(
        "review.html",
        TITLE=html.escape(scene.title),
        COUNT=str(len(shots)),
        LINK='<a href="../preview.html">三维预览 ↗</a>' if preview else "",
        ID=html.escape(scene.id),
        SIZE=" × ".join(map(str, scene.size)),
        REV=scene.project_revision[:12],
        DATA=doc,
    )


def _same(a, b):
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return math.isclose(a, b, abs_tol=1e-8, rel_tol=1e-12)
    if isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        return all(_same(x, y) for x, y in zip(a, b))
    return a == b


def _segments(index, y):
    x = 0
    for k in range(index.rows[y], index.rows[y + 1], RUN.size):
        n, c, norm = RUN.unpack_from(index.pixels, k)
        x += n
        yield x, c, norm


def _visible(a, b, limit, output):
    w, h = a.width, a.height
    require(
        a.size == b.size and a.origin == b.origin,
        "Compare views using the same size and origin",
        "camera_mismatch",
    )
    previous, current = a.frame["camera"], b.frame["camera"]
    changed = sorted(
        k for k in previous.keys() | current.keys() if not _same(previous.get(k), current.get(k))
    )
    require(
        not changed,
        "Replay the original .camera.json before comparing views",
        "camera_mismatch",
        fields=changed,
    )
    palette = {
        "appeared": "#45d6a5",
        "disappeared": "#f06781",
        "surface": "#8dabff",
        "material": "#ffd366",
        "source": "#b498df",
    }
    colors = {k: bytes.fromhex(v[1:]) for k, v in palette.items()}
    counts = Counter()
    components = Counter()
    samples = {}
    bounds = [w, h, -1, -1]
    bitmap = []
    observed = {}

    def classify(ci, ni, cj, nj):
        if ci == 0:
            return "appeared"
        if cj == 0:
            return "disappeared"
        if ci != cj or ni != nj:
            return "surface"
        if ci not in observed:
            p = a._point(ci)
            before, after = a._block(p), b._block(p)
            observed[ci] = (
                "material"
                if before["state"] != after["state"]
                else "source"
                if (
                    before["component"]["uid"] != after["component"]["uid"]
                    or (before["node"] or {}).get("uid") != (after["node"] or {}).get("uid")
                )
                else None
            )
        return observed[ci]

    for y in range(h):
        left, right = iter(_segments(a, y)), iter(_segments(b, y))
        x = e1 = e2 = 0
        row = bytearray()
        while x < w:
            if x == e1:
                e1, ci, ni = next(left)
            if x == e2:
                e2, cj, nj = next(right)
            end = min(e1, e2)
            kind = classify(ci, ni, cj, nj) if ci or cj else None
            if kind:
                counts[kind] += end - x
                pair = tuple(
                    index._block(index._point(c), False)["group"] if c else None
                    for index, c in ((a, ci), (b, cj))
                )
                components[pair] += end - x
                if pair not in samples or samples[pair][0] < end - x:
                    samples[pair] = end - x, [(x + end - 1) // 2, y]
                bounds = [min(bounds[0], x), min(bounds[1], y), max(bounds[2], end - 1), y]
            if output:
                row.extend(colors.get(kind, b"\x15\x1d\x26" if ci else b"\x0f\x15\x1e") * (end - x))
            x = end
        if output:
            bitmap.append(row)
    summary = {
        "width": w,
        "height": h,
        "visible_changes": sum(counts.values()),
        "categories": dict(counts),
        "legend": palette,
        "bbox": bounds if counts else None,
        "same_png": a.frame["sha256"] == b.frame["sha256"],
        "before": a._summary(),
        "after": b._summary(),
        "regions": [
            {"before": left, "after": right, "pixels": n, "pixel": samples[left, right][1]}
            for (left, right), n in components.most_common(limit)
        ],
    }
    if output:
        from .analysis import _png

        root = Path(output)
        mask = _png(w, h, bitmap)

        def img(blob):
            return "data:image/png;base64," + base64.b64encode(blob).decode("ascii")

        page = _page(
            "compare.html",
            TITLE=html.escape(a.doc["scene"]),
            WIDTH=str(w),
            HEIGHT=str(h),
            N=f"{summary['visible_changes']:,}",
            # Open over the changed region, including when all edits are on one side.
            SPLIT=str(max(40, min(960, round(500 * (bounds[0] + bounds[2] + 1) / w)))) if counts else "500",
            BEFORE=img(a.image.read_bytes()),
            AFTER=img(b.image.read_bytes()),
            MASK=img(mask),
            REVONE=summary["before"]["project_revision"][:10],
            REVTWO=summary["after"]["project_revision"][:10],
        )
        save(root / "changes.png", mask)
        save(root / "compare.html", page)
        summary["output"] = str(root / "compare.html")
        save(root / "comparison.json", summary)
    return summary


def compare_views(before, after, output=None, *, limit=16):
    """Compare nearest visible surfaces. Lighting-only changes do not count as edits."""
    with PickMap(before) as a, PickMap(after) as b:
        return _visible(a, b, integer(limit, 1, 256), output)
