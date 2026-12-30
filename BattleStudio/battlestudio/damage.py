"""Join only explicitly correlated damage events. No same-tick guesses."""

from __future__ import annotations

import json
from pathlib import Path

STAGES = (
    "attack.begin",
    "incoming",
    "shield",
    "damage.pre",
    "damage.pre_final",
    "damage",
    "attack.end",
    "death",
)
IMPALING = "minecraft:impaling"


def delta(a, b):
    if a is None or b is None:
        return None
    return round(b - a, 6)


def explain(rows, segment):
    first = rows[0]
    events = {r["event"]: r["data"] for r in rows}
    start = events.get("attack.begin", {})
    end = events.get("attack.end", {})
    damage = events.get("damage", {})
    incoming = events.get("incoming", {})
    enchant = start.get("enchantment") or {}
    effects = enchant.get("effects", [])
    checks = [
        v for e in effects if e["id"] == IMPALING for v in e.get("conditions", [])
    ]
    weapon = start.get("weapon") or {}
    impaling = weapon.get("enchantments", {}).get(IMPALING)
    notes = []
    if checks and not any(checks):
        notes.append("穿刺附魔条件未通过")
        if start.get("inWater") and start.get("sensitiveToImpaling") is False:
            notes.append(
                "目标在水中，但未匹配 minecraft:sensitive_to_impaling 实体类型标签"
            )
    if not checks and impaling:
        notes.append("未捕获穿刺条件求值，无法确定是否通过")
    entry = start.get("amount", incoming.get("amount", damage.get("original")))
    cooldown = (
        start.get("invulnerableTicks", 0) > 10 and start.get("bypassCooldown") is False
    )
    cancelled = incoming.get("cancelled")
    if cancelled:
        notes.append("入站伤害事件被取消")
    if cooldown and not damage and end.get("accepted") is False and not cancelled:
        notes.append("可能被无敌帧拦截，触发原因未直接观测")
    pre = events.get("damage.pre", {}).get("amount")
    late = events.get("damage.pre_final", {}).get("amount")
    changes = {
        "afterEnchantToEntry": delta(enchant.get("after"), entry),
        "incoming": delta(incoming.get("amount"), incoming.get("modified")),
        "pre": delta(pre, late),
    }
    if any(changes.values()):
        notes.append("结算阶段检测到数值变化，具体修改来源未知")
    if not end or not start:
        notes.append("缺少完整的 hurt 入口或返回记录，仅展示已观测阶段")
    # The post-damage event precedes possible resurrection and nested attacks.
    result = {
        "segment": segment,
        "attackId": first["data"].get("attackId"),
        "seq": first["seq"],
        "tick": first["tick"],
        "dimension": first.get("dimension"),
        "target": first.get("actor"),
        "targetUUID": first.get("uuid"),
        "targetType": start.get("targetType"),
        "targetName": start.get("targetName"),
        "attacker": start.get("source", damage.get("source", incoming.get("source"))),
        "attackerType": start.get("attackerType"),
        "attackerUUID": start.get("sourceUUID", damage.get("sourceUUID")),
        "source": start.get("kind", damage.get("kind")),
        "direct": start.get("direct"),
        "weapon": weapon.get("id"),
        "enchants": weapon.get("enchantments"),
        "base": enchant.get("base"),
        "afterEnchant": enchant.get("after"),
        "enchantEffects": effects,
        "impalingLevel": impaling,
        "impalingCondition": any(checks) if checks else None,
        "sensitiveToImpaling": start.get("sensitiveToImpaling"),
        "inWater": start.get("inWater"),
        "entry": entry,
        "armor": start.get("armor"),
        "effects": start.get("effects"),
        "bypassArmor": start.get("bypassArmor"),
        "iframeTicks": start.get("invulnerableTicks"),
        "previousHit": start.get("lastHurt"),
        "bypassCooldown": start.get("bypassCooldown"),
        "blocking": start.get("blocking"),
        "shield": events.get("shield"),
        "blocked": damage.get("blocked"),
        "reductions": damage.get("reductions"),
        "beforeAbsorption": start.get("absorption"),
        "afterAbsorption": end.get("absorption"),
        "changes": changes,
        "modifierSource": None,
        "cancelled": cancelled,
        "accepted": end.get("accepted"),
        "pre": pre,
        "latePre": late,
        "final": damage.get("amount"),
        "hpBefore": damage.get("hpBefore", start.get("hp")),
        "hpAfter": damage.get("hp", end.get("hp")),
        "hpLost": damage.get("lost"),
        "netLost": end.get("netLost"),
        "alive": end.get("alive"),
        "notes": notes,
        "stages": [{"seq": r["seq"], "event": r["event"]} for r in rows],
    }
    result["unknown"] = [k for k, v in result.items() if v is None]
    return result


