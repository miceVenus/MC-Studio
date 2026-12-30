"""Small, entirely original projects for learning, smoke tests and live verification."""

from .project import MaterialFamily, Project

PRESETS = ("block", "chocolate", "extended", "furniture", "parlour", "drawer", "workshop", "cover")


def example(preset, namespace="workshop"):
    if preset == "block":
        return Project(namespace).block("tile", texture={"color": "#884536", "pattern": "tile"})
    if preset in ("chocolate", "extended"):
        return chocolate(namespace, extended=preset == "extended")
    if preset == "furniture":
        return furniture(namespace)
    if preset == "parlour":
        return parlour(namespace)
    if preset == "drawer":
        return drawers(namespace)
    if preset == "cover":
        return cover(namespace)
    if preset == "workshop":
        return workshop(namespace)
    raise ValueError("Unknown sample " + preset)


def chocolate(namespace="workshop", *, extended=False):
    pack = Project(namespace, name="Cocoa Works · 可可工坊", version="0.4.0")
    for name, pattern in (
        ("milk", "tile"),
        ("bricks", "bricks"),
        ("column", "fluted"),
        ("cut", "end"),
        ("leaf_top", "upper"),
        ("leaf_bottom", "lower"),
        ("handle", "door"),
        ("hatch", "hatch"),
    ):
        pack.texture(name, {"color": "#995537", "pattern": pattern})
    material = MaterialFamily(
        "milk_chocolate",
        "milk",
        hardness=1.5,
        resistance=3,
        sound="minecraft:wood",
        names={"en_us": "Milk Chocolate", "zh_cn": "牛奶巧克力"},
        map_color="color_brown",
        tool="axe",
        recipes=True,
    ).generate()
    material.override("bricks", texture="bricks")
    for form in ("stairs", "slab", "wall"):
        material.override(form, base="bricks")
    material.override("pillar", side="column", end="cut")
    material.override("door", lower="leaf_bottom", upper="leaf_top", item="handle")
    material.override("trapdoor", texture="hatch")
    if extended:
        material.generate("button", "fence_gate", "pressure_plate")
        pack.block(
            "mint",
            template="plant",
            texture={"pattern": "leaf", "color": "#5e994d"},
            hardness=0,
            sound="grass",
            names={"en_us": "Mint", "zh_cn": "薄荷"},
        )
    return pack.add(material)


def cube(name, bounds, texture="all", **fields):
    return {"id": name, "box": list(bounds), "texture": texture, **fields}


def furnishing_materials(pack):
    for key, color, pattern in [
        ("walnut", "#774130", "planks"),
        ("heartwood", "#ab623b", "grain"),
        ("espresso", "#44231e", "grain"),
        ("velvet", "#147373", "grain"),
        ("brass", "#e8a953", "grain"),
        ("patina", "#325852", "grain"),
        ("glass", "#fff6ba", "grain"),
        ("linen", "#fae1b7", "grain"),
        ("raspberry", "#a83947", "grain"),
        ("cream", "#ffe4b5", "grain"),
    ]:
        pack.texture(key, {"color": color, "pattern": pattern})
    return pack


def chair():
    model = [
        cube("frame", [1, 6, 3, 15, 8, 15]),
        cube("cushion", [1.5, 8, 3, 14.5, 9.5, 14.5], "fabric"),
        cube("back", [3, 10, 1, 13, 18, 3], "fabric"),
        cube("crown", [1, 18, 1, 15, 19, 3]),
        cube("button", [7, 13, 3, 9, 15, 3.5], "trim"),
    ]
    for x in (1, 13):
        for z in (1, 13):
            model.append(cube(f"leg_{x}_{z}", [x, 1, z, x + 2, 18 if z == 1 else 6, z + 2]))
            model.append(cube(f"shoe_{x}_{z}", [x, 0, z, x + 2, 1, z + 2], "trim"))
        model.append(cube(f"finial_{x}", [x, 19, 1, x + 2, 20, 3], "trim"))
    return {
        "template": "custom",
        "names": {"en_us": "Velvet Chair", "zh_cn": "绒面高背椅"},
        "texture": "walnut",
        "textures": {"fabric": "velvet", "trim": "brass"},
        "hardness": 1.5,
        "resistance": 3,
        "sound": "wood",
        "tool": "axe",
        "map_color": "wood",
        "facing": True,
        "mount": "floor",
        "model": model,
        "collision": [[1, 0, 1, 15, 9.5, 15], [1, 9.5, 1, 15, 16, 3]],
        "outline": [
            [1, 6, 1, 15, 9.5, 15],
            [1, 9.5, 1, 15, 19, 3],
            *[[x, 0, z, x + 2, 6, z + 2] for x in (1, 13) for z in (1, 13)],
        ],
    }


