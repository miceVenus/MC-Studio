"""Agent surface for rig design, offline review and a deliberately local asset inbox."""

from __future__ import annotations

import base64
from uuid import uuid4

TEXT = {"type": "string"}
NUM = {"type": "number"}
INT = {"type": "integer"}
FLAG = {"type": "boolean"}
OBJ = {"type": "object"}
XYZ = {"type": "array", "items": NUM, "minItems": 3, "maxItems": 3}
TICKS = {"type": "array", "items": NUM}
STRINGS = {"type": "array", "items": TEXT}
ID = {"id": TEXT}
EDIT = {**ID, "expect": TEXT}
ANIM = {**ID, "clip": TEXT, "stage": {"type": "integer", "enum": [1, 2]}}
POSE = {**ANIM, "origin": XYZ, "yaw": NUM, "aim": XYZ, "socket": TEXT}
VIEW = {
    **ANIM,
    "bone": TEXT,
    "socket": TEXT,
    "volume": TEXT,
    "size": TEXT,
    "layers": STRINGS,
    "zoom": NUM,
}
FRAME = {**VIEW, "tick": NUM, "view": TEXT}


def tools(tool):
    return [
        tool(
            "entity_edit",
            "Apply clip, key, socket, volume, combat, cue or uncue operations together.",
            {**EDIT, "steps": {"type": "array", "items": OBJ}},
            "id expect steps",
            True,
        ),
        tool(
            "entity_bones",
            "Query a subtree including paths, box indices, animations and sockets.",
            {**ID, "bone": TEXT},
            "id",
        ),
        tool(
            "entity_timeline",
            "Read authored combat and presentation cues. Stage 2 uses the boss clock.",
            ANIM,
            "id clip",
        ),
        tool(
            "entity_sample",
            "Sample posed sockets, directions, velocities, volumes and optional point containment.",
            {**POSE, "tick": NUM, "point": XYZ},
            "id clip tick",
        ),
        tool(
            "entity_trail",
            "Sample a socket trajectory in world blocks.",
            {**POSE, "start": NUM, "end": NUM, "step": NUM},
            "id clip socket start end",
        ),
        tool(
            "entity_verify",
            "Compare the rig with a live, frozen actor. No simulation ticks are advanced.",
            {**ANIM, "actor": TEXT, "ticks": TICKS},
            "id clip actor",
        ),
        tool(
            "entity_verify_all",
            "Probe every authored and retimed pose on one frozen live actor. Include the runtime digests.",
            {**ID, "actor": TEXT},
            "id actor",
        ),
        tool(
            "entity_render",
            "Render a specific tick. Optional layers include circle, regions, anchors, trail, bounds, rig, player and dark.",
            FRAME,
            "id clip tick",
            True,
        ),
        tool(
            "entity_sheet",
            "Create a multi-angle or multi-tick sheet with pixel lookup. Defaults to important cues.",
            {**VIEW, "ticks": TICKS, "views": STRINGS, "cols": INT, "all_keys": FLAG},
            "id clip",
            True,
        ),
        tool(
            "entity_compare",
            "Compare before and after at a shared camera. Supply before as a revision or entity ID.",
            {**FRAME, "before": TEXT, "before_clip": TEXT, "before_tick": NUM},
            "id clip tick",
            True,
        ),
        tool(
            "entity_pick",
            "Look up a top-left pixel in a saved review PNG. Pass its artifact filename.",
            {**ID, "artifact": TEXT, "x": INT, "y": INT},
            "id artifact x y",
        ),
        tool(
            "entity_loop",
            "Create a silent MP4 or animated GIF in the review folder.",
            {**VIEW, "view": TEXT, "fps": INT, "repeats": INT, "gif": FLAG},
            "id clip",
            True,
        ),
        tool(
            "entity_handoff_check",
            "Inspect the last exported interface.zip against this source revision and report missing poses and dependencies.",
            {**ID, "require_baked": FLAG},
            "id",
        ),
        tool(
            "entity_handoff",
            "Export event definitions, anchors, pose frames and documentation for other developers.",
            {**ID, "bake": FLAG},
            "id",
            True,
        ),
        tool(
            "entity_scan",
            "Scan a local resource folder or archive inside EntityStudio/inbox.",
            {"input": TEXT},
            "input",
        ),
        tool(
            "entity_import",
            "Add an authorized local model from EntityStudio/inbox. Does not execute mod code.",
            {
                **ID,
                "input": TEXT,
                "model": TEXT,
                "texture": TEXT,
                "animation": TEXT,
                "glow": TEXT,
                "geometry": TEXT,
                "method": TEXT,
                "strict": FLAG,
                "dry_run": FLAG,
            },
            "id input",
            True,
        ),
        tool(
            "entity_extract",
            "Extract and save a reusable subtree or cube selection.",
            {
                **ID,
                "bone": TEXT,
                "single": FLAG,
                "boxes": {"type": "array", "items": INT},
            },
            "id bone",
            True,
        ),
        tool(
            "entity_attach",
            "Copy a subtree from another source into a checked destination. Reports the renamed components.",
            {
                **EDIT,
                "source": TEXT,
                "bone": TEXT,
                "parent": TEXT,
                "prefix": TEXT,
                "pivot": XYZ,
                "clip_map": OBJ,
                "new_clips": FLAG,
                "signals": FLAG,
                "single": FLAG,
                "boxes": {"type": "array", "items": INT},
            },
            "id expect source bone",
            True,
        ),
        tool(
            "entity_add_clip",
            "Add a named animation, preserving all other clips and the original model.",
            {
                **EDIT,
                "label": TEXT,
                "clip": OBJ,
                "events": {"type": "array", "items": OBJ},
            },
            "id expect label clip",
            True,
        ),
        tool(
            "entity_export_gecko",
            "Bundle unchanged GeckoLib geometry and PNGs with additional animations.",
            {**ID, "clips": OBJ},
            "id clips",
            True,
        ),
    ]


