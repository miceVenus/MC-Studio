# BattleStudio

[返回 MC Studio](../README.md) · [统一 Agent 接入](../docs/agents.md)

已安装整套工具时，可在 MC Studio 根目录运行 `mcstudio battle check`。下文的单模块安装步骤可跳过，`.\.venv\Scripts\python` 可换成已激活环境里的 `python`。

为 Minecraft Java 1.21.1 / NeoForge 21.1.268 编写可重复的战斗场景。用 JSON 组织实验场用例，用 YAML 测试现有维度，再从记录里追踪伤害结算、动作时序与命中结果。

[真实副本与跨维度测试](DUNGEON.md) · [伤害分析与战前分支](DAMAGE.md) · [跳跃和掩体对照](scenarios/arrow_dodge.yaml)

## 单独使用

离线检查、伤害分析和报告复核可独立运行。需要 Python 3.11 或更高版本。在`BattleStudio/` 目录执行以下命令。

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -e .
.\.venv\Scripts\python -m battlestudio check scenarios/arrow_dodge.yaml
.\.venv\Scripts\python -m battlestudio check scenarios/crystal_crab.json
```

有实验结果时，可用 `python -m battlestudio damage inspect <事件文件或实验目录>` 查看每次攻击的记录。用 `report <运行目录>` 重新生成本地 HTML。命令输出 JSON，构建进度走标准错误。

## 在游戏里测试

下文把各仓库的共同父目录称为 `game`。将 GameBridge 与 BattleStudio 平级放置，保留仓库名。启动游戏需要 Windows x64、JDK 21 以及已安装的 Minecraft 和 NeoForge。进入父目录，先运行原版箭矢场景。

```powershell
python GameBridge setup --tools
python GameBridge doctor
python BattleStudio demo BattleStudio/scenarios/arrow_dodge.yaml --online
```

测试水晶螃蟹时，再将 EntityStudio 放到同一层。首次构建可用 `--online` 下载构建依赖，缓存齐全时默认离线构建。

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
| VFXStudio | 设计战斗特效与时间轴，衔接骨骼挂点和技能事件 |
| WorldStudio | 设计地形和世界生成规则，检查场景空间 |

各工具分别维护。BlockStudio、VFXStudio 和 WorldStudio 也计划开源，当前仓库不包含它们的源码或运行包。

## 参与与许可

[贡献指南](CONTRIBUTING.md) · [安全问题](SECURITY.md) · [MIT 许可证](LICENSE) · [第三方说明](THIRD_PARTY_NOTICES.md)

本项目是独立开发的 Minecraft 社区工具，与 Mojang 或 Microsoft 无官方关联。