def lamp():
    metal = [
        cube("plate", [5, 3, 0, 11, 13, 2]),
        cube("arm", [7, 4, 2, 9, 6, 8], "gold"),
        cube("base", [4, 5, 4, 12, 7, 12]),
        cube("cap", [4, 13, 4, 12, 14, 12]),
        cube("knob", [7, 14, 7, 9, 15, 9], "gold"),
    ]
    for x in (5, 10):
        for z in (5, 10):
            metal.append(cube(f"rod_{x}_{z}", [x, 7, z, x + 1, 13, z + 1], "gold"))
    pane = cube("bulb", [5.25, 7, 5.25, 10.75, 13, 10.75], "pane", faces={"up": False, "down": False})
    return {
        "template": "custom",
        "names": {"en_us": "Carriage Lamp", "zh_cn": "黄铜壁灯"},
        "texture": "patina",
        "textures": {"pane": "glass", "gold": "brass"},
        "hardness": 1,
        "resistance": 2,
        "sound": "lantern",
        "mount": "wall",
        "facing": True,
        "waterlogged": True,
        "properties": {"lit": ["true", "false"]},
        "light": 13,
        "model": [*metal, {**pane, "shade": False, "glow": 15}],
        "collision": [],
        "outline": [[5, 3, 0, 11, 13, 2], [4, 4, 4, 12, 15, 12]],
        "variants": [
            {"when": {"lit": False}, "light": 0, "textures": {"pane": "espresso"}, "model": [*metal, pane]}
        ],
    }


def furniture(namespace="workshop"):
    pack = furnishing_materials(Project(namespace, name="Parlour · 会客厅", version="0.4.0"))
    pack.block("velvet_chair", **chair())
    pack.block("carriage_lamp", **lamp())
    pack.block(
        "sugar_prism",
        template="custom",
        texture="patina",
        textures={"rim": "brass", "gem": "raspberry"},
        names={"en_us": "Sugar Prism", "zh_cn": "糖晶摆件"},
        tool="pickaxe",
        sound="amethyst",
        properties={"cut": ["rose", "mint", "clear"]},
        facing=True,
        waterlogged=True,
        model=[
            cube("base", [2, 0, 2, 14, 2, 14]),
            cube("trim", [3, 2, 3, 13, 3, 13], "rim"),
            cube(
                "crystal",
                [5, 4, 5, 11, 10, 11],
                "gem",
                glow=6,
                tint="#fff1e2",
                rotation={"origin": [8, 7, 8], "axis": "z", "angle": 45},
                faces={"south": {"uv": [2, 2, 14, 14], "rotation": 90}},
            ),
        ],
        collision=[[2, 0, 2, 14, 3, 14], [4, 3, 5, 12, 11, 11]],
        outline=[[2, 0, 2, 14, 3, 14], [4, 3, 5, 12, 11, 11]],
        variants=[
            {"when": {"cut": "mint"}, "textures": {"gem": "velvet"}, "light": 4},
            {"when": {"cut": "clear"}, "textures": {"gem": "linen"}, "light": 9},
        ],
    )
    return pack