def invoke(name, args, client):
    from entitystudio.compiler import home
    from entitystudio.schema import require

    from entitystudio import (
        assets,
        feedback,
        geometry,
        handoff,
        imports,
        parts,
        timeline,
    )
    from entitystudio import workspace as ws

    a = dict(args)
    if name in ("entity_scan", "entity_import"):
        inbox = (home() / "inbox").resolve()
        filename = a.pop("input")
        require(
            assets.safe(filename) and inbox.is_relative_to(home()), "Invalid inbox path"
        )
        path = (inbox / filename).resolve(strict=True)
        require(path.is_relative_to(inbox), "Input must be inside EntityStudio/inbox")
        if name == "entity_scan":
            return assets.scan(path)
        return imports.create(path, a.pop("id"), **a)
    key = a.pop("id")
    if name == "entity_edit":
        from entitystudio import edits

        return edits.apply(key, a["expect"], a["steps"])
    data = ws.source(key)
    if name == "entity_bones":
        return ws.skeleton(data, **a)
    if name == "entity_timeline":
        return timeline.schedule(data, **a)
    if name == "entity_sample":
        point = a.pop("point", None)
        socket = a.pop("socket", None)
        result = geometry.sample(data, **a)
        if point is not None:
            result["contains"] = {
                k: geometry.contains(s, point) for k, s in result["volumes"].items()
            }
        if socket:
            result["sockets"] = {socket: result["sockets"][socket]}
        return result
    if name == "entity_trail":
        return {"samples": geometry.trail(data, name=a.pop("socket"), **a)}
    if name == "entity_verify":
        from entitystudio.verify import verify

        return verify(data, client(), **a)
    if name == "entity_verify_all":
        from entitystudio.verify import verify_all

        return verify_all(data, client(), **a)
    if name == "entity_handoff_check":
        from entitystudio.exchange import inspect_package
        from entitystudio.schema import revision

        path = (home() / "out" / key / "handoff" / "interface.zip").resolve(strict=True)
        require(path.is_relative_to(home() / "out"), "Non-local handoff export")
        return inspect_package(path, entity=data["id"], expected=revision(data), **a)
    if name == "entity_handoff":
        return handoff.export(data, **a)
    if name == "entity_extract":
        return parts.export(data, **a)
    if name == "entity_attach":
        part = parts.extract(
            ws.source(a.pop("source")),
            a.pop("bone"),
            single=a.pop("single", False),
            boxes=a.pop("boxes", None),
        )
        return parts.insert(key, a.pop("expect"), part, a.pop("parent", None), **a)
    if name == "entity_add_clip":
        return imports.append_clip(key, a.pop("expect"), **a)
    if name == "entity_export_gecko":
        return imports.export_gecko(data, **a)
    review = feedback.folder(data).resolve()
    require(review.is_relative_to(home() / "out"), "Invalid artifact location")
    if name == "entity_pick":
        artifact = a.pop("artifact")
        require(
            assets.safe(artifact) and "/" not in artifact and artifact.endswith(".png"),
            "Use an artifact filename",
        )
        image = review / artifact
        for path in (
            image,
            image.with_suffix(".frame.json"),
            image.with_suffix(".ids.png"),
        ):
            require(
                path.is_file() and path.resolve().parent == review,
                "Not a saved local review frame",
            )
        return feedback.pick(image, **a)
    stem = name.removeprefix("entity_") + "-" + uuid4().hex[:16]
    if name == "entity_loop":
        path = review / (stem + (".gif" if a.pop("gif", False) else ".mp4"))
        return feedback.loop(data, out=path, **a)
    path = review / (stem + ".png")
    if name == "entity_render":
        result = feedback.render(data, out=path, **a)
    elif name == "entity_sheet":
        result = feedback.contact(data, out=path, **a)
    elif name == "entity_compare":
        require(
            any(k in a for k in ("before", "before_clip", "before_tick")),
            "Choose a comparison source or pose",
        )
        old = feedback.previous(data, a.pop("before")) if "before" in a else data
        result = feedback.contact(
            data,
            out=path,
            before=old,
            ticks=[a.pop("tick")],
            views=[a.pop("view", "angle")],
            **a,
        )
    else:
        raise ValueError("Unknown review operation")
    result["artifact"] = path.name
    return result, base64.b64encode(path.read_bytes()).decode("ascii")