def analyze(rows, segment=1):
    groups = {}
    for row in rows:
        if row.get("event") not in STAGES:
            continue
        attack = row["data"].get("attackId")
        if attack is None:
            if row["event"] != "damage":
                continue
            attack = ("legacy", row["seq"])
        key = (row.get("session"), row.get("traceId"), row.get("uuid"), attack)
        groups.setdefault(key, []).append(row)
    return [explain(events, segment) for events in groups.values()]


def load(path):
    if path.is_dir() and (path / "environment.json").is_file():
        from .barrage_run import is_run
        from .spec import load as read

        if is_run(path):
            bundle = read(path / "replay/manifest.json")
            if all(item["synthetic"] for item in bundle.get("captures", [])):
                return []
            return analyze(bundle.get("events") or [])
    if path.is_file():
        files = [path]
    elif (path / "hashes.json").exists() and (path / "plan.json").exists():
        from .dungeon import evidence

        files = [path / f for f in evidence(path)[1]["traces"]]
    else:
        files = sorted(path.rglob("events.jsonl"))
    if not files:
        raise ValueError("Expected a trace JSONL, case or run directory")
    reports = []
    for i, f in enumerate(files, 1):
        with f.open(encoding="utf-8-sig") as stream:
            for hit in analyze((json.loads(line) for line in stream), i):
                hit["file"] = str(f)
                reports.append(hit)
    return reports


def register(commands):
    p = commands.add_parser(
        "damage", help="Inspect measured hit stages, compare traces and assert values"
    )
    sub = p.add_subparsers(dest="mode", required=True)
    for mode in ("inspect", "diff"):
        c = sub.add_parser(mode)
        c.add_argument("trace", type=Path)
        if mode == "diff":
            c.add_argument("other", type=Path)
            c.add_argument("--other-id", type=int)
        c.add_argument("--id", type=int)
        c.add_argument("--target")
        c.add_argument("--attacker")
        c.add_argument("--segment", type=int)
        c.add_argument("--expect", action="append", default=[], metavar="FIELD=JSON")
        c.add_argument("--out", type=Path)


def run(args):
    def select(path, num):
        hits = [
            h
            for h in load(path)
            if (
                args.target is None
                or args.target in (h["target"], h["targetUUID"], h["targetType"])
            )
            and (
                not args.attacker or args.attacker in (h["attacker"], h["attackerUUID"])
            )
            and (num is None or num == h["attackId"])
            and (not args.segment or args.segment == h["segment"])
        ]
        if not hits:
            raise ValueError("No matching attacks")
        return hits

    hits = select(args.trace, args.id)
    result = {"ok": True, "attacks": hits, "checks": []}
    if args.mode == "diff":
        other = select(
            args.other, args.other_id if args.other_id is not None else args.id
        )
        if len(hits) != 1 or len(other) != 1:
            raise ValueError(
                "Select one attack per trace with --id, --other-id, --segment or --target"
            )
        a, b = hits[0], other[0]
        result["differences"] = {
            k: {"before": a[k], "after": b[k]}
            for k in a
            if a[k] != b[k] and k not in ("file", "stages", "unknown")
        }
        result["after"] = b
        hits = other
    for clause in args.expect:
        path, sep, value = clause.partition("=")
        if not sep:
            raise ValueError("Expected FIELD=JSON")
        expected = json.loads(value)
        for hit in hits:
            got = hit
            for key in path.split("."):
                got = got[key]
            ok = got == expected and isinstance(got, bool) == isinstance(expected, bool)
            result["ok"] &= ok
            result["checks"].append(
                {
                    "segment": hit["segment"],
                    "id": hit["attackId"],
                    "field": path,
                    "expected": expected,
                    "actual": got,
                    "ok": ok,
                }
            )
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("x", encoding="utf8") as f:
            json.dump(result, f, ensure_ascii=False, indent=2, allow_nan=False)
    return result