def feast():
    plate = [
        cube("foot", [2, 0, 2, 14, 0.6, 14]),
        cube("dish", [1, 0.6, 1, 15, 1.2, 15], "rim"),
        cube("glaze", [1.5, 1.2, 1.5, 14.5, 1.4, 14.5]),
    ]
    portions = []
    for i, (x, z) in enumerate(((8.25, 8.25), (2.75, 8.25), (8.25, 2.75), (2.75, 2.75))):
        portions.append(
            [
                cube(f"base_{i}", [x, 1.4, z, x + 5, 3, z + 5], "sponge"),
                cube(f"jam_{i}", [x, 3, z, x + 5, 3.8, z + 5], "berry"),
                cube(f"icing_{i}", [x, 3.8, z, x + 5, 5, z + 5], "frosting"),
                cube(f"fruit_{i}", [x + 1.5, 5, z + 1.5, x + 3.5, 6.4, z + 3.5], "berry"),
            ]
        )

    def stage(bites):
        shape = [[1, 0, 1, 15, 1.4, 15], *[[*p[0]["box"][:4], 6.4, p[0]["box"][5]] for p in portions[bites:]]]
        return {
            "model": plate + [c for part in portions[bites:] for c in part],
            "outline": shape,
            "collision": shape,
        }

    return {
        "template": "custom",
        "texture": "linen",
        "textures": {"rim": "brass", "sponge": "heartwood", "berry": "raspberry", "frosting": "cream"},
        "mount": "floor",
        "sound": "decorated_pot",
        "hardness": 0.5,
        "names": {"en_us": "Raspberry Slices", "zh_cn": "覆盆子方糕"},
        **stage(0),
        "variants": [{"when": {"bites": i}, **stage(i)} for i in range(1, 5)],
        "components": {"consume": {"servings": 4, "nutrition": 2, "saturation": 0.3, "always": True}},
    }


def cabinet():
    return {
        "template": "custom",
        "facing": True,
        "texture": "walnut",
        "textures": {"trim": "brass", "inlay": "velvet", "shadow": "espresso"},
        "names": {"en_us": "Tea Cabinet", "zh_cn": "黄铜茶柜"},
        "sound": "wood",
        "tool": "axe",
        "model": [
            cube("body", [0, 1, 0, 16, 15, 13]),
            cube("plinth", [0.5, 0, 0, 15.5, 1, 14.5], "shadow"),
            cube("top", [0, 15, 0, 16, 16, 16], "shadow"),
            cube("panel", [0, 1, 13, 16, 15, 14]),
            *[cube(f"door_{int(x)}", [x, 2, 14, x + 6.5, 14, 14.5], "inlay") for x in (1, 8.5)],
            *[cube(f"knob_{int(x)}", [x, 7, 14.5, x + 1, 9, 16], "trim") for x in (5.5, 9.5)],
        ],
        "collision": [[0, 0, 0, 16, 15, 15], [0, 15, 0, 16, 16, 16]],
        "outline": [[0, 0, 0, 16, 15, 15], [0, 15, 0, 16, 16, 16]],
        "components": {"inventory": {"rows": 3}},
    }


def parlour(namespace="workshop"):
    pack = furniture(namespace)
    blocks = pack.document["blocks"]
    blocks["velvet_chair"].update(sockets={"seat": {"pos": [8, 9.5, 9.5]}}, components={"seat": {}})
    blocks["carriage_lamp"].update(components={"switch": {"property": "lit", "signal": True}})
    blocks["sugar_prism"].update(components={"cycle": {"property": "cut"}, "projectile": {"action": "cycle"}})
    pack.block("raspberry_slices", **feast())
    pack.block("tea_cabinet", **cabinet())
    return pack


