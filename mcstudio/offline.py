"""Workspace-confined, offline bridges to the native parsers. No free-form CLI forwarding."""

import argparse
import re
from dataclasses import dataclass
from pathlib import Path

from studio_common.mcp import resolve


@dataclass(frozen=True)
class Operation:
    module: str
    command: str
    description: str
    required: str
    optional: str
    example: dict
    prerequisites: tuple = ()

    def tool(self, name):
        fields = (self.required + " " + self.optional).split()
        props = {k: OPTIONS.get(k, PATH) for k in fields}
        if self.module == "entity" and "variant" in props:
            props["variant"] = PATH
        return dict(
            name=name,
            description=self.description,
            annotations=dict(readOnlyHint="output" not in props, destructiveHint=False, openWorldHint=False),
            inputSchema=dict(
                type="object", properties=props, required=self.required.split(), additionalProperties=False
            ),
        )


PATH = dict(type="string", description="Workspace-relative path. Use a new destination for outputs.")
OPTIONS = {
    "action": dict(type="string", enum=["schema", "compile", "sample", "joint", "template"]),
    "case": dict(type="string"),
    "variant": dict(type="string"),
    "ticks": dict(
        type="array", items=dict(type="number", minimum=0, maximum=12000), minItems=1, maxItems=2048
    ),
    "fire": dict(type="integer", minimum=1, maximum=12000),
    "poses_only": dict(type="boolean"),
    "around": dict(type="boolean"),
    "images": dict(type="boolean"),
    "group": dict(type="string", enum=["all", "terrain", "cover"]),
}

CRAB = "EntityStudio/entities/crystal_crab.json"
BARRAGE = "BattleStudio/scenarios/refraction.json"
ARENA_CLOCK = "examples/combat/arena-crab.json"

OPERATIONS = {
    "battle_barrage": Operation(
        "battle",
        "barrage",
        "Compile or sample a cast offline. Use action=schema for limits.",
        "",
        "action suite case variant clock event_map fire ticks camera output",
        dict(action="sample", suite=BARRAGE, case="T4", ticks=[84, 85, 96, 109]),
    ),
    "entity_distance_review": Operation(
        "entity",
        "distance-review",
        "Render locked 5/15/30/60 block views in a new directory.",
        "source output",
        "plan variant baseline recipes",
        dict(source=CRAB, plan="examples/entity/crab-distance.json", output="out/distance"),
    ),
    "entity_joint_pose": Operation(
        "entity",
        "joint-pose",
        "Sample a clip sequence on a resolved event clock.",
        "source plan output",
        "ticks around capture images",
        dict(
            source=CRAB, plan="examples/entity/crab-joint.json", ticks=[23, 4, 16, 16.5], output="out/joint"
        ),
    ),
    "entity_material_audit": Operation(
        "entity",
        "material-audit",
        "Rank high-frequency texture regions and save an audit.",
        "source output",
        "settings",
        dict(source=CRAB, output="out/audit"),
    ),
    "entity_arena_handoff": Operation(
        "entity",
        "arena-handoff",
        "Bind a compiled schedule to a WorldStudio placement.",
        "source arena schedule plan output",
        "poses_only readback variant recipes",
        dict(
            source=CRAB,
            arena="range-flat",
            schedule="out/clock.json",
            plan="examples/entity/crab-arena.json",
            poses_only=True,
            output="out/poses",
        ),
        (
            dict(tool="world_arena"),
            dict(tool="combat_export", arguments=dict(source=ARENA_CLOCK, output="out/clock.json")),
        ),
    ),
    "lab_range_review": Operation(
        "bridge",
        "range-review",
        "Check a prepared range pack or verify an existing recording. Never starts a game.",
        "pack",
        "verify group",
        dict(pack="world-arena-05", verify="gamebridge-06-arena"),
        (
            "Supply a WorldStudio regression pack. The optional verify directory is an existing GameBridge recording.",
        ),
    ),
}


def inputs():
    """Examples that must be available after init. Outputs and recording packs are user data."""
    for op in OPERATIONS.values():
        for field in ("source", "plan", "suite"):
            if field in op.example:
                yield op.example[field]
    yield ARENA_CLOCK


def _words(root, op, args):
    words = [op.command]
    args = dict(args)
    if op.module == "battle":
        action = args.pop("action", "compile")
        words.append(action)
        if action == "schema":
            if args:
                raise ValueError("schema takes no other arguments")
            return words
        words.append(str(resolve(root, args.pop("suite", BARRAGE))))
        if action != "sample" and ("ticks" in args or "camera" in args):
            raise ValueError("ticks and camera require action=sample")
        if "clock" in args and "fire" in args:
            raise ValueError("Choose either clock or fire")
        if "event_map" in args and "clock" not in args:
            raise ValueError("event_map requires clock")
    for key, value in args.items():
        if value is False:
            continue
        flag = "out" if key == "output" and op.module == "entity" else key.replace("_", "-")
        words.append("--" + flag)
        if value is True:
            continue
        if key == "ticks":
            words.extend(map(str, value))
        elif key == "fire":
            words.append(str(value))
        elif op.module == "battle" and key in ("case", "variant"):
            if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", value):
                raise ValueError(f"Invalid {key} identifier")
            words.append(value)
        else:
            words.append(str(resolve(root, value)))
    return words


def run(root, name, args):
    op = OPERATIONS[name]
    try:
        if op.module == "bridge":
            from gamebridge.range_review import GROUPS, check_pack
            from gamebridge.range_verify import verify

            pack = resolve(root, args["pack"])
            group = args.get("group", "all")
            report = check_pack(pack, tuple(GROUPS) if group == "all" else (group,))
            if "verify" in args:
                report = verify(pack, resolve(root, args["verify"]), report)
            return {"ok": True, **report}
        if op.module == "battle":
            from battlestudio import barrage_cli as native
        else:
            from entitystudio import material_cli as native
        parser = argparse.ArgumentParser(exit_on_error=False)
        native.register(parser.add_subparsers(dest="command"))
        words = _words(Path(root), op, args)
        parsed = parser.parse_args(words)
        if op.module == "battle":
            result = native.run(parsed)
            if parsed.action == "schema":
                result["examples"] = [BARRAGE]
            return result
        return {"ok": True, **native.execute(parsed, words)}
    except (
        ValueError,
        OSError,
        ImportError,
        LookupError,
        TypeError,
        RuntimeError,
        argparse.ArgumentError,
    ) as exc:
        return dict(
            ok=False,
            error=dict(
                {"code": "invalid_input", "message": str(exc), "tool": name, "example": op.example},
                **getattr(exc, "details", {}),
            ),
        )
