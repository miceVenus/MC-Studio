"""Build single-file, offline WebGL reviews from a compiled scene."""

from __future__ import annotations

import html as markup
import re
import zlib
from pathlib import Path
from zipfile import BadZipFile

from .assets import CUBE, Assets, faces
from .common import dumps
from .preview_sources import TextureBake

VIEW = Path(__file__).with_name("view")
COLORS = {
    "dark_prismarine": "#246564",
    "oxidized": "#4fafa1",
    "prismarine": "#569d99",
    "copper": "#ca713d",
    "gold_block": "#f3bb3d",
    "lightning_rod": "#d59453",
    "lantern": "#ffbe54",
    "sea_lantern": "#b2fdee",
    "froglight": "#ffdf92",
    "water": "#388c9b",
    "cherry_leaves": "#ffa4b7",
    "spruce_leaves": "#427259",
    "leaves": "#629655",
    "lily_pad": "#579c53",
    "grass_block": "#7fa853",
    "moss": "#71994f",
    "mangrove": "#a62f22",
    "red_nether": "#841f22",
    "cherry_log": "#582f39",
    "dark_oak": "#583627",
    "spruce": "#88543a",
    "acacia": "#bd6445",
    "oak": "#a97e50",
    "bamboo": "#c9a354",
    "birch": "#d6bf8e",
    "mossy": "#7d8671",
    "deepslate": "#42424b",
    "blackstone": "#393343",
    "quartz": "#f4ecda",
    "sandstone": "#ecdcb4",
    "sand": "#e1c894",
    "andesite": "#999a95",
    "granite": "#ad7766",
    "diorite": "#cccac7",
    "stone": "#97999c",
    "iron": "#bcc0bd",
    "tuff": "#696c63",
    "glass": "#a4dfee",
    "chain": "#424452",
    "chest": "#ae692b",
    "dirt": "#83583d",
    "mud": "#613d30",
    "amethyst": "#af86df",
    "calcite": "#dedde1",
    "azalea": "#71a546",
    "snow": "#effaff",
    "glowstone": "#ffd179",
    "clay": "#adb4c4",
    "end_stone": "#dddea6",
    "obsidian": "#261f35",
}
DYES = {
    "white": "#eeeae2",
    "light_gray": "#b6b6af",
    "gray": "#50565a",
    "black": "#282632",
    "brown": "#714433",
    "red": "#ba382d",
    "orange": "#ec8530",
    "yellow": "#f7c334",
    "lime": "#82bd37",
    "green": "#617a32",
    "cyan": "#208685",
    "light_blue": "#57b8ee",
    "blue": "#3d51ad",
    "purple": "#873dc0",
    "magenta": "#cc54c5",
    "pink": "#f798b3",
}


def shade(key, info):
    path = key.split(":")[1]
    for tag, color in DYES.items():
        if path.startswith(tag + "_"):
            return color
    for tag, color in COLORS.items():
        if tag in path:
            return color
    return info.get("color", "#%06x" % ((zlib.crc32(key.encode()) & 0x7F7F7F) | 0x505050))


def shape(key):
    if key.endswith(("_slab", "_stairs", "_pane", "_fence", "_sign", "_chain")):
        return key.rsplit("_", 1)[-1]
    if key.endswith((":water", ":bubble_column")):
        return "water"
    if key.endswith(("_leaves",)):
        return "leaf"
    if key.endswith((":lantern", ":soul_lantern")):
        return "lantern"
    if key.endswith((":chain", ":lightning_rod")):
        return "chain"
    if key.endswith(("_sapling", "_tulip", ":short_grass", ":fern", ":dandelion", ":poppy", "flower")):
        return "plant"
    return "block"