def drawer(*, double=False):
    """A solid case with a fixed collision and moving, independently accessible trays."""
    model = [
        cube("base", [0, 0, 0, 16, 1.5, 16], "edge"),
        cube("top", [0, 14.5, 0, 16, 16, 16], "edge"),
        cube("left", [0, 1.5, 0, 1.5, 14.5, 14.5]),
        cube("right", [14.5, 1.5, 0, 16, 14.5, 14.5]),
        cube("back", [1.5, 1.5, 0, 14.5, 14.5, 1], "edge"),
    ]
    if double:
        model.append(cube("divider", [1.5, 7.6, 1, 14.5, 8.4, 14.5], "edge"))
    bones, clips, parts, regions, sockets = {}, {}, {}, {}, {}
    trays = [("upper", 8.5, 14.4), ("lower", 1.6, 7.5)] if double else [("main", 1.6, 14.4)]
    for slot, (key, b, t) in enumerate(trays):
        name = "tray_" + key
        clip = "slide_" + key
        middle = (b + t) / 2
        rail = min(t - 0.4, b + 3)

        def panel(suffix, bounds, tex, key=key, name=name, **opts):
            return cube(key + "_" + suffix, bounds, tex, bone=name, **opts)

        model.extend(
            [
                panel("bottom", [1.6, b, 1.25, 14.4, b + 0.75, 13.5], "edge"),
                panel("left", [1.6, b + 0.75, 1.25, 2.35, rail, 13.5], "inlay"),
                panel("right", [13.65, b + 0.75, 1.25, 14.4, rail, 13.5], "inlay"),
                panel("rear", [2.35, b + 0.75, 1.25, 13.65, rail, 2], "edge"),
                panel("face", [1.55, b, 13.5, 14.45, t, 14.55], "all"),
                panel("panel", [2, b + 0.55, 14.55, 14, t - 0.55, 14.8], "cloth", faces={"north": False}),
                panel("pull", [6, middle - 0.7, 14.8, 10, middle + 0.7, 16], "gold", faces={"north": False}),
            ]
        )
        bones[name] = {"pivot": [8, b, 8]}
        clips[clip] = {
            "length": 8,
            "curve": "smoothstep",
            "tracks": {name: [[0, 0, 0, 0, 0, 0, 0], [8, 0, 0, 8, 0, 0, 0]]},
        }
        parts[key] = {"clip": clip, "slot": slot, "display": "prize_" + key}
        sockets["prize_" + key] = {"pos": [8, b + 2.8, 10.75], "bone": name, "rotate": [-50, 0, 0]}
        sockets["grip_" + key] = {"pos": [8, middle, 16], "bone": name}
        pocket = {"part": key, "bone": name, "box": [3, b + 0.7, 7, 13, min(t, b + 5), 13.5]}
        regions["handle_" + key] = {
            "action": "motion",
            "part": key,
            "bone": name,
            "box": [1.5, b, 13.5, 14.5, t, 16],
        }
        regions["take_" + key] = {"action": "take", **pocket}
        regions["put_" + key] = {"action": "insert", **pocket}
    return {
        "template": "custom",
        "facing": True,
        "sound": "wood",
        "tool": "axe",
        "map_color": "wood",
        "names": {
            "en_us": "Twin Drawers" if double else "Walnut Drawer",
            "zh_cn": "双屉柜" if double else "胡桃木抽屉",
        },
        "texture": "walnut",
        "textures": {"edge": "espresso", "inlay": "heartwood", "cloth": "velvet", "gold": "brass"},
        "model": model,
        "collision": [[0, 0, 0, 16, 16, 16]],
        "outline": [[0, 0, 0, 16, 16, 16]],
        "bones": bones,
        "clips": clips,
        "sockets": sockets,
        "regions": regions,
        "components": {"motion": {"parts": parts}, "inventory": {"mode": "slots", "rows": 1}},
    }


def control(source):
    """Bake the closed pose exactly once to provide the matching GameBridge baseline."""
    static = {
        k: v for k, v in source.items() if k not in ("bones", "clips", "sockets", "regions", "components")
    }
    static["model"] = [{k: v for k, v in c.items() if k != "bone"} for c in source["model"]]
    static["names"] = {"en_us": "Drawer · Static", "zh_cn": "对照组 · 静态抽屉"}
    return static


def hinged():
    case = drawer()
    case["model"] = case["model"][:5] + [
        cube("lining", [1.5, 1.5, 1, 14.5, 14.5, 3], "cloth"),
        cube("shelf", [1.5, 7, 3, 14.5, 8, 13], "inlay"),
        cube("door", [1.6, 1.6, 13.5, 14.4, 14.4, 14.75], "all", bone="door"),
        cube("panel", [2.25, 2.25, 14.75, 13.75, 13.75, 15], "cloth", bone="door"),
        cube("handle", [11.5, 6, 15, 12.5, 10, 16], "gold", bone="door"),
    ]
    case.update(
        names={"en_us": "Keepsake Cabinet", "zh_cn": "珍藏柜"},
        bones={"door": {"pivot": [1.6, 8, 14.75]}},
        clips={
            "swing": {"length": 10, "tracks": {"door": [[0, 0, 0, 0, 0, 0, 0], [10, 0, 0, 0, 0, -90, 0]]}}
        },
        sockets={"pull": {"bone": "door", "pos": [12, 8, 16]}},
        regions={
            "door": {"action": "motion", "bone": "door", "box": [1.5, 1.5, 13.5, 14.5, 14.5, 16]},
            "inside": {"action": "inventory", "box": [1.5, 1.5, 2, 14.5, 14.5, 13]},
        },
        components={
            "inventory": {"requires": "main", "rows": 2},
            "motion": {
                "clip": "swing",
                "open_sound": "minecraft:block.wooden_trapdoor.open",
                "close_sound": "minecraft:block.wooden_trapdoor.close",
            },
        },
    )
    return case


