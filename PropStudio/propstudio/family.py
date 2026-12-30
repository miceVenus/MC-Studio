"""Expand material families before block compilation. Dependencies determine registration order."""

from __future__ import annotations

from copy import deepcopy

from .templates import FORM_SLOTS, FORMS, ZH
from .validation import array, boolean, choice, identifier, mapping, require, string

COMMON = {
    "texture",
    "textures",
    "color",
    "layer",
    "hardness",
    "resistance",
    "friction",
    "speed",
    "jump",
    "sound",
    "tool",
    "tier",
    "tags",
    "item_tags",
    "light",
    "names",
    "flammable",
    "map_color",
}
NATIVE = COMMON | {"template", "base", "manual", "wooden", "drop", "recipe", "alternates", "press_ticks"}
SPECIAL = COMMON | {
    "template",
    "drop",
    "recipe",
    "model",
    "collision",
    "outline",
    "properties",
    "variants",
    "facing",
    "waterlogged",
    "mount",
    "components",
    "regions",
    "sockets",
    "bones",
    "clips",
    "tint",
    "bounce",
    "alternates",
}
DERIVED = (
    "bricks",
    "stairs",
    "slab",
    "wall",
    "fence",
    "pillar",
    "door",
    "trapdoor",
    "button",
    "pressure_plate",
    "fence_gate",
)


def names(values, key):
    data = mapping(values, f"{key}.names", ("en_us", "zh_cn"))
    en = string(data.get("en_us", key.replace("_", " ").title()), f"{key}.names.en_us")
    zh = string(data.get("zh_cn", en), f"{key}.names.zh_cn")
    return en, zh


def family_forms(id, spec, warnings):
    at = "families." + identifier(id, "family id")
    mapping(spec, at, COMMON | {"forms", "recipes", "wooden", "manual"})
    require("texture" in spec, f"{at}.texture is required")
    forms = spec.get("forms")
    if isinstance(forms, list):
        array(forms, at + ".forms", 1)
        for form in forms:
            choice(form, at + ".forms", FORMS)
        require(len(forms) == len(set(forms)), f"{at}.forms: duplicate template")
        forms = dict.fromkeys(forms, {})
    mapping(forms, at + ".forms", FORMS)
    require(forms, f"{at}.forms cannot be empty")
    recipes = boolean(spec.get("recipes", False), at + ".recipes")
    en, zh = names(spec.get("names", {}), id)
    ids = {}
    for form, override in sorted(forms.items()):
        allowed = NATIVE | {"id"} | set(FORM_SLOTS.get(form, ()))
        mapping(override, f"{at}.{form}", allowed - {"template"})
        ids[form] = identifier(override.get("id", f"{id}_{form}"), f"{at}.{form}.id")
    for form, override in sorted(forms.items()):
        path = f"{at}.forms.{form}"
        row = {k: deepcopy(v) for k, v in spec.items() if k in COMMON - {"names", "textures"}}
        row["template"] = form
        if form in ("door", "trapdoor"):
            row["manual"] = spec.get("manual", True)
        if form in ("fence", "button", "pressure_plate"):
            row["wooden"] = spec.get("wooden", False)
        if spec.get("names"):
            row["names"] = {
                "en_us": en + " " + form.replace("_", " ").title(),
                "zh_cn": zh + ZH[form]
                if "zh_cn" in spec["names"]
                else en + " " + form.replace("_", " ").title(),
            }
        row.update({k: v for k, v in override.items() if k in NATIVE - {"base", "textures"}})
        slots = FORM_SLOTS.get(form, ())
        inherited = mapping(spec.get("textures", {}), at + ".textures", set().union(*FORM_SLOTS.values()))
        row["textures"] = {k: v for k, v in inherited.items() if k in slots}
        row["textures"].update(mapping(override.get("textures", {}), path + ".textures", slots))
        row["textures"].update({s: override[s] for s in slots if s in override})
        if "base" in override or form in DERIVED and "block" in forms:
            ref = choice(override.get("base", "block"), path + ".base", forms)
            require(ref != form, f"{path} cannot derive from itself")
            row["base"] = ids[ref]
            if "base" in override and "texture" not in override:
                row.pop("texture")
        if recipes and form != "block":
            row.setdefault("recipe", True)
        if form in ("door", "pillar"):
            fallback = sorted(set(slots) - row["textures"].keys())
            if fallback:
                warnings.append(f"{path}: inheriting the main texture for {', '.join(fallback)}")
        yield ids[form], row, f"{id}/{form}"


def expand(doc, warnings):
    rows, origin = {}, {}

    def put(key, values, source):
        identifier(key, "block id")
        require(key not in rows, f"Duplicate registration {key} in {source} and {origin.get(key)}")
        rows[key], origin[key] = values, source
        require(len(rows) <= 1024, "At most 1024 blocks per pack")

    for key, family in sorted(mapping(doc.get("families", {}), "families").items()):
        for rid, row, source in family_forms(key, family, warnings):
            put(rid, row, source)
    for key, spec in sorted(mapping(doc.get("blocks", {}), "blocks").items()):
        put(key, deepcopy(mapping(spec, key)), "blocks." + key)
    require(rows, "The project needs at least one block or material family")
    result, visiting = {}, set()

    def visit(key):
        if key in result:
            return
        require(key not in visiting, f"Loop in material inheritance at {key}")
        require(len(visiting) < 64, f"{key}: too many chained materials")
        visiting.add(key)
        spec = rows[key]
        template = spec.setdefault(
            "template", "custom" if any(k in spec for k in SPECIAL - NATIVE) else "block"
        )
        choice(template, f"{key}.template", (*FORMS, "plant", "custom"))
        mapping(spec, key, SPECIAL if template == "custom" else NATIVE)
        if "base" in spec:
            ref = identifier(spec["base"], f"{key}.base")
            require(ref in rows, f"{key}: cannot find base {ref}")
            visit(ref)
            require(rows[ref]["template"] in ("block", "bricks"), f"{key}: base {ref} must be a cube")
            spec.setdefault("texture", rows[ref]["texture"])
        require("texture" in spec, f"{key}.texture is required")
        if template == "stairs":
            require("base" in spec, f"{key}: choose an existing block as stair base")
        result[key] = spec, origin[key]
        visiting.remove(key)

    for key in sorted(rows):
        visit(key)
    return result