def _boxes(look, form, props, info, key):
    if look.get("boxes"):
        return look["boxes"]
    if form == "water":
        return [[0, 0, 0, 16, 14.4, 16]]
    if form == "slab":
        side = props.get("type", "bottom")
        return [[0, 8 if side == "top" else 0, 0, 16, 8 if side == "bottom" else 16, 16]]
    if form == "stairs":
        upper = props.get("half") == "top"
        low, high = (8, 16) if upper else (0, 8)
        x, z, X, Z = {
            "north": (0, 0, 16, 8),
            "south": (0, 8, 16, 16),
            "west": (0, 0, 8, 16),
            "east": (8, 0, 16, 16),
        }.get(props.get("facing"), (0, 0, 16, 8))
        return [[0, low, 0, 16, high, 16], [x, 8 - low, z, X, 24 - high, Z]]
    if form in ("pane", "fence"):
        t = 1 if form == "pane" else 2
        parts = [[8 - t, 0, 8 - t, 8 + t, 16, 8 + t]]
        for side, rect in zip(
            ("west", "east", "north", "south"),
            ((0, 8 - t, 8, 8 + t), (8, 8 - t, 16, 8 + t), (8 - t, 0, 8 + t, 8), (8 - t, 8, 8 + t, 16)),
        ):
            if props.get(side) == "true":
                x, z, X, Z = rect
                parts.extend([[x, y, z, X, Y, Z] for y, Y in ([(0, 16)] if t == 1 else [(6, 9), (12, 15)])])
        return parts
    if form == "lantern":
        offset = 1 if props.get("hanging") == "true" else 0
        return [[4, offset, 4, 12, 10 + offset, 12], [6, 10 + offset, 6, 10, 14 + offset, 10]]
    if form == "lamp":
        return [[2, 1, 2, 14, 15, 14], [4, 0, 4, 12, 16, 12]]
    if form == "postbox":
        return [[2, 1, 2, 14, 13, 14], [1, 13, 1, 15, 16, 15]]
    if form in ("pillar", "chain"):
        t = 1 if form == "chain" else 5
        return [[8 - t, 0, 8 - t, 8 + t, 16, 8 + t]]
    if form in ("plant", "cross"):
        return [[7, 0, 1, 9, 14, 15], [1, 0, 7, 15, 14, 9]]
    if form == "sign":
        return [[7, 0, 7, 9, 10, 9], [0, 8, 7, 16, 16, 9]]
    if key.endswith(":lily_pad"):
        return [[1, 0, 1, 15, 0.5, 15]]
    if key.endswith(":chest"):
        return [[1, 0, 1, 15, 10, 15], [1, 10, 1, 15, 14, 15]]
    if key.endswith(("_carpet", "_pressure_plate")):
        return [[0, 0, 0, 16, 1, 16]]
    return info.get("boxes") or [CUBE]


def appearance(scene, state, assets, report, defaults=None):
    key = state.id
    catalog = defaults if defaults is not None and key not in scene.catalog.blocks else scene.catalog
    info = catalog.physical(state)
    props = {**info.get("default", {}), **dict(state.properties)}
    look = scene.source.get("appearance", {}).get(key, {})
    form = look.get("shape", shape(key))
    color = look.get("color", "#448fe7" if form == "water" else shade(key, info))
    opacity = look.get("opacity", 82 if form == "water" else 54 if "glass" in key else 100)
    emission = 14 if ("lantern" in key or "froglight" in key or "glowstone" in key) else 0
    glow = look.get("glow", info.get("light", emission))
    if props.get("lit") == "false":
        glow = 0
    boxes = _boxes(look, form, props, info, key)
    geo = None
    if assets.layers:
        try:
            if "texture" in look or "textures" in look:
                from .assets import DIRS

                mapping = look.get("textures", {})
                geo = []
                for box in boxes:
                    for i, face in enumerate(faces(box)):
                        rid = mapping.get(DIRS[i], mapping.get("side", look.get("texture")))
                        face[2] = assets.image(rid)
                        geo.append(face)
                report.setdefault("manual_states", []).append(str(state))
            else:
                geo = assets.resolve(key, props)
            if key in assets.translucent and opacity == 100 and "opacity" not in look:
                opacity = 99.9
            if key in assets.fluids and key != "minecraft:lava":
                form = "water"
                if key in assets.translucent:
                    opacity = look.get("opacity", 82)
            report["model_states"] += 1
            if key in assets.special:
                report.setdefault("static_adapters", []).append(str(state))
        except (
            KeyError,
            IndexError,
            AttributeError,
            TypeError,
            ValueError,
            OverflowError,
            OSError,
            BadZipFile,
        ) as exc:
            geo = None
            reason = "Unreadable resource" if isinstance(exc, OSError) else str(exc)[:160]
            report["fallback"][str(state)] = reason
    if geo is None:
        geo = []
        for n, box in enumerate(boxes):
            pigment = None
            if n and form in ("lamp", "lantern", "postbox"):
                pigment = "#624438"
            if key == "minecraft:chest" and n == 1:
                pigment = "#8d4f26"
            geo.extend(faces(box, pigment=pigment))
    # The fallback box of an unknown block is a cube even when its JAR model
    # is a plant or a button. The mesh, AO and light field share this verdict.
    full = (
        boxes == [CUBE]
        and opacity == 100
        and form not in ("leaf", "plant", "cross")
        and info.get("solid", True)
        and key not in assets.fluids
        and assets.covers_cube(geo)
    )
    merge = (opacity < 100 or form == "leaf") and assets.covers_cube(geo, opaque=False)
    return {
        "id": str(state),
        "color": color,
        "opacity": opacity / 100,
        "light": glow,
        "full": full,
        "merge": merge,
        "water": form == "water",
        "leaves": form == "leaf",
        "faces": geo,
        "name": info.get("name", key),
        "wood": bool(re.search("planks|log|wood|timber", key)),
    }


