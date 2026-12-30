"""Read-only discovery built from the active MCP catalog."""

from studio_common.tool_help import EXAMPLES

from .offline import OPERATIONS
from .workspace import MODULES

TOOL = {
    "name": "mcstudio_guide",
    "description": "Discover enabled Studios. Pass a module, topic or exact tool name for steps, arguments and examples.",
    "annotations": {"readOnlyHint": True, "destructiveHint": False, "openWorldHint": False},
    "inputSchema": {
        "type": "object",
        "properties": {"topic": {"type": "string"}},
        "required": [],
        "additionalProperties": False,
    },
}

# Refer to native tools by name so the guide never needs a second schema registry.
WORKFLOWS = {
    "music": (
        "music_doctor music_new music_inspect music_write music_validate music_analyze music_mix_report music_render music_preview music_export",
        "Use an ID or a workspace-relative .muser.json. Inspect with full=true to edit a copy. "
        "Use fresh output paths. Preview compares mixes offline. Export writes a separate assets tree.",
    ),
    "prop": (
        "prop_init prop_inspect prop_probe prop_patch prop_history prop_restore prop_validate prop_render prop_extract prop_catalog prop_export prop_compare",
        "Use prop_inspect for revision and paths. Try a dry patch first, then supply expect and dry_run=false. Confirm poses with prop_probe and compare the catalog to an in-game snapshot.",
    ),
    "block": (
        "scene_guide write_scene validate_scene audit_integrity audit_routes render_scene build_scene",
        "Group parts by stable uid. Check structural connectivity and walkable routes separately.",
    ),
    "entity": (
        "entity_read entity_check entity_preview entity_combat_view entity_joint_pose entity_distance_review entity_material_audit entity_arena_handoff entity_motion_check entity_export_runtime",
        "Use the entity id. Inspect silhouettes, attack timing and contact frames before exporting.",
    ),
    "battle": (
        "battle_check battle_barrage battle_run battle_audit",
        "Validate the suite offline. Run only in a disposable live arena. Review assertions and evidence.",
    ),
    "vfx": (
        "vfx_init vfx_validate vfx_storyboard vfx_render vfx_probe vfx_compare vfx_player",
        "Compare the same camera and tick. Export related skills in one vfx-player-pack/1 manifest.",
    ),
    "world": (
        "world_init world_validate world_survey world_render world_compare world_build",
        "Keep the seed as a decimal string. Compare the same seed and window before export.",
    ),
    "bridge": (
        "lab_range_review lab_status lab_command lab_step lab_photo lab_prop_timeline",
        "Use lab_range_review for offline packs. In a live session confirm dimension and origin, read back state and keep the returned file.",
    ),
}

TOPICS = {
    "linked": (
        "combat",
        {
            "launcher": "python -m mcstudio.linked",
            "steps": [
                "python -m mcstudio.linked create linked.json",
                "python -m mcstudio.linked combat validate linked.json",
                "python -m mcstudio.linked combat sample linked.json --ticks 84 85 96 109",
                "python -m mcstudio.linked combat export linked.json --output clock.json",
            ],
            "note": "Explicitly enable the bundled Battle and VFX adapters. Documents cannot load code.",
        },
    ),
    "cover_timing": (
        "prop",
        {
            "setup": {"tool": "prop_init", "arguments": {"output": "cover.json", "preset": "cover"}},
            "clock": {
                "tool": "combat_export",
                "arguments": {"source": "examples/combat/refraction.json", "output": "clock.json"},
            },
            "probe": {
                "tool": "prop_probe",
                "arguments": {
                    "source": "cover.json",
                    "block": "brass_shutter",
                    "direction": "close",
                    "schedule": "clock.json",
                    "event": "fire",
                    "offset": -4,
                    "ticks": [3, 4, 5],
                    "ray": [[8, 8, -8], [8, 8, 24]],
                },
            },
            "note": "Requires an exported clock. Compare timerOrder at the same skillTick. Offline predictions do not measure host damage.",
        },
    ),
    "prop_timeline": (
        "bridge",
        {
            "start": {"plugin": "workshop", "action": "start", "pos": [0, 0, 0]},
            "export": {"plugin": "workshop", "action": "stop", "save": True},
            "replay": "mcstudio bridge prop-timeline replay trace.json --seq 3",
            "note": "Call lab_prop_timeline with a --lab or --timeline build. Use worldPos for absolute block coordinates. Save before closing the server.",
        },
    ),
    "drawer": (
        "prop",
        {
            "init": {"preset": "drawer", "output": "PropStudio/props/drawer.json"},
            "inspect": {"source": "PropStudio/props/drawer.json", "block": "walnut_drawer"},
            "patch": {
                "source": "PropStudio/props/drawer.json",
                "changes": {"blocks.walnut_drawer.model.main_pull.glow": 3},
                "dry_run": True,
            },
            "probe": {
                "source": "PropStudio/props/drawer.json",
                "block": "walnut_drawer",
                "ticks": [0, 3, 8],
                "ray": [[8, 28, 19], [8, 3, 19]],
            },
            "note": "Use expect from prop_inspect, and dry_run=false to publish the same patch. For gameplay tests use a separate --lab build in GameBridge.",
        },
    ),
    "materials": (
        "prop",
        {
            "command": "mcstudio prop init PropStudio/props/cocoa.json --preset chocolate",
            "validate": "mcstudio prop validate PropStudio/props/cocoa.json --strict",
            "extract": "mcstudio prop extract PropStudio/props/cocoa.json --block milk_chocolate_stairs -o out/stairs.json --strict",
            "export": "mcstudio prop export PropStudio/props/cocoa.json -o out/cocoa",
            "note": "Export creates a Gradle project and catalog.json. Only --build runs the wrapper.",
        },
    ),
    "catalog": (
        "block",
        {
            "command": "mcstudio block build platform.json --strict --catalog custom.json -o out",
            "custom.json": {
                "eclipse_orrery:orrery_pedestal": {
                    "properties": {"lit": ["false", "true"]},
                    "default": {"lit": "false"},
                    "color": "#A467C1",
                }
            },
            "state": "eclipse_orrery:orrery_pedestal[lit=true]",
            "note": "No compiled JAR needed for offline validation and NBT. The game still needs the registered block.",
        },
    ),
    "fixtures": (
        "battle",
        {
            "suite": {
                "format": "battlestudio/1",
                "id": "demo",
                "fixtures": {
                    "arena": [
                        {"op": "weather", "rain": False},
                        {"op": "spawn", "id": "cow", "type": "minecraft:cow", "pos": [0, 1, 0], "ai": False},
                    ]
                },
                "cases": [
                    {
                        "id": "spawn",
                        "title": "Spawn a cow",
                        "setup": ["arena"],
                        "ticks": 20,
                        "expect": [{"path": "final.cow.type", "eq": "minecraft:cow"}],
                    }
                ],
            },
            "note": "Cases reset automatically. Omit reset. Each case requires explicit expect assertions.",
        },
    ),
    "player": (
        "vfx",
        {
            "command": "mcstudio vfx player clips.json --package demo.boss.fx -o player",
            "clips.json": {
                "format": "vfx-player-pack/1",
                "default": "slash",
                "clips": [
                    {"key": "slash", "source": "slash.json"},
                    {"key": "nova", "source": "nova.json"},
                ],
            },
            "note": "Give each effect a distinct resource id. All clips share one VfxPlayer and Telegraph.Shape.",
        },
    ),
    "yaw": (
        "vfx",
        {
            "java": "Telegraph.sector(6, Telegraph.fromMinecraftYaw(entity.getYRot()), 90, 0xffaa00)",
            "note": "Degrees. Zero faces +Z. Minecraft +90 faces -X. Convert once. Reach is in blocks.",
        },
    ),
    "weather": ("bridge", "weather"),
    "block_query": ("bridge", "block"),
    "photo": ("bridge", "photo"),
}


