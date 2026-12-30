"""Write local, self-contained views of measured data only."""

import json
from pathlib import Path


def ticks(values):
    return "、".join(map(str, values)) or "无"


def publish(dest, doc):
    cases = doc["cases"]
    table = [
        "| 场次 | 施法 ID | 起始世界刻 | 有效期接触刻数 | 中心视线受阻刻数 | 尝试刻 | 扣血刻 | 生命变化 |",
        "|---|---|---:|---:|---:|---|---|---|",
    ]
    data = {}
    for c in cases:
        name = c["scene"]
        who = c["instance"]
        table.append(
            f"| [{name}]({name}/evidence.json) | {who['cast']} | {who['startGameTime']} | "
            f"{len(c['contacts'])} | {len(c['occluded'])} | {ticks(c['attempts'])} | "
            f"{ticks(c['damageTicks'])} | {c['hpStart']:g} → {c['hpEnd']:g} |"
        )
        frames = [json.loads(row) for row in (dest / name / "frames.jsonl").read_text("utf-8").splitlines()]
        data[name] = dict(
            cast=who["cast"],
            passed=c["passed"],
            insert=c["insertion"],
            frames=[
                [
                    f[k]
                    for k in (
                        "gameTime",
                        "seq",
                        "actorFeet",
                        "feet",
                        "eye",
                        "box",
                        "slotMask",
                        "laser",
                        "attackId",
                        "hpBefore",
                        "hpAfter",
                        "iframeTicks",
                    )
                ]
                for f in frames
            ],
        )
    t4 = next(c for c in cases if c["scene"] == "T4")
    insert = t4["insertion"]
    delta = max(s["endpointDelta"] for c in cases for s in c["observations"])
    lines = [
        "# 03 BattleStudio → 05 WorldStudio · 折光",
        "",
        "[逐刻看回放](index.html) · [机器可读索引](index.json) · [运行环境](environment.json) · [SHA-256](checksums.json)",
        "",
        "**原版隔离实测** · Minecraft 1.21.1，NeoForge 21.1.268，种子 771，主世界，日内 6000 刻，晴。按 `world-arena-05/cover/0` 原坐标放置。"
        "生存玩家实际受伤。固定绵羊提供位置、朝向和原版 mob 伤害源，锁定射线由 03 测试插件计算，"
        "服务端实际执行碰撞查询和每次 2 点的伤害请求。受控位移使用瞬移，临时抗击退，关闭自然回血。"
        "未加载业务 Mod。正式 Boss AI、口器骨骼、客户端光束可见性、真实步速及业务伤害均未验证。",
        "",
        "## 六次独立施法",
        "",
        *table,
        "",
        "各场独立计时，场景刻等于技能刻，世界刻等于起始世界刻加技能刻。按 `dimension + actor + cast + startGameTime` 配对，"
        "伤害还要匹配 `traceId + targetUUID + attackId` 及前后事件序号。跨场次的 attackId 可重复。其他采集若使用不同施法 ID，仅作同条件对照。",
        "",
        "第 13 刻锁定，第 74 刻进入预警时段，96～118 刻允许命中，第 109 刻重置一次资格。"
        "第 13～151 刻持续做诊断射线，锁定前 laser 为空。预警和余辉是服务端计划时段。"
        "T2 在第 14 刻向 +X 移 4 格。T5 两场都在第 97 刻离开，before 在 108 刻回线，after 在 110 刻回线。",
        "",
        "## 遮挡和同刻顺序",
        "",
        f"T4 第 85 刻是世界刻 {insert['gameTime']}。"
        f"写墙前 seq {insert['beforeSeq']}，写墙后 seq {insert['afterSeq']}。"
        "下表的数值取自两次实际查询。",
        "",
        "| 时刻 | 首块 XYZ | 截断端点 XYZ | 长度（格） | 在瞄准点前 |",
        "|---|---|---|---:|---|",
    ]
    for key, label in [("before", "插入前"), ("after", "插入后")]:
        r = insert[key]
        endpoint = [round(v, 8) for v in r["endpoint"]]
        lines.append(f"| {label} | {r['block']} | {endpoint} | {r['distance']:.9f} | {r['beforeAim']} |")
    lines += [
        "",
        "[同刻前后及相邻刻](T4/insert-window.json) · [区块时序复核](T4/timing.json) · [逐刻槽格复核](T4/arena-comparison.json)",
        "",
        "第 84 刻为空槽，第 85、86 刻均为 12 格石头。T4 的 85、86、96 刻读回保持 dynamic 原布局修订，"
        "核对时将真实方块和射线与 wall 基线比较。直接与空槽初态比较会出现 12 个预期差异。"
        "第 85 刻发生在伤害期前，未在这一刻发起伤害。",
        "",
        f"共 {sum(c['samples'] for c in cases)} 个逐刻样本、{sum(c['serverRays'] for c in cases)} 个锁定后诊断样本，另有两条同刻探针。"
        f"共 {sum(len(c['observations']) for c in cases)} 份冻结快照，每份覆盖 12 个区块、10,868 格。"
        f"独立探针与战斗射线的最大端点差为 {delta:.4g} 格。"
        f"本次校准结论为{'通过' if doc['passed'] else '存在差异，请查 evidence.json'}。",
        "",
        "## 数据入口",
        "",
        "- 每场的 `frames.jsonl` 保留原始世界坐标、姿态和血量。射线 `blocked` 表示碰到了方块，包括玩家后方地板。"
        "`beforeAim` 标记瞄准点前的截断，`clear` 是出射点至当刻玩家包围盒中心的视线。"
        "`contact` 使用膨胀 0.84 格的玩家碰撞箱。`eligible` 只表示处于伤害窗口且尚未消耗资格。"
        "`attempt` 还要求接触和视线通过。`accepted` 为原版返回值，`hpLost` 来自实际生命变化。",
        "- `events.jsonl` 是 GameBridge 原始追踪，`attacks.json` 保留攻击流程各阶段，空数组表示本次无攻击。"
        "`cast.json` 与 `end.json` 保留施法身份，`placement.json`、`reset.json` 是放置和恢复回执。",
        "- `<场次>/<技能刻>/readback/index.json` 和同目录 tiles 可直接交给 WorldStudio。每场都有第 96 刻，T4 另有 84、85、86。"
        "`evidence.json` 提供每次快照的比较基准、偏差和原始读回路径。",
        "- `arena-readback.json` 按 blockstudio.arena-readback/1 记录全程，配套使用对应 cover/0 子目录的已平移 cover.json。"
        "T4 的 `timing.json` 来自独立的 WorldProbe 冻结快照。",
        "",
    ]
    controls = [c for c in cases if "gameBridgeControl" in c]
    if controls:
        lines += [
            "## 06 GameBridge 独立对照",
            "",
            "下列施法各自保留 06 的身份和时钟。只比较相同场地、相同技能刻的结果。T2 和 T5 使用 03 的受控位移，未跨场拼接。",
            "",
            "| 场次 | 06 施法 ID | 共同射线刻数 | 最大端点差（格） | 扣血刻 | 对照 |",
            "|---|---|---:|---:|---|---|",
        ]
        for c in controls:
            ref = c["gameBridgeControl"]
            lines.append(
                f"| {c['scene']} | {ref['instance']['cast']} | {ref['commonRays']} | {ref['maxEndpointDelta']:.4g} | "
                f"{ticks(ref['damageTicks'])} | {'一致' if ref['passed'] else '有差异'} |"
            )
        lines += [
            "",
            "06 的 `take.sample.hp` 在伤害前读取，事件在射线后写出。同刻结算看 `take.ray.hpBefore/hpAfter` "
            "和相应的攻击事件。T1 的两次原始序号与生命值见 [gameBridgeControl.attacks](T1/evidence.json)。",
            "",
        ]
    (dest / "HANDOFF.md").write_text("\n".join(lines), encoding="utf-8")
    template = Path(__file__).with_name("timeline.html").read_text("utf-8")
    payload = json.dumps(data, separators=(",", ":"), allow_nan=False).replace("<", "\\u003c")
    (dest / "index.html").write_text(template.replace("/*RECORDS*/null", payload), encoding="utf-8")
