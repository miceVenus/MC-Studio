"""Shared argument types for JSON requests and the MCP tools/list discovery response."""

from __future__ import annotations

import math

from .project import StudioError

STR = {"type": "string"}
BOOL = {"type": "boolean"}
INT = {"type": "integer"}
NUM = {"type": "number"}
OBJ = {"type": "object"}
SEED = {**STR, "description": "Signed 64-bit decimal string. Keep exact digits, even above 2^53."}
POSE = {**OBJ, "description": "Anchor id to [x,y,z] or {position:[x,y,z],basis:[right,up,forward]}."}
CAMERA = {**OBJ, "description": "target [x,y,z], yaw and pitch in degrees, distance, fov."}


def number(lo, hi, typ=INT):
    return {**typ, "minimum": lo, "maximum": hi}


def items(spec, lo, hi):
    return {"type": "array", "items": spec, "minItems": lo, "maxItems": hi}


def enum(*values):
    return {**STR, "enum": list(values)}


def object_schema(properties, required=()):
    return {
        "type": "object",
        "properties": properties,
        "required": list(required),
        "additionalProperties": False,
    }


def options(studio, action):
    fx = studio == "vfx"
    args = {}
    required = []
    if action == "init":
        args.update(
            id=STR,
            seed=SEED,
            preset=enum(*(["garden", "portal", "sword"] if fx else ["ridge", "sky", "caves", "arches"])),
        )
    if action in ("render", "compare", "storyboard", "looks"):
        args.update(
            width=number(128, 4096),
            height=number(96, 4096),
            camera=CAMERA,
            caption=BOOL,
            columns=number(1, 12),
        )
        if fx:
            args.update(stage=enum("altar", "grid", "empty"), bloom=number(0, 3, NUM))
        else:
            args.update(
                mode=enum("terrain", "map", "slice", "noise"),
                raw=BOOL,
                time=NUM,
                view={
                    **OBJ,
                    "description": "primary, overlay, amount, cut, cap, vertical, axis, slice, pins, structures, reach, shade, contours, trees, zoom, pan.",
                },
            )
    if fx:
        if action in ("beam", "beam_preview"):
            args.update(ticks=items(number(0, 20000, NUM), 1, 128))
        if action == "beam":
            args.update(describe=BOOL, detail=BOOL)
        if action == "beam_preview":
            args.update(verify=BOOL)
        if action == "player":
            args.update(
                package=STR,
                sync_track=STR,
                event_ticks=number(1, 72000),
                entitystudio=BOOL,
                substeps=number(1, 8),
            )
        if action in ("photon_create", "photon_build"):
            args["id"] = {**STR, "description": "Minecraft resource id, e.g. web:reef/impact"}
        if action == "photon_create":
            args["emitters"] = items(
                {
                    **OBJ,
                    "description": "Named layer. shape (circle/sphere/hemisphere/cone/point), count or rate per tick, lifetime, delay, duration, speed in blocks/s, size, color #RRGGBBAA, gradient [[time,color]], velocity, orbit in rad/s, gravity, texture, render, instancing.",
                },
                1,
                128,
            )
        if action == "photon_inspect":
            args["path"] = STR
        if action == "photon_patch":
            args.update(expect=STR, changes=OBJ, dry_run=BOOL)
            required.append("changes")
        if action in ("render", "compare", "inspect", "frame", "link"):
            args["tick"] = number(0, 72000, NUM)
        if action in ("inspect", "frame", "analyze", "render", "compare", "storyboard"):
            args.update(solo=STR, mute=items(STR, 0, 256))
        if action in ("inspect", "frame"):
            args.update(anchors=POSE)
        if action == "inspect":
            args.update(count=number(0, 128))
        if action == "analyze":
            args.update(stride=number(1, 72000))
        if action in ("bake", "pack"):
            args.update(substeps=number(1, 8))
        if action == "markers":
            args.update(after=NUM, through=NUM)
        if action == "storyboard":
            args.update(ticks=items(NUM, 1, 48), frames=number(2, 48))
        if action == "link":
            args.update(
                entity=STR,
                revision=STR,
                clip=STR,
                stage=number(1, 255),
                feet=items(NUM, 3, 3),
                aim=items(NUM, 3, 3),
                yaw=NUM,
            )
    else:
        if action == "inspect":
            args.update(pos=items(INT, 2, 2), y=INT)
        if action == "arena":
            args.update(
                case={**STR, "description": "flat (default), a terrain variant or wall, slit, dynamic with cover"},
                layout={**BOOL, "description": "Export an offline BlockStudio layout. Never writes to a game."},
            )
        if action == "window":
            args["bounds"] = items(INT, 4, 4)
            args["y_range"] = items(INT, 2, 2)
            required.append("bounds")
        if action == "voxel":
            args.update(at=items(INT, 3, 3), sight=STR)
        if action == "export_atlas":
            args.update(kind=enum("nfm", "raw"))
        if action == "edit":
            args.update(
                expect=STR, layout=BOOL, trace=BOOL,
                patch={**OBJ, "description": "Inline world-edit/1 with set, fill or move ops in world XYZ."},
            )
        if action == "survey":
            args.update(seeds=items(SEED, 1, 500), count=number(1, 500))
        if action == "looks":
            args.update(environments=items(OBJ, 1, 48), names=items(STR, 1, 48))
            required.append("environments")
        if action == "source":
            args.update(dimension=STR, seed=SEED)
        if action == "site":
            args.update(instance=STR, uid=STR, limit=number(0, 500))
    return object_schema(args, required)


def validate(value, spec, key="arguments"):
    kind = spec["type"]
    correct = {
        "string": type(value) is str,
        "array": isinstance(value, list),
        "object": isinstance(value, dict),
        "integer": type(value) is int,
        "number": type(value) in (int, float),
        "boolean": type(value) is bool,
    }
    if not correct[kind]:
        raise StudioError(f"{key} expects {kind}", key)
    if "enum" in spec and value not in spec["enum"]:
        raise StudioError(f"{key} expects one of {spec['enum']}", key)
    if kind == "object" and "properties" in spec:
        fields = spec["properties"]
        missing = set(spec["required"]) - value.keys()
        unknown = value.keys() - fields.keys()
        if missing or unknown:
            raise StudioError(f"{key} missing {sorted(missing)}, unknown {sorted(unknown)}", key)
        for name, v in value.items():
            validate(v, fields[name], key + "." + name)
    elif kind == "array":
        if not spec["minItems"] <= len(value) <= spec["maxItems"]:
            raise StudioError(f"{key} expects {spec['minItems']}–{spec['maxItems']} values", key)
        for i, v in enumerate(value):
            validate(v, spec["items"], f"{key}[{i}]")
    elif kind in ("integer", "number"):
        if not math.isfinite(value) or not spec.get("minimum", -math.inf) <= value <= spec.get(
            "maximum", math.inf
        ):
            raise StudioError(f"{key} outside the permitted range", key)


def check_options(studio, action, opts):
    validate(opts, options(studio, action), "options")
