"""Export a self-contained local WebGL viewer. It uses the exact compiled geometry and atlases."""

from __future__ import annotations

import base64
import json
from pathlib import Path

from .compiler import compile_one, contract, home, save_atomic
from .pose import bounds
from .timeline import schedule


def export(data, out=None, *, motion=None, camera="entity", fixed=None, performance=None):
    from .motion import BLEND, bake
    from .schema import keys, number, require, vec

    require(camera in ("entity", "range", "fixed"), "Unknown camera")
    if fixed is not None:
        keys(fixed, "focus yaw pitch zoom dist", "camera")
        vec(fixed["focus"], "focus")
        for k in ("yaw", "pitch", "zoom", "dist"):
            number(fixed[k], -100 if k in ("yaw", "pitch") else 0.0000001, 1e7, k)
        camera = "fixed"
    info, rig, files = compile_one(data, performance=performance)
    key = info["texture"]
    folder = Path(out or home() / "out" / key).resolve()
    dims = []
    labels = None
    if motion is not None:
        blended, events, labels = bake(rig, motion)
        rig["clips"][BLEND] = blended
        rig["timelines"][BLEND] = events
    for clip, item in rig["clips"].items():
        steps = min(12, item["length"])
        times = {item["length"] * i / steps for i in range(steps + 1)}
        if clip == rig["attack"]["clip"]:
            times.add(rig["attack"]["hit"])
        for t in times:
            dims.extend(bounds(rig, clip, t).values())
    model = {
        **rig,
        "contract": contract(data),
        "motion": labels,
        "framing": camera,
        "locked": fixed,
        "extent": [(min if i < 3 else max)(x[i] for x in dims) for i in range(6)],
    }
    if data.get("boss"):
        model["stage2"] = schedule(data, data["attack"]["clip"], stage=2)
    for suffix, field in (("", "texture"), ("_glow", "emission")):
        name = key + suffix + ".png"
        pixels = files["assets/entitystudio/textures/entity/" + name]
        save_atomic(folder / name, pixels)
        model[field] = "data:image/png;base64," + base64.b64encode(pixels).decode()

    def template(name):
        return Path(__file__).with_name(name).read_text("utf8")

    js = template("webgl.js").replace("/*INTERACTION*/", template("molang.js")+"\n"+template("viewer.js"))
    doc = (
        template("preview.html")
        .replace("/*SCRIPT*/", js)
        .replace("/*STYLE*/", template("viewer.css"))
    )
    payload = json.dumps(model, ensure_ascii=False, separators=(",", ":")).replace(
        "<", r"\u003c"
    )
    target = folder / "index.html"
    save_atomic(target, doc.replace("/*RIG*/null", payload).encode("utf8"))
    return {**info, "preview": str(target)}
