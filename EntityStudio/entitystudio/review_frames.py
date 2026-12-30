"""One capture path for the distance matrix and shared event timeline."""

from __future__ import annotations

import io
import math
from hashlib import sha256
from pathlib import Path

from PIL import Image, ImageDraw

from . import feedback, surface
from .joint import project
from .performance import prepare
from .schema import encode, require


def rgb(blob):
    with Image.open(io.BytesIO(blob)) as im:
        return im.convert("RGB")


def _labels(draw, size, pose):
    w, h = size
    if w < 560 or h < 260:
        return
    font = feedback._font(13)
    draw.text(
        (16, 12),
        f"{pose['clip'].upper()}  /  T {pose['skillTick']:g}    POSE {pose['poseTick']:g}",
        font=font,
        fill="#bde3ee",
    )
    labels = []
    for name, p in pose["sockets"].items():
        if p["screen"]:
            labels.append((*p["screen"], name, "#7af4d6"))
    if pose["ray"]:
        point = project(pose["view"], pose["ray"]["origin"])
        if point:
            labels.append((*point, "PLANNED ORIGIN", "#ffb966"))
    visible = sorted(row for row in labels if 0 <= row[0] < w and 0 <= row[1] < h)
    split = (len(visible) + 1) // 2
    for side, rows in enumerate((visible[:split], visible[split:])):
        rows = sorted(rows, key=lambda row: row[1])[: (h - 72) // 19]
        margin = w * 0.22
        mid = (w - margin) if side else margin
        for i, (x, y, name, color) in enumerate(rows):
            line_y = 48 + (h - 84) * (i + 0.5) / len(rows)
            draw.line([(x, y), (mid, line_y)], fill=color + "80")
            draw.text(
                (mid + 7 if side else mid - 7, line_y),
                name[: int(margin / 8) - 2],
                font=font,
                anchor="lm" if side else "rm",
                fill=color,
                stroke_width=2,
                stroke_fill="#0c1c28",
            )
            if name == "PLANNED ORIGIN":
                draw.ellipse((x - 5, y - 5, x + 5, y + 5), outline=color, width=2)


def overlay(image, pose, parents, *, labels=False):
    result = image.copy()
    draw = ImageDraw.Draw(result, "RGBA")
    for name, bone in pose["bones"].items():
        pos = bone["screen"]
        parent = pose["bones"].get(parents[name], {}).get("screen")
        if pos and parent:
            draw.line([tuple(pos), tuple(parent)], fill=(119, 198, 255, 145), width=1)
    if labels:
        _labels(draw, result.size, pose)
    for p in pose["sockets"].values():
        if p["screen"]:
            x, y = p["screen"]
            draw.ellipse((x - 3, y - 3, x + 3, y + 3), fill="#74f2ce", outline="#061828")
            draw.point((x, y), fill="#062532")
    return result


class Renderer:
    def __init__(self, page, directory, data, *, performance=None, recipes=None, lighting="day"):
        self.page = page
        self.dest = directory
        self.lighting = lighting
        self.id = data["id"]
        self.parents = {b["name"]: b["parent"] for b in data["bones"]}
        rig, self.pixels, glow, table = surface.catalog(data, recipes)
        self.faces = table["faces"]
        self.revision = table["revision"]
        self.tiers = None
        if performance is not None:
            self.tiers = prepare(rig, self.pixels, glow, performance)["tiers"]
        raw = encode(table)
        self.table_hash = sha256(raw).hexdigest()
        (self.dest / f"faces-{self.table_hash}.json").write_bytes(raw)

    def settings(self, pose):
        view = pose["view"]
        w, h = view["resolution"]
        opts = dict(
            width=w,
            height=h,
            clip=pose["clip"],
            tick=pose["poseTick"],
            camera=view["lens"],
            measureDraw=True,
            view="front",
            layers=["dark"] if self.lighting == "night" else [],
        )
        if self.tiers:
            i = max(i for i, t in enumerate(self.tiers) if t["distance"] <= view["distance"])
            opts["lod"] = i
            lod = {"level": i, "mode": "compiled", "clock": "exact", **self.tiers[i]}
        else:
            lod = {"level": 0, "mode": "full", "boxes": (len(self.faces) - 1) // 6, "clock": "exact"}
        return opts, lod

    def repeat(self, pose):
        opts, _ = self.settings(pose)
        return feedback._frame(self.page, opts, ids=False)[1]

    def capture(self, pose, name, version, *, labels=False):
        opts, lod = self.settings(pose)
        result = self.page.evaluate("o=>window.EntityStudio.render(o)", {**opts, "ids": True, "uv": True})
        raw, ids, uv = (feedback._decode(result[k]) for k in ("png", "ids", "uv"))
        sampled = result["pose"]
        submitted = sampled["submitted"]
        require(
            submitted["level"] == lod["level"]
            and submitted["boxes"] == lod["boxes"]
            and submitted["baseFaces"] == lod.get("baseFaces", lod["boxes"] * 6),
            "Submitted WebGL geometry disagrees with the compiled LOD at " + name,
        )
        lod["submitted"] = {"renderer": "WebGL2", **submitted}
        require(
            sampled["revision"] == self.revision and sampled["poseTick"] == pose["poseTick"],
            "Rendered pose mismatch",
        )
        for key, p in pose["sockets"].items():
            other = sampled["sockets"][key]
            require(
                math.dist(p["modelPx"], other["p"]) < 0.001
                and (not p["screen"] or math.dist(p["screen"], other["screen"]) < 0.05),
                "Pose or camera mismatch at socket " + key,
            )
        meta = {
            "format": "entitystudio.frame/1",
            "imageHash": sha256(raw).hexdigest(),
            "idHash": sha256(ids).hexdigest(),
            "uvHash": sha256(uv).hexdigest(),
            "faceTable": {"sha256": self.table_hash},
            "origin": "top-left",
            "frames": [
                {
                    "x": 0,
                    "y": 0,
                    "id": self.id,
                    "view": "world",
                    "version": version,
                    "projection": pose["view"],
                    "lod": lod,
                    "skillTick": pose["skillTick"],
                    **{
                        k: sampled[k]
                        for k in ("revision", "width", "height", "tick", "poseTick", "stage", "clip")
                    },
                }
            ],
        }
        names = {}
        for key, suffix, blob in (
            ("image", ".png", raw),
            ("ids", ".ids.png", ids),
            ("uv", ".uv.png", uv),
            ("metadata", ".frame.json", encode(meta)),
        ):
            names[key] = name + suffix
            (self.dest / names[key]).write_bytes(blob)
        image = rgb(raw)
        mask = rgb(ids)
        names["overlay"] = name + ".overlay.png"
        overlay(image, pose, self.parents, labels=labels).save(self.dest / names["overlay"])
        return (
            {**names, "hash": meta["imageHash"], "revision": self.revision, "lod": lod},
            image,
            mask,
            rgb(uv),
        )

    def overview(self, pose, name):
        opts, _ = self.settings(pose)
        opts.pop("camera")
        opts.pop("lod", None)
        opts.update(framing="entity", zoom=0.68, view="angle")
        _, raw, _, _ = feedback._frame(self.page, opts, ids=False)
        image = rgb(raw)
        draw = ImageDraw.Draw(image)
        draw.text((10, 8), "OVERVIEW / AUTO FIT", font=feedback._font(13), fill="#a6f7de")
        key = name + ".overview.png"
        image.save(self.dest / key)
        return key


def sheet(tiles, clip, tick, path):
    w, h = tiles[0][2].size
    tile_w = min(w, 540)
    tile_h = round(h * tile_w / w)
    gap = 8
    n = len(tiles) // 4
    stride = tile_h + 34
    out = Image.new("RGB", (4 * (gap + tile_w) + gap, 60 + n * stride), "#0b1621")
    draw = ImageDraw.Draw(out)
    font = feedback._font(14)
    draw.text((14, 12), f"{clip.upper()}    /    T + {tick:g}", font=feedback._font(20), fill="#eff9f9")
    draw.text((out.width - 14, 14), "FIXED FOV   /   BLOCKS", font=font, fill="#8fb4c3", anchor="rt")
    for i, (version, distance, img, is_crop) in enumerate(tiles):
        x = gap + (i % 4) * (gap + tile_w)
        y = 50 + (i // 4) * stride
        color = "#73e5c5" if distance in (15, 30) else "#aec5d7"
        draw.rectangle([x, y, x + tile_w - 1, y + 24], fill="#163341" if distance in (15, 30) else "#182738")
        draw.text((x + 8, y + 4), f"{version} / {distance}", font=font, fill=color)
        if is_crop:
            draw.text((x + tile_w - 6, y + 4), "CROP", font=font, fill="#ffab75", anchor="rt")
        out.paste(img.resize((tile_w, tile_h), Image.Resampling.LANCZOS), (x, y + 25))
    out.save(path)


def gallery(directory, report):
    """An offline file viewer; keep full rig and UV tables in their sidecars."""
    summary = report["summary"]
    payload = {
        "entity": report["entity"],
        "sources": report["sources"],
        "noise": summary["aaMaxChannel"],
        "size": report["frames"][0]["view"]["resolution"],
        "priority": summary["priority"],
        "worse": summary["B_higher"],
        "clips": {},
    }
    for row in report["frames"]:
        seq = payload["clips"].setdefault(row["clip"], [])
        if not seq or seq[-1]["tick"] != row["tick"]:
            seq.append({"tick": row["tick"], "sheet": row["sheet"], "views": []})
        item = {"distance": row["distance"], "diff": row.get("diff", {}).get("image")}
        for key, version in row["versions"].items():
            item[key] = {k: version.get(k) for k in ("image", "overlay", "overview", "metadata")}
            item[key].update(
                lod=version["lod"]["level"],
                pixels=version["coverage"]["pixelSize"],
                cropped=version["coverage"]["cropped"],
                mean=version["temporal"]["mean"],
            )
        seq[-1]["views"].append(item)
    template = Path(__file__).with_name("distance.html").read_bytes()
    (directory / "index.html").write_bytes(
        template.replace(b"/*DATA*/", encode(payload).replace(b"<", b"\\u003c"))
    )