def drawers(namespace="workshop"):
    pack = furnishing_materials(Project(namespace, name="Secret drawers · 秘密抽屉", version="0.4.0"))
    pack.block("walnut_drawer", **drawer())
    pack.block("static_drawer", **control(drawer()))
    pack.block("twin_drawers", **drawer(double=True))
    pack.block("keepsake_cabinet", **hinged())
    return pack


def cover(namespace="workshop"):
    """A sight port in a wall. The shutter swings into its own cell, leaving the frame solid."""
    pack = Project(namespace, name="Brass shutter · 黄铜防护窗", version="1.0.0")
    for key, color in (("bronze", "#a46939"), ("trim", "#ffd373"), ("enamel", "#186261"), ("rim", "#372936")):
        pack.texture(key, {"color": color, "pattern": "grain"})
    frame = [
        [0, 0, 0, 16, 1.5, 5],
        [0, 14.5, 0, 16, 16, 5],
        [0, 1.5, 0, 1, 14.5, 5],
        [15, 1.5, 0, 16, 14.5, 5],
    ]
    panel = [2, 1.75, 1.5, 14.5, 14.25, 3]
    closed = [*frame, panel]
    opened = [*frame, [1.25, 1.75, 2.25, 2.75, 14.25, 14.75]]
    model = [cube(f"frame_{i}", box, "rim") for i, box in enumerate(frame)]
    model.extend(
        [
            cube("leaf", panel, bone="door"),
            cube("inlay", [3, 2.5, 3, 13.75, 13.5, 3.18], "enamel", bone="door"),
            cube("pull", [12, 6.5, 3.18, 13.25, 9.5, 3.65], "trim", bone="door"),
            cube("beacon", [12.25, 7.5, 3.65, 13, 8.5, 3.8], "enamel", bone="door", glow=12),
        ]
    )
    for i, y in enumerate((3, 12)):
        model.append(cube(f"band_{i}", [3.25, y, 3.18, 13.5, y + 1, 3.4], "trim", bone="door"))
        model.append(cube(f"hinge_{i}", [1, y - 0.5, 1.5, 2, y + 1.5, 3.25], "trim"))
    return pack.block(
        "brass_shutter",
        template="custom",
        names={"en_us": "Brass Shutter", "zh_cn": "黄铜防护窗"},
        texture="bronze",
        textures={k: k for k in ("trim", "enamel", "rim")},
        sound="metal",
        tool="pickaxe",
        map_color="metal",
        facing=True,
        model=model,
        collision=closed,
        outline=closed,
        variants=[{"when": {"open": True}, "collision": opened, "outline": opened}],
        bones={"door": {"pivot": [2, 8, 2.25]}},
        clips={"swing": {"length": 10, "tracks": {"door": [[0] * 7, [10, 0, 0, 0, 0, -90, 0]]}}},
        sockets={"beacon": {"bone": "door", "pos": [12.625, 8, 3.8]}},
        regions={"shutter": {"action": "motion", "bone": "door", "box": [2, 1.75, 1.5, 14.5, 14.25, 3.8]}},
        components={
            "motion": {
                "clip": "swing",
                "collision": {"property": "open", "open_from": 7},
                "event": "block",
                "open_sound": "minecraft:block.iron_trapdoor.open",
                "close_sound": "minecraft:block.iron_trapdoor.close",
            }
        },
    )


def workshop(namespace="workshop"):
    import copy

    pack = chocolate(namespace, extended=True)
    for sample in (parlour(namespace), drawers(namespace)):
        pack.document["textures"].update(sample.document["textures"])
        pack.document["blocks"].update(sample.document["blocks"])
    moving = copy.deepcopy(pack.document["blocks"]["velvet_chair"])
    for c in moving["model"]:
        c["bone"] = "seat"
    moving.update(
        names={"en_us": "Rocking Chair", "zh_cn": "回弹座椅"},
        bones={"seat": {"pivot": [8, 0, 1]}},
        clips={"rise": {"length": 4, "tracks": {"seat": [[0, 0, 0, 0, 0, 0, 0], [4, 0, 0, -1, -3, 0, 0]]}}},
        components={"seat": {"exit_motion": "main"}, "motion": {"clip": "rise", "trigger": "exit"}},
    )
    pack.block("rocking_chair", **moving)
    pack.document["name"] = "Cocoa Parlour · 可可会客厅"
    return pack