def _texture_summary(report, states, available):
    total, matched = report["states"], report["model_states"]
    missing = total - matched
    report["approximate_states"] = missing
    if report["texture_mode"] == "shape":
        report["texture_hint"] = "色块预览，用于检查形状。确认造型后可导入贴图烘焙。"
        return
    hint = f"贴图烘焙覆盖 {matched}/{total} 种方块状态。"
    if missing:
        examples = list(report["fallback"])[:3] or [str(s) for s in states[:3]]
        report["fallback_examples"] = [s[:120] for s in examples]
        hint += f"{missing} 种使用色块。"
        if not available:
            hint += "未找到可用资源，可通过 BLOCKSTUDIO_PROFILE 指定本地配置。"
    if available and report.get("skipped_sources"):
        hint += "部分本地资源不可用，请检查预览配置。"
    report["texture_hint"] = hint


def payload(scene, sources=(), *, clip=None, group=None):
    def kept(p, c):
        if c.state.air or (group and not (c.group == group or c.group.startswith(group + "/"))):
            return False
        return not clip or all(clip[i] <= p[i] <= clip[i + 3] for i in range(3))

    visible = [(p, c) for p, c in scene.grid.items() if kept(p, c)]
    states = sorted({c.state for _, c in visible}, key=str)
    owners = ["", *scene.groups]
    groups = {g: i for i, g in enumerate(owners)}
    ids = {s: i for i, s in enumerate(states)}
    sx, _, sz = scene.size
    report = {"states": len(states), "model_states": 0, "textures": 0, "fallback": {}}
    report["texture_mode"] = "bake" if sources else "shape"
    defaults = None
    with Assets() as assets:
        if isinstance(sources, TextureBake):
            defaults, skipped = sources.load(assets)
            if skipped:
                report["skipped_sources"] = skipped
        else:
            for source in sources:
                assets.add(source)
        palette = [appearance(scene, state, assets, report, defaults) for state in states]
        textures = assets.images
        _texture_summary(report, states, bool(assets.layers))
    report["textures"] = len(textures)
    operations = list(scene.operations.values())
    nodes = {op["uid"]: i for i, op in enumerate(operations)}
    linear = sorted(
        ((y * sz + z) * sx + x, ids[c.state], groups[c.group], nodes.get(c.node, -1))
        for (x, y, z), c in visible
    )
    runs = []
    sources = []
    for i, state, group, node in linear:
        if sources and i == sources[-3] + sources[-2] and node == sources[-1]:
            sources[-2] += 1
        else:
            sources.extend((i, 1, node))
        if runs and i == runs[-4] + runs[-3] and state == runs[-2] and group == runs[-1]:
            runs[-3] += 1
        else:
            runs.extend((i, 1, state, group))
    camera = scene.source.get("cameras", {})
    data = {
        "id": scene.id,
        "title": scene.title,
        "size": scene.size,
        "count": len(linear),
        "origin": scene.origin,
        "operations": operations,
        "sources": sources,
        "owners": owners,
        "palette": palette,
        "textures": textures,
        "runs": runs,
        "markers": scene.markers,
        "cameras": camera,
        "models": report["model_states"],
        "texture_hint": report["texture_hint"],
        "warnings": len(scene.warnings),
    }
    return data, report


def html(scene, *, assets=(), report=None, clip=None, group=None, trace=None):
    data, stats = payload(scene, assets, clip=clip, group=group)
    if trace is not None:
        data["trace"] = trace
    if report is not None:
        report.update(stats)
    page = (VIEW / "index.html").read_text(encoding="utf8")
    js = "\n".join(
        (VIEW / name).read_text(encoding="utf8") for name in ("mesh.js", "renderer.js", "viewer.js")
    )
    css = (VIEW / "style.css").read_text(encoding="utf8")
    # Replace once to avoid interpreting placeholders provided by a scene author.
    parts = {
        "TITLE": markup.escape(scene.title),
        "STYLE": css,
        "JS": js,
        "DATA": dumps(data).replace("<", r"\u003c").replace(">", r"\u003e"),
    }
    return re.sub(r"@@(TITLE|STYLE|JS|DATA)@@", lambda m: parts[m[1]], page)
