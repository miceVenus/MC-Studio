"""NeoForge 1.21.1 resource and data packs, independent of a game install or data-generator run."""

from __future__ import annotations

from collections import defaultdict

from .models import model_files
from .templates import TAGS
from .validation import array, dump, mapping, number, require, resource, string

CRAFTS = {
    "bricks": (["##", "##"], 4),
    "stairs": (["#  ", "## ", "###"], 4),
    "slab": (["###"], 6),
    "wall": (["###", "###"], 6),
    "fence": (["#S#", "#S#"], 3),
    "door": (["##", "##", "##"], 3),
    "trapdoor": (["###", "###"], 2),
    "pillar": (["#", "#"], 2),
    "fence_gate": (["S#S", "S#S"], 1),
    "pressure_plate": (["##"], 1),
    "button": (["#"], 1),
}


def recipe(id, spec):
    mapping(spec, f"{id}.recipe", ("pattern", "key", "count"))
    pattern = array(spec.get("pattern"), f"{id}.recipe.pattern", 1, 3)
    for line in pattern:
        string(line, f"{id}.recipe.pattern", 3)
    require(len({len(line) for line in pattern}) == 1, f"{id}: ragged recipe pattern")
    keys = mapping(spec.get("key"), f"{id}.recipe.key")
    require(keys.keys() == set("".join(pattern)) - {" "}, f"{id}: recipe keys do not match the pattern")
    ingredients = {}
    for key, value in keys.items():
        require(
            len(key) == 1 and key.isascii() and key.isprintable(), f"{id}: use a single ASCII recipe symbol"
        )
        is_tag = string(value, id + ".recipe.key").startswith("#")
        ingredients[key] = {
            "tag" if is_tag else "item": resource(value.removeprefix("#"), id + ".recipe.key")
        }
    return {
        "type": "minecraft:crafting_shaped",
        "category": "building",
        "pattern": pattern,
        "key": ingredients,
        "result": {
            "id": id,
            "count": number(spec.get("count", 1), f"{id}.recipe.count", 1, 64, integer=True),
        },
    }


def craft(block):
    if block.cfg["recipe"] is not True:
        return recipe(block.id, block.cfg["recipe"])
    pattern, amount = CRAFTS[block.form]
    keys = {"#": block.ns + ":" + block.cfg["base"]}
    if "S" in "".join(pattern):
        keys["S"] = "minecraft:stick"
    return recipe(block.id, {"pattern": pattern, "key": keys, "count": amount})


def loot(block):
    def state(properties):
        return {"condition": "minecraft:block_state_property", "block": block.id, "properties": properties}

    name = block.cfg["drop"]
    entry = {"type": "minecraft:item", "name": block.id if name == "self" else name}
    pool = {"rolls": 1, "entries": [entry]}
    if block.form == "slab":
        entry["functions"] = [
            {"function": "minecraft:set_count", "count": 2, "conditions": [state({"type": "double"})]},
            {"function": "minecraft:explosion_decay"},
        ]
    else:
        pool["conditions"] = [{"condition": "minecraft:survives_explosion"}]
    if block.form == "door":
        entry["conditions"] = [state({"half": "lower"})]
    if "consume" in block.components and entry["name"] == block.id:
        entry["conditions"] = [state({"bites": "0"})]
    return {"type": "minecraft:block", "pools": [pool] if name != "none" else []}


def tags(block):
    cfg = block.cfg
    base = set(cfg["tags"])
    items = set(cfg["item_tags"])
    if tag := TAGS.get(block.form):
        base.add("minecraft:" + tag)
        if block.form not in ("pressure_plate",):
            items.add("minecraft:" + tag)
    if cfg["wooden"]:
        wooden = "minecraft:wooden_" + TAGS[block.form]
        base.add(wooden)
        items.add(wooden)
    if cfg["tool"] != "any":
        base.add("minecraft:mineable/" + cfg["tool"])
    if cfg["tier"] not in ("any", "wood"):
        base.add("minecraft:needs_" + cfg["tier"] + "_tool")
    return {"block": base, "item": items}


def generate(pack):
    files = {}
    langs = {"en_us": {}, "zh_cn": {}}
    if any("seat" in b.components for b in pack.blocks.values()):
        langs["en_us"][f"entity.{pack.ns}.prop_seat"] = "Seat"
        langs["zh_cn"][f"entity.{pack.ns}.prop_seat"] = "座位"
    tagged = defaultdict(set)

    def put(path, content):
        require(path not in files, f"Duplicate resource {path}")
        files[path] = dump(content) if not isinstance(content, bytes) else content

    for rid, data in sorted(pack.textures.files.items()):
        ns, name = rid.split(":")
        put(f"assets/{ns}/textures/{name}.png", data)
    for key, block in pack.blocks.items():
        root = f"assets/{pack.ns}"
        state, models, item = model_files(block)
        put(f"{root}/blockstates/{key}.json", state)
        for rid, model in models.items():
            ns, name = rid.split(":")
            put(f"assets/{ns}/models/{name}.json", model)
        put(f"{root}/models/item/{key}.json", item)
        translation = f"block.{pack.ns}.{key}"
        langs["en_us"][translation], langs["zh_cn"][translation] = block.en, block.zh
        put(f"data/{pack.ns}/loot_table/blocks/{key}.json", loot(block))
        if block.cfg["recipe"]:
            put(f"data/{pack.ns}/recipe/{key}.json", craft(block))
        for kind, names in tags(block).items():
            for tag in names:
                ns, name = tag.split(":")
                tagged[f"data/{ns}/tags/{kind}/{name}.json"].add(block.id)
    for path, values in sorted(tagged.items()):
        put(path, {"replace": False, "values": sorted(values)})
    for lang, messages in langs.items():
        put(f"assets/{pack.ns}/lang/{lang}.json", messages)
    return files
