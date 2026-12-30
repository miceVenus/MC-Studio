"""Explain MCP input mistakes from the published schemas, without invoking a tool."""

import json
from difflib import get_close_matches
from itertools import islice

EXAMPLES = {
    "prop_init": {"output": "PropStudio/props/cocoa.json", "preset": "chocolate"},
    "prop_read": {"source": "PropStudio/props/cocoa.json"},
    "prop_inspect": {"source": "PropStudio/props/cocoa.json", "block": "milk_chocolate_stairs"},
    "prop_extract": {
        "source": "PropStudio/props/cocoa.json",
        "block": "milk_chocolate_stairs",
        "output": "out/stairs.json",
        "dry_run": True,
    },
    "prop_probe": {
        "source": "PropStudio/props/drawer.json",
        "block": "walnut_drawer",
        "ticks": [0, 3, 8],
        "ray": [[8, 28, 19], [8, 3, 19]],
    },
    "prop_patch": {
        "source": "PropStudio/props/cocoa.json",
        "changes": {"families.milk_chocolate.hardness": 2},
        "dry_run": True,
    },
    "prop_history": {"source": "PropStudio/props/cocoa.json"},
    "prop_restore": {
        "source": "PropStudio/props/cocoa.json",
        "revision": "PREVIOUS_REVISION",
        "dry_run": True,
    },
    "prop_validate": {"source": "PropStudio/props/cocoa.json", "strict": True},
    "prop_preview": {"source": "PropStudio/props/cocoa.json", "output": "cocoa.html"},
    "prop_render": {
        "source": "PropStudio/props/cocoa.json",
        "output": "cocoa.png",
        "layers": ["model", "collision"],
    },
    "prop_catalog": {"source": "PropStudio/props/cocoa.json", "output": "catalog.json"},
    "prop_bundle": {"source": "PropStudio/props/cocoa.json", "output": "out/cocoa.zip"},
    "prop_export": {"source": "PropStudio/props/cocoa.json", "output": "out/cocoa", "dry_run": True},
    "entity_check": {"id": "crystal_crab"},
    "entity_read": {"id": "crystal_crab"},
    "entity_preview": {"id": "crystal_crab"},
    "entity_timeline": {"id": "crystal_crab", "clip": "slam"},
    "entity_render": {"id": "crystal_crab", "clip": "slam", "tick": 16},
    "battle_check": {"suite": "crystal_crab"},
    "lab_status": {},
    "lab_prop_timeline": {"plugin": "workshop", "action": "start", "pos": [0, 0, 0]},
    "lab_photo": {"frames": 1},
    "lab_command": {"op": "block", "args": {"pos": [0, 0, 0]}},
    "scene_guide": {"topic": "build"},
    "list_scenes": {},
    "validate_scene": {"id": "demo:arena"},
    "render_scene": {"id": "demo:arena", "views": ["front", "hero"]},
    "audit_integrity": {"file": "scenes/demo/arena.json"},
    "vfx_init": {"output": "bloom.json", "options": {"preset": "garden"}},
    "vfx_patch": {"source": "bloom.json", "changes": {"tracks.vines.count": 8}, "dry_run": True},
    "vfx_render": {"source": "bloom.json", "output": "bloom.png"},
    "vfx_storyboard": {"source": "bloom.json", "output": "frames.png", "options": {"ticks": [0, 15, 45]}},
    "vfx_player": {"source": "clips.json", "output": "player", "options": {"package": "demo.boss.fx"}},
    "world_init": {"output": "valley.json", "options": {"preset": "ridge", "seed": "771"}},
    "vfx_beam": {"options": {"describe": True}},
    "vfx_beam_preview": {"source": "examples/vfx/helix.json", "output": "out/beam"},
    "world_arena": {"source": "examples/arena.json", "output": "range-flat", "options": {"case": "flat"}},
    "world_survey": {"source": "valley.json", "output": "survey.json", "options": {"count": 4}},
    "world_render": {"source": "valley.json", "output": "valley.png"},
}


def _issues(value, schema, path=""):
    """Check the public object contract. Domain validation stays with each Studio."""
    expected = schema.get("type")
    types = {
        "object": (dict,),
        "array": (list,),
        "integer": (int,),
        "number": (float, int),
        "string": (str,),
        "boolean": (bool,),
    }
    if isinstance(expected, str) and expected in types and type(value) not in types[expected]:
        yield f"{path or 'arguments'} expects {expected}"
        return
    if "enum" in schema and value not in schema["enum"]:
        yield f"{path} expects one of {schema['enum']}"
    if isinstance(value, list):
        if len(value) < schema.get("minItems", 0):
            yield f"{path} expects at least {schema['minItems']} items"
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            yield f"{path} expects at most {schema['maxItems']} items"
            return
        if "items" in schema:
            for i, item in enumerate(value):
                yield from _issues(item, schema["items"], f"{path}[{i}]")
    if expected in ("integer", "number"):
        if "minimum" in schema and value < schema["minimum"]:
            yield f"{path} expects at least {schema['minimum']}"
        if "maximum" in schema and value > schema["maximum"]:
            yield f"{path} expects at most {schema['maximum']}"
    if isinstance(value, dict) and "properties" in schema:
        fields = schema["properties"]
        prefix = path + "." if path else ""
        for key in schema.get("required", ()):
            if key not in value:
                yield f"missing {prefix}{key}"
        for key, child in value.items():
            if key in fields:
                yield from _issues(child, fields[key], prefix + key)
            elif schema.get("additionalProperties") is False:
                match = get_close_matches(key[:80], fields, n=1)
                hint = f" (did you mean {prefix}{match[0]}?)" if match else ""
                yield f"unknown {prefix}{key[:80]}{hint}"


def argument_error(name, schema, arguments):
    problems = list(islice(_issues(arguments, schema), 6))
    if not problems:
        return None
    message = f"{name}: " + "; ".join(problems)
    message += ". Allowed fields: " + (", ".join(schema["properties"]) or "none")
    error = {"code": "invalid_arguments", "tool": name, "message": message, "issues": problems}
    if name == "lab_command" and isinstance(arguments, dict) and arguments.get("op") == "photo":
        error["message"] += '. Use lab_photo with {"frames": 1} and read file from the result.'
    elif name in EXAMPLES or not schema.get("required"):
        error["example"] = EXAMPLES.get(name, {})
        error["message"] += ". Example: " + json.dumps(error["example"], ensure_ascii=False)
    else:
        error["message"] += ". Check inputSchema in tools/list for " + name
    return error


def error_result(error):
    return {
        "isError": True,
        "content": [{"type": "text", "text": error["message"]}],
        "structuredContent": {"ok": False, "error": error},
    }


class InvalidArguments(ValueError):
    def __init__(self, error):
        super().__init__(error["message"])
        self.error = error
