"""BattleStudio's bounded combat step, using the existing GameBridge IMC transport."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

from ._protocol.plans import LABEL, field, need, validate

STYLES = ("melee", "shield", "archer", "dodge_melee", "cover_archer")
LEVELS = {"beginner": (12, 12, 0.40), "normal": (7, 5, 0.15), "expert": (3, 2, 0.05)}
OUTCOMES = ("win", "loss", "mutual", "timeout")
END = "battlestudio.end"
RUNTIME = Path(__file__).resolve().parents[1] / "runtime"


def build(online=False):
    from .runner import toolkit

    toolkit()
    from gamebridge import launcher

    jdk = launcher.jdk()
    env = dict(os.environ, JAVA_HOME=str(jdk), PATH=str(jdk / "bin") + os.pathsep + os.environ["PATH"])
    cache = launcher.local_tool("gradleHome")
    if cache:
        env.setdefault("GRADLE_USER_HOME", str(cache))
    wrapper = launcher.root() / ("gradlew.bat" if os.name == "nt" else "gradlew")
    need(
        wrapper.is_file() and (RUNTIME / "build.gradle").is_file(),
        "Build CombatBot from an MC-Studio source checkout",
    )
    cmd = [str(wrapper), "-p", str(RUNTIME), "--console=plain", "build"]
    if not online:
        cmd.append("--offline")
    subprocess.run(cmd, cwd=RUNTIME, env=env, stdout=sys.stderr, check=True)
    return launcher.jar(RUNTIME)


def _fields(row, names, path):
    need(isinstance(row, dict), f"{path} must be an object")
    unknown = set(row) - set(names.split())
    need(not unknown, f"{path}: unknown fields {sorted(unknown)}")


def _label(value, path):
    need(isinstance(value, str) and LABEL.fullmatch(value), f"Invalid {path}")
    return value


def _number(value, low, high, path, integer=True):
    need(
        type(value) in ((int,) if integer else (int, float)) and low <= value <= high,
        f"{path} must be {'an integer ' if integer else ''}in {low}..{high}",
    )
    return value


def configuration(bot):
    """Resolve a preset to a complete, versioned wire configuration. No scripts or expressions."""
    _fields(bot, "name target style level seed timeout combat defense survival warnings", "bot")
    target = _label(bot.get("target"), "bot.target")
    need(target != "observer", "Bot cannot attack the observer")
    style = bot.get("style", "melee")
    level = bot.get("level", "normal")
    need(style in STYLES, f"Expected style in {STYLES}")
    need(isinstance(level, str) and level in LEVELS, "Expected beginner, normal or expert")
    reaction, error, chance = LEVELS[level]
    ranged = style in ("archer", "cover_archer")
    combat, defense, survival = (bot.get(k, {}) for k in ("combat", "defense", "survival"))
    _fields(
        combat,
        "preferred_distance sprint_chase respect_attack_cooldown attack_interval aim_error weapon_slot",
        "combat",
    )
    _fields(
        defense,
        "shield dodge reaction_ticks dodge_ticks guard_ticks cooldown_ticks mistake_chance senses",
        "defense",
    )
    _fields(survival, "food_slot retreat_below eat_below seek_cover", "survival")
    dodge = defense.get("dodge", "strafe" if style == "dodge_melee" else "none")
    need(dodge in ("none", "strafe"), "defense.dodge must be strafe or none")
    senses = defense.get("senses", ["swing", "use", "projectile"])
    need(
        isinstance(senses, list) and all(s in ("swing", "use", "projectile") for s in senses),
        "Invalid defense.senses",
    )
    cfg = dict(
        version=1,
        style=style,
        level=level,
        name=_label(bot.get("name", style), "bot.name"),
        bow=ranged,
        strafe=dodge == "strafe",
        shield=defense.get("shield", style == "shield"),
        sprint_chase=combat.get("sprint_chase", True),
        respect_attack_cooldown=combat.get("respect_attack_cooldown", True),
        seek_cover=survival.get("seek_cover", style == "cover_archer"),
    )
    for k in ("shield", "sprint_chase", "respect_attack_cooldown", "seek_cover"):
        need(type(cfg[k]) is bool, f"{k} must be true or false")
    need(
        not (ranged and cfg["shield"]),
        "A bow uses the same button as a shield. Choose a melee style for blocking.",
    )
    for sense in ("swing", "use", "projectile"):
        cfg["sense_" + sense] = sense in senses
    for row, k, default, lo, hi in [
        (bot, "seed", 771, 0, 2147483647),
        (bot, "timeout", 1200, 1, 36000),
        (defense, "reaction_ticks", reaction, 0, 100),
        (defense, "dodge_ticks", 10, 1, 80),
        (defense, "guard_ticks", 18, 1, 120),
        (defense, "cooldown_ticks", 20, 1, 200),
        (combat, "attack_interval", 3, 1, 100),
    ]:
        cfg[k] = _number(row.get(k, default), lo, hi, k)
    for row, k, default, lo, hi in [
        (combat, "preferred_distance", 12 if ranged else 2.4, 0.5, 40 if ranged else 6),
        (combat, "aim_error", error, 0, 35),
        (defense, "mistake_chance", chance, 0, 1),
        (survival, "retreat_below", 0.35 if "food_slot" in survival else 0, 0, 1),
        (survival, "eat_below", 0.5 if "food_slot" in survival else 0, 0, 1),
    ]:
        cfg[k] = _number(row.get(k, default), lo, hi, k, False)
    for row, k in ((combat, "weapon_slot"), (survival, "food_slot")):
        cfg[k] = _number(row[k], 1, 9, k) if k in row else 0
    need(not cfg["eat_below"] or cfg["food_slot"], "eat_below requires food_slot")
    need(not cfg["food_slot"] or cfg["food_slot"] != cfg["weapon_slot"], "Weapon and food slots must differ")
    rules = bot.get("warnings", [])
    need(isinstance(rules, list) and len(rules) <= 12, "Expected up to 12 warning rules")
    for rule in rules:
        _fields(rule, "event actor where", "warnings")
        name = rule.get("event")
        need(
            isinstance(name, str)
            and re.fullmatch(r"[a-zA-Z0-9_.-]{1,80}", name)
            and not name.startswith(("battlestudio.", "client.battlestudio.")),
            "Invalid warning event",
        )
        _label(rule.get("actor", "target"), "warning actor")
        where = rule.get("where", {})
        need(
            isinstance(where, dict)
            and len(where) <= 16
            and all(
                isinstance(k, str) and k and len(k) <= 160 and type(v) in (str, int, bool, float)
                for k, v in where.items()
            ),
            "Warning filters require dotted paths and scalar values",
        )
    return cfg


def bots(plan):
    return [row["bot"] for row in plan["steps"] if "bot" in row]


def validate_plan(plan):
    if not isinstance(plan, dict) or not isinstance(plan.get("steps"), list):
        return validate(plan)
    steps = []
    for i, row in enumerate(plan["steps"]):
        if not isinstance(row, dict) or "bot" not in row:
            steps.append(row)
            continue
        need(len(row) == 1, f"steps[{i}] needs a single action")
        configuration(row["bot"])
        # Only the delegated steps go through the unmodified GameBridge schema.
        steps.append({"wait": 1})
    validate({**plan, "steps": steps})
    json.dumps(plan, allow_nan=False)
    return plan


def matches(rule, row, target_uuid):
    if row["event"] != rule["event"]:
        return False
    actor = rule.get("actor", "target")
    if actor == "target":
        if target_uuid not in (row.get("uuid"), row["data"].get("entityUUID")):
            return False
    elif actor != "any" and actor != row.get("actor"):
        return False
    try:
        return all(field(row, key) == value for key, value in rule.get("where", {}).items())
    except (KeyError, IndexError, TypeError, ValueError):
        return False


def fight(bridge, alias, bot, result):
    cfg = configuration(bot)
    rules = bot.get("warnings", [])
    stop_on = list(dict.fromkeys([END, *(r["event"] for r in rules)]))
    result.update(config=cfg, target=alias, released=False)

    def request(action, **kwargs):
        return bridge.call("plugin", plugin="battlestudio", action=action, **kwargs)

    bridge.call("input", action="clear")
    initial = request("start", target=alias, config=cfg)
    result.update(initial=initial, startSeq=(bridge.last_receipt or {}).get("seq"))
    try:
        remaining = cfg["timeout"]
        while remaining:
            step = bridge.step(remaining, continuous=True, until=stop_on)
            duration = step["ticks"]
            need(0 < duration <= remaining, "CombatBot clock did not advance")
            remaining -= duration
            event = step.get("match")
            if not event:
                break
            # GameBridge stops at the first matching event, but the rest of that
            # server tick is already recorded. A hit sound can precede the kill.
            events = [event]
            if event["event"] != END:
                after = event["seq"]
                page = bridge.call("events", after=after, limit=2048)
                need(page["droppedFromWindow"] <= after, "CombatBot event window overflow")
                events.extend(page["rows"])
            end = next((e for e in events if e["event"] == END), None)
            if end is not None:
                result["endSeq"] = end["seq"]
                break
            cue = next((e for e in events if any(matches(r, e, initial["uuid"]) for r in rules)), None)
            if cue and remaining:
                request("warn", signal=cue["event"])
    finally:
        try:
            result.update(request("stop"))
            result.setdefault("endSeq", (bridge.last_receipt or {}).get("seq"))
        finally:
            result["released"] = request("release", client=True)["released"]
    need(result["released"] and result.get("targetUUID") == initial["uuid"], "Bot cleanup or target mismatch")
    need(result.get("outcome") in OUTCOMES, "CombatBot: " + str(result.get("outcome")))
    need(result["ticks"] == cfg["timeout"] - remaining, "Server and CombatBot clocks disagree")
    return result


def execute(bridge, plan, folder):
    from gamebridge.experiment import Experiment

    class BattleExperiment(Experiment):
        def action(self, k, v):
            if k != "bot":
                return super().action(k, v)
            partial = self.report["steps"][-1]["result"] = {}
            return fight(self.b, self.target(v["target"]), v, partial)

    validate_plan(plan)
    capability = bridge.call("status").get("capabilities", {}).get("battlestudio", {})
    need(
        capability.get("server") and capability.get("client") and capability.get("version") == 1,
        "CombatBot missing. Use battle demo or start GameBridge with the BattleStudio bot JAR before creating the snapshot.",
    )
    return BattleExperiment(bridge, plan, Path(folder).resolve()).run()
