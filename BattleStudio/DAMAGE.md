# 单次攻击结算和对照试验

## 定位一击

新版 GameBridge 在录制 trace 时采集伤害。BattleStudio 的副本 YAML 会自动打开录制，生成的离线报告有“伤害结算”页。下面的路径和编号仅演示用法。在三个工具的父目录运行。

```powershell
python BattleStudio damage inspect BattleStudio/out/test-a
python BattleStudio damage inspect BattleStudio/out/test-a/events-1.jsonl --target guard --id 142 --out BattleStudio/out/hit-142.json
python BattleStudio damage diff BattleStudio/out/test-a BattleStudio/out/test-b --id 142 --other-id 139 --expect impalingCondition=true --expect hpLost=20.5
```

输入支持单个 GameBridge JSONL、YAML 实验目录、原有 JSON 测试的用例目录或运行目录。读取 YAML 实验目录时先检查已有证据清单。可用 `--target`、`--attacker`、`--segment` 和 `--id` 筛选。攻击编号在每段 trace 内有效，区别于全局事件序号 seq。对照要求两侧各命中一次，检查的是后一组。重复使用 `--expect 字段=JSON` 可断言多项，包括 `reductions.armor=0`。旧日志只使用独立 damage 行，不能仅凭同刻和实体名配对。MCP 的 `battle_damage` 可按 run、segment、attackId、target 查询本地记录。

| 字段 | 来源 |
| --- | --- |
| base、afterEnchant、enchantEffects | 实际进入和离开 EnchantmentHelper.modifyDamage 的值、单项附魔的等级、前后数值和伤害条件求值 |
| entry、direct、weapon | LivingEntity.hurt 入口、直接伤害实体和伤害来源所用物品。投掷三叉戟优先读取附魔计算时的投掷物副本 |
| changes、cancelled、shield | 附魔后到入站的差值、入站和 Pre 事件期间的数值变化、取消与盾牌结果 |
| iframeTicks、previousHit、bypassCooldown | 入口无敌帧、上次伤害及绕过标记。提前返回的具体原因可能只能推测 |
| armor、effects、reductions | 目标护甲、状态与 NeoForge 实际记录的护甲、效果、保护附魔、吸收和无敌帧等减免 |
| final、hpLost、netLost | Post 结算值、Pre 到 Post 的实际生命损失、整次 hurt 调用前后净变化 |

投掷三叉戟穿刺 V 的案例，先看 `impalingCondition` 的真实求值，再核对 `inWater` 和 `sensitiveToImpaling`。在水中与匹配实体类型标签是两个不同的观测。数据包可以替换附魔条件。仅检查标签无法证明通过了哪条自定义条件。

`base` 表示附魔阶段的输入。暴击、蓄力、护盾、复活和嵌套伤害都可能影响后续差值。不会为了诊断重跑有随机性或副作用的附魔。缺失的数据会保留 null 和 unknown 列表。完全绕过这些入口的 Mod、取消于更早阶段的攻击或直接写生命值可能没有记录。不能凭事件前后的差异归因给某个 Mod。采集范围为当前维度已登记的实体、观察者及观察者或实验锚点周围 32 格内的生物。

## 从同一战前存档反复运行

先按 世界分支指南（相邻仓库 `GameBridge/WORLDS.md`） 创建 `before_giant`。策略文件使用 GameBridge YAML，建议写入明确的胜负断言，并避免不必要的传送和场地重置。

```powershell
python BattleStudio trials before_giant melee.yaml ranged.yaml --repeat 3 --plan
python BattleStudio trials before_giant melee.yaml ranged.yaml --repeat 3 --out BattleStudio/out/giant-comparison
```

每次从原快照创建新的运行目录，依次启动、检查基线、跑用例、保存报告并关服。初始状态有差异时检查 `trials.json` 中的 baseline。离线快照没有实机检查点，会显示 unknown。统计的 passed 是用例通过次数，只有用例明确断言获胜时才具有胜场含义。observedPlayerLoss 仅累计已观察到的扣血。分支数据保留在 GameBridge 本地目录，请按存档大小预留磁盘空间。