def _template(schema):
    """Required inputs for tools needing user data. Placeholders are never sent as arguments."""
    if "default" in schema:
        return schema["default"]
    if schema.get("enum"):
        return schema["enum"][0]
    if schema.get("type") == "object" and schema.get("required"):
        return {key: _template(schema.get("properties", {}).get(key, {})) for key in schema["required"]}
    if schema.get("type") == "array":
        return [_template(schema.get("items", {}))]
    return "<" + str(schema.get("type", "value")) + ">"


def lookup(server, topic=""):
    active = set(server.routes.values())
    modules = {key: data[3] for key, data in MODULES.items() if key in active}
    if "combat" in active:
        modules["combat"] = "Shared cast clock, component schemas, preview pairs and evidence"
    topics = {key: data for key, data in TOPICS.items() if data[0] in modules}
    key = topic.strip().lower()
    if not key:
        return {
            "ok": True,
            "modules": modules,
            "topics": list(topics),
            "unavailable": server.unavailable,
            "next": "Pass a module name for a workflow or a tool name for inputSchema and an example.",
        }
    if key == "combat" and key in modules:
        from .combat import EXAMPLES as combat_examples

        return {
            "ok": True,
            "module": key,
            "description": modules[key],
            "steps": list(combat_examples),
            "examples": combat_examples,
            "note": "Use inspect for revision and components. Sample with ticks, range or around. Supply output for paired wire previews. Retime is dry unless expect and a new output are set. Captures are never retimed.",
        }
    if key in modules:
        steps, note = WORKFLOWS[key]
        return {
            "ok": True,
            "module": key,
            "description": modules[key],
            "steps": [name for name in steps.split() if server.routes.get(name) == key],
            "note": note,
            "topics": [k for k, (mod, _) in topics.items() if mod == key],
            "tools": [name for name, mod in server.routes.items() if mod == key],
        }
    if key in topics:
        module, detail = topics[key]
        if module == "bridge" and isinstance(detail, str):
            from gamebridge.operations import describe

            info = describe()
            example = (
                {"tool": "lab_photo", "arguments": EXAMPLES["lab_photo"]}
                if detail == "photo"
                else {"tool": "lab_command", "arguments": {"op": detail, "args": info["examples"][detail]}}
            )
            detail = {
                "operation": detail,
                **info["commands"][detail],
                "note": info["notes"][detail],
                "example": example,
                "units": info["units"],
            }
        return {"ok": True, "module": module, "topic": key, **detail}
    if key in server.routes:
        tool = next(t for t in server.tools if t["name"] == key)
        result = {"ok": True, "module": server.routes[key], **tool}
        if server.routes[key] == "combat":
            from .combat import EXAMPLES as combat_examples

            result["example"] = combat_examples[key]
        elif server.routes[key] == "music":
            result.update(
                example=server.music.EXAMPLES[key], cli="mcstudio music " + key[6:].replace("_", "-")
            )
        elif key in OPERATIONS:
            op = OPERATIONS[key]
            result.update(example=op.example, cli=f"mcstudio {op.module} {op.command}")
            if op.prerequisites:
                result["prerequisites"] = list(op.prerequisites)
        elif key in EXAMPLES or not tool["inputSchema"].get("required"):
            result["example"] = EXAMPLES.get(key, {})
        else:
            result["requiredInputs"] = tool["inputSchema"]["required"]
            result["inputTemplate"] = _template(tool["inputSchema"])
        return result
    return {
        "ok": False,
        "error": "Unknown or disabled topic",
        "modules": list(modules),
        "topics": list(topics),
    }
