"""Compare combat strategies without treating a passed scenario as a kill."""

from __future__ import annotations

import copy
import html
from collections import Counter
from pathlib import Path
from statistics import mean

from . import combat
from .spec import require


def variants(plan, styles, melee_slot=None, bow_slot=None):
    agents = combat.bots(plan)
    if not styles:
        require(not (melee_slot or bow_slot), "Use --styles with slot overrides")
        return [plan]
    require(len(agents) == 1, "--styles expects one bot step per plan")
    require(len(set(styles)) == len(styles), "Duplicate style")
    result = []
    for style in styles:
        candidate = copy.deepcopy(plan)
        bot = combat.bots(candidate)[0]
        bot["style"] = style
        if "name" in bot:
            bot["name"] = style
        slot = bow_slot if style in ("archer", "cover_archer") else melee_slot
        if slot:
            bot.setdefault("combat", {})["weapon_slot"] = slot
        # Explicit settings stay in force. Reject incompatible combinations in preflight.
        result.append(combat.validate_plan(candidate))
    return result


def seeded(plan, seed):
    if seed is None:
        return plan
    result = copy.deepcopy(plan)
    agents = combat.bots(result)
    require(agents, "--seed-base needs a bot step")
    for bot in agents:
        bot["seed"] = seed
    return combat.validate_plan(result)


def collect(row, attacks):
    fights = row["experiment"].get("fights", [])
    if len(fights) != 1 or "config" not in fights[0]:
        return
    fight = fights[0]
    row["outcome"] = fight.get("outcome")
    row["fightTicks"] = fight.get("ticks")
    row["foodConsumed"] = fight.get("foodConsumed")
    row["seed"] = fight["config"]["seed"]
    start, end = fight.get("startSeq"), fight.get("endSeq")
    if start is None or end is None or not fight.get("trace"):
        return
    incoming = [
        hit
        for hit in attacks
        if hit["segment"] == fight["trace"] and start < hit["seq"] <= end and hit["target"] == "observer"
    ]
    row["observedCombatLoss"] = round(sum(hit["hpLost"] for hit in incoming if hit["hpLost"] is not None), 4)
    row["unresolvedHits"] = sum(hit["hpLost"] is None for hit in incoming)
    row["possibleNoDamage"] = (
        fight.get("outcome") == "win"
        and not row["observedCombatLoss"]
        and not row["unresolvedHits"]
        and fight["hp"] >= fight["initial"]["playerHp"]
    )


def comparable(row):
    fights = row.get("experiment", {}).get("fights", [])
    return (
        len(fights) == 1
        and fights[0].get("released") is True
        and row.get("outcome") in combat.OUTCOMES
        and row.get("baseline", {}).get("state") == "matched"
        and not row.get("error")
        and not row["experiment"].get("evidenceError")
        and (row.get("ok") or row.get("failedAssertionAfterFight"))
    )


def average(values):
    items = [v for v in values if v is not None]
    return round(mean(items), 3) if items else None


def summarize(i, rows, bot):
    data = {
        "strategy": i,
        "passed": sum(r["ok"] for r in rows),
        "total": len(rows),
        "matchedBaselines": sum(r.get("baseline", {}).get("state") == "matched" for r in rows),
    }
    if not bot:
        return data
    valid = [r for r in rows if comparable(r)]
    counts = Counter(r["outcome"] for r in valid)
    wins = [r for r in valid if r["outcome"] == "win"]
    data.update(
        style=bot.get("style", "melee"),
        comparable=len(valid),
        excluded=len(rows) - len(valid),
        outcomes={k: counts[k] for k in combat.OUTCOMES},
        winRate=round(len(wins) / len(valid), 4) if valid else None,
        meanKillTicks=average(r["fightTicks"] for r in wins),
        meanObservedLoss=average(r.get("observedCombatLoss") for r in valid),
        meanFood=average(r["foodConsumed"] for r in valid),
        unresolvedHits=sum(r.get("unresolvedHits", 0) for r in valid),
        noObservedDamageWins=sum(bool(r.get("possibleNoDamage")) for r in wins),
        distinctSeeds=len({r["seed"] for r in valid}),
    )
    return data


