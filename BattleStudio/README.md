# BattleStudio

[返回 MC Studio](../README.md) · [统一 Agent 接入](../docs/agents.md)

已安装整套工具时，可在 MC Studio 根目录运行 `mcstudio battle check`。下文的单模块安装步骤可跳过，`.\.venv\Scripts\python` 可换成已激活环境里的 `python`。

为 Minecraft Java 1.21.1 / NeoForge 21.1.268 编写可重复的战斗场景。用 JSON 组织实验场用例，用 YAML 测试现有维度，再从记录里追踪伤害结算、动作时序与命中结果。

[战斗机器人](#combatbot) · [流派对照](#trials) · [真实副本与跨维度测试](DUNGEON.md) · [伤害分析与战前分支](DAMAGE.md) · [跳跃和掩体对照](scenarios/arrow_dodge.yaml)

## CombatBot

把 `bot` 放进 BattleStudio 的 YAML 步骤中，就能让隔离客户端的生存玩家自行接战。机器人用游戏内按键移动、挥剑、拉弓、举盾、切换快捷栏和进食。伤害、弹药、碰撞和胜负由游戏结算。战斗中不会发装备、传送或写血量。示例的准备步骤会修改地形和装备，只在一次性实验场使用。

在 MC-Studio 源码根目录、已激活的 Python 环境中运行。实机需要 Windows x64、JDK 21 和已安装的 Minecraft 1.21.1 / NeoForge 21.1.268。首次构建用 `--online`，缓存齐全时可省略。

```powershell
mcstudio battle check BattleStudio/scenarios/bot_melee.yaml --expand
mcstudio battle demo BattleStudio/scenarios/bot_melee.yaml --online
```

`check` 离线展开配置。`demo` 遇到 `bot` 会自动构建并加载 [BattleStudio 测试插件](runtime/build.gradle)，结束后关闭客户端。已有构建可加 `--no-build`。普通场景不需要这个插件。使用 `mcstudio battle` 执行带机器人的计划，GameBridge 的原生实验解释器不认识 `bot`。

| 预设或动作 | 原版示例 | 实际行为 |
| --- | --- | --- |
| `melee` | [剑追尸壳](scenarios/bot_melee.yaml) | 追击、调整距离。准星命中目标且攻击冷却完成时点击 |
| `shield` | [剑盾反击](scenarios/bot_guard.yaml) | 副手持盾，接近时预防性举盾，收到预警后防御，结束后反击 |
| `archer` | [弓箭风筝](scenarios/bot_archer.yaml) | 主手弓，身上有箭。保持距离、横移、蓄力、粗略预判弹道 |
| `dodge_melee` | [听放箭声横移](scenarios/bot_warning.yaml) | 识别信号后延迟反应，向侧面移动再接战 |
| `cover_archer` | [石墙掩体](scenarios/bot_cover.yaml) | 受威胁时搜索附近掩体，脱离危险后尝试重新获得射击视线 |
| 任意流派 | [低血量进食](scenarios/bot_food.yaml) | 从预置快捷栏取食物，撤退、进食并切回武器 |

### 在已有副本接战

准备好玩家的装备并停在 Boss 附近。将下面的示例 ID 换成实际资源 ID。若同类目标有多个，用 `uuid` 或 `tag` 限定一个。目标锁定后不会自动改打另一只。无需 `arena` 或 `spawn`。

```yaml
dimension: minecraft:overworld
mode: survival
targets:
  boss: {type: minecraft:husk, range: 24}
steps:
  - bind: boss
  - bot:
      name: shield_warrior
      target: boss
      style: melee
      level: normal
      seed: 771
      timeout: 1200
      combat:
        weapon_slot: 1
        preferred_distance: 2.5
        sprint_chase: true
        respect_attack_cooldown: true
      defense:
        shield: true
        dodge: strafe
        reaction_ticks: 5
      survival:
        retreat_below: 0.35
        eat_below: 0.50
        food_slot: 3
        seek_cover: true
  - assert: {last.outcome: win, last.released: true}
```

- `timeout` 是服务端游戏刻上限，范围 1～36000。快捷栏从 1 数到 9。省略 `weapon_slot` 使用开战时选中的格子。食物和武器必须分槽。饱食时普通食物无法使用，实际吃完才增加 `foodConsumed`。血量阈值是当前生命占最大生命的比例。配置 `food_slot` 后默认撤退和进食阈值分别为 0.35 和 0.50。
- `combat.preferred_distance` 默认近战 2.4 格、弓箭 12 格。`attack_interval` 默认 3 刻，限定近战点击间隔。弓箭要蓄满 20 刻并获得视线。弓与举盾共用右键，弓箭预设不支持同时启用盾牌。
- `defense.senses` 默认包含 `[swing, use, projectile]`，分别观察目标挥手、使用物品和向玩家飞来的弹射物。设为 `[]` 可单独测试事件预警。盾牌预设还有近身预防动作。横移用 `dodge: strafe`，可设为 `none`。默认横移 `dodge_ticks: 10`、防御 `guard_ticks: 18`、反应后冷却 `cooldown_ticks: 20`。
- `level` 是可调的实验参数。初始值尚未经真人数据校准。相同的 `seed` 控制瞄准误差、反应失误和初始侧移方向，游戏随机性、客户端帧率及调度仍会影响实际战斗。

| 水平 | `defense.reaction_ticks` | `combat.aim_error` 每轴最大偏差 | `defense.mistake_chance` 忽略预警概率 |
| --- | ---: | ---: | ---: |
| `beginner` | 12 | 12° | 40% |
| `normal` | 7 | 5° | 15% |
| `expert` | 3 | 2° | 5% |

### 自定义预警

在 `bot` 内增加 `warnings`。默认按目标 UUID 过滤，`where` 对事件中的点路径做精确匹配。可使用目标公开的技能事件，也可以匹配 GameBridge 记录的声音或粒子。先从实测日志确认字段。

```yaml
warnings:
  - event: timeline
    where: {data.cue.action: warning}
  - event: sound
    actor: any
    where: {data.sound: minecraft:entity.skeleton.shoot}
```

`actor: any` 会接受其他实体产生的同名事件。事件预警通过 GameBridge 在命中事件时暂停步进，信号越频繁，实验耗时越长。建议优先使用内置感知。粒子可能被采样，未公开的施法状态无法可靠识别。即时伤害发生后观察到的挥手不保证来得及闪避。

掩体搜索最多探查同一高度约 5 格内的候选点，检查支撑、碰撞和躯干与眼部两条视线。只尝试直接可达的短路线。跨层寻路、长距离绕墙、穿墙技能和覆盖地面的范围攻击需要单独验证。掩体遮住视线也可能受伤。

<a id="trials"></a>
## 从同一快照比较流派

下面的示例建立独立实例，运行[战前准备](scenarios/bot_loadout.yaml)，再从同一快照分支执行[对照用例](scenarios/bot_trial.yaml)。首次使用请选择未占用的实例名和快照名。快照会保留模组版本，拍摄前就要装入测试插件。不会给历史快照注入新 JAR。

```powershell
mcstudio bridge build --online
$bot = mcstudio battle build-bot --online | ConvertFrom-Json
mcstudio bridge --name botlab start --mod $bot.jar
mcstudio battle run BattleStudio/scenarios/bot_loadout.yaml --name botlab
mcstudio bridge --name botlab snapshot create before_husk --no-reopen
$plan = "BattleStudio/scenarios/bot_trial.yaml"
mcstudio battle trials before_husk $plan --styles melee archer --melee-slot 1 --bow-slot 2 --plan
mcstudio battle trials before_husk $plan --styles melee shield archer dodge_melee cover_archer --melee-slot 1 --bow-slot 2 --repeat 3 --seed-base 120
```

`--plan` 校验快照和用例，不启动游戏。`--styles` 要求每份计划恰有一个 `bot` 步骤。它替换流派和指定的武器槽，保留显式参数。比较默认流派时省略自定义攻防设置。每次重复都启动独立的存档副本，同一轮使用相同的决策种子，下一轮递增。单策略最多重复 50 次，单次命令合计最多 100 场，请预留存档空间。

打开输出的 `index.html` 查看对照表、逐场结果和原始记录链接，机器可读数据在 `trials.json`。单场报告提供“战斗机器人”和“操作记录”页，可按动作、距离和信号筛选。演示场景的 `arena` 会清场，不要在已有副本中使用。

- `ok` 表示用例执行及断言结果。只有 `outcome: win` 计作击杀。`loss`、`mutual` 和 `timeout` 分别为阵亡、同归于尽和超时。只想统计胜负时保留 `last.released` 断言即可。
- 单场战斗的起始检查点一致且记录有效才计入胜率。事后胜负断言失败的真实败场仍进入分母。基线不同或未知、目标丢失、装备错误和控制中断分别列出。胜率为空表示没有可比较样本。击杀时长只统计胜场，承伤只累加战斗期间已观测的扣血。
- `guards`、`dodges` 和 `coverRuns` 记录决策，`blockingDecisions`、`coveredDecisions` 记录观测到举盾或遮挡的决策次数。是否实际挡住或避开攻击需结合“伤害结算”与事件时序判断。
- 两次以上击杀未观测到承伤时，报告会提示复核。来自同一计划的流派至少有 3 个共同决策种子、配对胜率相差至少 35 个百分点时也会提示。这些阈值用于筛查，不代表统计显著性。

## 单独使用

离线检查、伤害分析和报告复核可独立运行。需要 Python 3.11 或更高版本。在 `BattleStudio/` 目录执行以下命令。

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -e .
.\.venv\Scripts\python -m battlestudio check scenarios/arrow_dodge.yaml
.\.venv\Scripts\python -m battlestudio check scenarios/crystal_crab.json
```

有实验结果时，可用 `python -m battlestudio damage inspect <事件文件或实验目录>` 查看每次攻击的记录。用 `report <运行目录>` 重新生成本地 HTML。命令输出 JSON，构建进度走标准错误。

## 在游戏里测试

下文使用源码目录入口。在 MC-Studio 根目录执行以下命令，先运行原版箭矢场景。

```powershell
python GameBridge setup --tools
python GameBridge doctor
python BattleStudio demo BattleStudio/scenarios/arrow_dodge.yaml --online
```

水晶螃蟹演示会一并构建 EntityStudio。首次构建可用 `--online` 下载构建依赖，缓存齐全时默认离线构建。

```powershell
python BattleStudio demo BattleStudio/scenarios/crystal_crab.json --online
python BattleStudio demo BattleStudio/scenarios/handoff.json --no-build --record BT-A
```

`demo` 在测试结束后关闭客户端。`--only BT-C` 可选择用例，`--repeat 3` 可复跑 JSON 用例。`--record BT-A` 保存每刻实机画面并编码为 20 FPS 的无声 MP4，最多 600 刻。联合特效验证需要自行提供兼容的 VFXStudio 插件，用 `--mod <本地文件.jar>` 加载。缺少表现证据的用例会标明缺项。

## 持续运行与重放

选择已构建好的隔离环境。下例从 run 返回的报告路径获取实验目录，不需要预先下载报告。

```powershell
python GameBridge --name demo start --entities
$result = python BattleStudio run BattleStudio/scenarios/crystal_crab.json --name demo | ConvertFrom-Json
$bundle = Split-Path -Parent $result.report
python BattleStudio audit $bundle
python BattleStudio replay-check $bundle --name demo --current BattleStudio/scenarios/crystal_crab.json
python BattleStudio replay $bundle --name demo
python GameBridge --name demo stop
```

JSON 用例会重置实验场。YAML 通过显式的 `arena` 步骤控制场地重建。`replay-check` 用存档内的输入检查依赖，传 `--name` 还会核对种子、维度、分辨率、运行库与 Mod 摘要。`audit <原目录> --compare <重放目录>` 用于比较时序、施法、命中、血量和表现记录。

## 给 Agent 的场景约定

从 [handoff.json](scenarios/handoff.json) 复制用例并换 ID。离线 `check --expand` 可检查展开后的配置。[生成脚本](examples/handoff_suite.py) 从原有场景派生新样本，保持原用例不动。`battlestudio/1` 继续使用 `setup / timeline / ticks / frames / expect`。场地准备完成后开始计时。`timeline.at` 是用例刻，`where` 可按点路径匹配事件数据。`$result.stage.markers.guardian.at` 是平移后的标记位置，`{"$point":"$result.stage.markers.guardian.at","offset":[1,0,0]}` 可生成相对位置。所有依赖写相对路径。脚本不能执行命令或表达式。

| 可选 presentation 字段 | 行为 |
| --- | --- |
| `fullCast` | 对照运行时实际打包的动作表，检查事件顺序、原刻、实际刻、阶段、挂点和中断 |
| `serverToleranceTicks` | 服务端事件允许的模拟刻偏差，冻结用例为 0 |
| `positionToleranceBlocks` | 世界格位置容差，本例为 0.002 格。固定爆点比较触发快照，跟随效果比较首绘当帧的实际姿态 |
| `clientToleranceTicks` | 客户端游戏时钟偏差上限。未给时只报差值。毫秒延迟以同一 JVM 的单调时钟计 |
| `requireStop` | 检查结束时活动数和对应实例停止记录。时长应覆盖短效寿命 |
| `captureLimit` | 自动首绘截图最大帧数，多个事件同帧提交时可共用同一张原图 |
| `replay` | 用 `at / actor / cast / clip / cueId` 指定重发一条曾经派发过的表现消息，校验播放端去重 |
| `expectNoAttack` | 非战斗动作不得误播攻击特效 |
| `timing` | `frozen` 为冻结步进，`network` 用内置服务器连续运行。连续场景只在第 0 刻输入，自动抓取首绘画面，结束后才暂停。当前没有跨主机延迟测试 |

`ok` 保留旧命令退出语义，表示运行没有发现硬失败。联合验收读取 `verdict / allVerified / verified / unverified / combatPassed`。`partial` 一定有证据缺项，`observed` 表示自动观测完整，`passed` 是无需观测表现的基础用例，`failed` 为断言或执行失败。`audit.ok` 表示文件和依赖完整。画面审核独立于自动结论。

## 排查一场战斗

- `input.json` 和 `state.json` 存展开输入、放置回执、相机、初始和最终状态。`events.jsonl` 保留服务器时钟与客户端回调。`client.jsonl` 以序号合并回调与插件轮询。
- `evidence.json` 逐事件给出场次、UUID、cast、clip、cueId、观察者、接收与绘制延迟、世界变换和停止原因。`initial_packet_before_pose` 表示起手包先于姿态同步，只能对照触发快照。`draw-*.png` 是首绘原图，`t*.png` 是指定用例刻截图。报告可叠加判定体路径，原图不会被写入辅助线。
- `result.json` 给出检查和首个差异。缺少精确画面时仅标注最近截图。追踪失败也会尽力留下最后画面与日志。`replay/manifest.json` 包含实际模组与关联资源摘要，原始脚本与展开脚本都已归档。
- stdio MCP 用 `battle_check / battle_run / battle_evidence / battle_audit / battle_replay_check / battle_replay`。`battle_evidence` 读取 `BattleStudio/out/<run>`，可按 `case / actor / cast / clip / cueId` 筛选，传 `image=true` 读取唯一命中事件的首绘帧。
- 两种跨进程读档检查使用 `python BattleStudio restart-test --no-build` 和 `python BattleStudio restart-test --after-hit --no-build`。它们自行启动、存档、关闭并重新打开隔离世界。

## Studio 系列

| 工具 | 用途 |
| --- | --- |
| GameBridge | 控制隔离的游戏客户端，记录输入、世界状态与性能 |
| EntityStudio | 制作实体模型、贴图、动画、挂点和 Java 运行时 |
| BattleStudio | 执行战斗场景，分析伤害、回放与实验报告 |
| BlockStudio | 设计方块建筑，导出结构、坐标标记与分片 |
| PropStudio | 制作交互方块和机关，检查掩体开合时机 |
| VFXStudio | 设计战斗特效与时间轴，衔接骨骼挂点和技能事件 |
| WorldStudio | 设计地形和世界生成规则，检查场景空间 |

这些模块在 [MC Studio](../README.md) 中共同维护。

## 参与与许可

[贡献指南](CONTRIBUTING.md) · [安全问题](SECURITY.md) · [MIT 许可证](LICENSE) · [第三方说明](THIRD_PARTY_NOTICES.md)

本项目是独立开发的 Minecraft 社区工具，与 Mojang 或 Microsoft 无官方关联。
