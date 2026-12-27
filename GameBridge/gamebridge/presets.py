"""New world settings. Existing saves are always authoritative on reopen."""

from .plans import load_document

LAB_RULES = {
    "doDaylightCycle": False,
    "doWeatherCycle": False,
    "doMobSpawning": False,
    "naturalRegeneration": False,
    "doFireTick": False,
    "doInsomnia": False,
    "randomTickSpeed": 0,
    "spawnChunkRadius": 1,
}
PRESETS = ("laboratory", "survival", "benchmark")


def resolve(preset=None, overrides=None):
    if overrides is None:
        overrides = {}
    if not isinstance(overrides, dict):
        raise TypeError("World configuration must be a mapping")
    name = str(preset or overrides.get("preset", "laboratory")).lower()
    if name not in PRESETS:
        raise ValueError(f"Unknown world preset {name}")
    natural = name == "survival"
    cfg = {
        "preset": name,
        "generateStructures": natural,
        "bonusChest": False,
        "gameMode": "survival" if natural else "spectator",
        "difficulty": "normal",
        "allowCommands": not natural,
        "frozen": True,
        "arena": "none" if natural else ("flat" if name == "benchmark" else "reef"),
        "rules": {},
    }
    unknown = set(overrides) - cfg.keys()
    if unknown:
        raise ValueError(f"Unknown world settings {sorted(unknown)}")
    cfg.update(overrides, preset=name)
    for field in ("generateStructures", "bonusChest", "allowCommands", "frozen"):
        if type(cfg[field]) is not bool:
            raise ValueError(field + " must be boolean")
    for key, choices in [
        ("gameMode", ("survival", "creative", "adventure", "spectator")),
        ("difficulty", ("peaceful", "easy", "normal", "hard")),
        ("arena", ("none", "reef", "flat")),
    ]:
        if cfg[key] not in choices:
            raise ValueError(f"Invalid {key}")
    if not isinstance(cfg["rules"], dict):
        raise TypeError("rules must map Minecraft rule names to booleans or integers")
    for key, v in cfg["rules"].items():
        if (
            not isinstance(key, str)
            or not key.isidentifier()
            or type(v) not in (int, bool)
        ):
            raise ValueError(f"Invalid gamerule {key}")
        if type(v) is int and not 0 <= v < 2**31:
            raise ValueError("Invalid gamerule value")
        if key == "spawnChunkRadius" and (type(v) is not int or v > 32):
            raise ValueError("spawnChunkRadius must be 0..32")
    cfg["rules"] = {**({} if natural else LAB_RULES), **cfg["rules"]}
    return cfg


def from_args(args, fields):
    if args.reopen:
        if (
            args.config
            or args.preset
            or args.rule
            or args.generate_structures is not None
        ):
            raise ValueError(
                "Reopen preserves saved settings. Use a fresh instance for new world options."
            )
        return None
    cfg = load_document(args.config) if args.config else {}
    if not isinstance(cfg, dict) or not isinstance(cfg.get("rules", {}), dict):
        raise TypeError("Expected world config mapping and rules mapping")
    cfg.setdefault("rules", {}).update(fields(args.rule))
    if args.generate_structures is not None:
        cfg["generateStructures"] = args.generate_structures
    return resolve(args.preset, cfg)