def findings(result):
    notes = []
    styles = [s for s in result["summary"] if "style" in s]
    by_seed = {s["strategy"]: {} for s in styles}
    for row in result["runs"]:
        if comparable(row):
            by_seed[row["strategy"]][row["seed"]] = row["outcome"] == "win"
    for s in styles:
        if s["excluded"]:
            notes.append(
                f"策略 {s['strategy']} 有 {s['excluded']} 场未纳入胜率，请核对基线、执行错误与战斗结果。"
            )
        if s["noObservedDamageWins"] >= 2:
            notes.append(f"策略 {s['strategy']} 多次击杀且未观测到承伤，建议复核掩体、距离与伤害记录。")
        if s["comparable"] > 1 and s["distinctSeeds"] == 1:
            notes.append(f"策略 {s['strategy']} 重复使用同一个决策种子，结果仅用于复现。")
    for i, a in enumerate(styles):
        for b in styles[i + 1 :]:
            if result["strategies"][a["strategy"]] != result["strategies"][b["strategy"]]:
                continue
            left, right = by_seed[a["strategy"]], by_seed[b["strategy"]]
            shared = left.keys() & right.keys()
            if len(shared) < 3:
                continue
            difference = sum(left[k] - right[k] for k in shared) / len(shared)
            if abs(difference) >= 0.35:
                notes.append(
                    f"按 {len(shared)} 个共同种子配对，{a['style']} 与 {b['style']} 的样本胜率"
                    f"相差 {abs(difference) * 100:.1f} 个百分点，建议回看具体招式。"
                )
    return notes


def render(result, folder):
    def table(headers, rows):
        head = "".join(f"<th>{h}</th>" for h in headers)
        body = "".join(
            "<tr>"
            + "".join("<td>" + html.escape(str(v) if v is not None else "—") + "</td>" for v in row)
            + "</tr>"
            for row in rows
        )
        return f"<div><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>"

    strategies = []
    for s in result["summary"]:
        rate = s.get("winRate")
        outcomes = s.get("outcomes", {})
        strategies.append(
            [
                s["strategy"],
                s.get("style"),
                f"{s['passed']} / {s['total']}",
                s.get("comparable"),
                None if rate is None else f"{rate:.1%}",
                " / ".join(str(outcomes.get(k, "—")) for k in combat.OUTCOMES),
                s.get("meanKillTicks"),
                s.get("meanObservedLoss"),
                s.get("meanFood"),
                s.get("unresolvedHits"),
            ]
        )
    rows, links = [], []
    for i, r in enumerate(result["runs"]):
        ex = r.get("experiment", {})
        baseline = r.get("baseline", {})
        changed = ", ".join(d["path"] for d in baseline.get("differences", [])[:4])
        rows.append(
            [
                i + 1,
                r["strategy"],
                r.get("seed"),
                baseline.get("state", "—") + (" · " + changed if changed else ""),
                r.get("outcome"),
                r.get("fightTicks"),
                r.get("observedCombatLoss"),
                r.get("foodConsumed"),
                r.get("error") or ex.get("failure") or ex.get("evidenceError"),
            ]
        )
        if ex.get("report"):
            href = Path(ex["report"]).resolve().relative_to(folder.resolve()).as_posix()
            links.append(f'<a href="{html.escape(href, quote=True)}">第 {i + 1} 场</a>')
    summary = table(
        [
            "策略",
            "流派",
            "用例通过",
            "有效场次",
            "胜率",
            "胜 / 负 / 同归 / 超时",
            "击杀刻均值",
            "观测承伤均值",
            "食物均值",
            "未知扣血次数",
        ],
        strategies,
    )
    details = table(
        ["场次", "策略", "种子", "基线", "结果", "战斗刻", "观测承伤", "食物", "异常或断言"], rows
    )
    notes = "".join("<li>" + html.escape(t) + "</li>" for t in result["findings"])
    page = """<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>BattleStudio · 流派对照</title><style>
body{font:16px/1.65 system-ui;background:#101a26;color:#e4ecf7;max-width:1250px;padding:4vw;margin:auto}
h1,h2,a{color:#7ae9ce}p,small{color:#b5c4d6}div{overflow:auto}table{border-collapse:collapse;width:100%;text-align:left}
td,th{padding:12px;white-space:nowrap;border-bottom:1px solid #364958}th{background:#1e3044}a{margin-right:1em}
</style><body><small>BattleStudio · 快照对照实验</small>"""
    page += f"<h1>{html.escape(result['snapshot'])}</h1>{summary}"
    page += "<p>仅统计基线一致且结果有效的单场战斗。超时与同归于尽均计入分母。击杀时间只统计胜场。观测承伤仅累计已知扣血，未知次数单列。</p>"
    page += f"<ul>{notes}</ul><h2>逐场复核</h2>{details}<p>{' '.join(links)}</p></body></html>"
    (folder / "index.html").write_text(page, encoding="utf8")
