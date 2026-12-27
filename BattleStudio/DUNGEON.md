# 副本战斗测试

在 game 目录执行。BattleStudio 的 YAML 入口与 GameBridge 跨维度实验（相邻仓库 `GameBridge/EXPERIMENTS.md`） 使用同一解释器。原有 JSON 用例继续按原有实验场规则运行，保留逐刻录像、表现验证和时间轴报告。

## 先跑原版对照

~~~powershell
python BattleStudio check BattleStudio/scenarios/arrow_dodge.yaml
python BattleStudio demo BattleStudio/scenarios/arrow_dodge.yaml
~~~

demo 启动独立客户端，默认只装 GameBridge。可用 --mod 多次传入本地测试模组。完成后关服并输出报告路径。check 只检查脚本结构，rebuildsTerrain 提示是否显式重建场地。游戏注册项、目标距离和服务端行为由实机验证。

[箭矢用例](scenarios/arrow_dodge.yaml) 在下界显式建立测试场。每组从同一起点发射关闭重力的原版箭矢，伤害由服务端决定。

| 操作 | 可核查的证据 |
| --- | --- |
| 站立 | damage 事件来源为 arrow，生命值降低 |
| 提前跳跃 | 基准命中在第 8 刻，第 2 刻送出跳跃指令。client.input 确认真实玩家离地，箭越过玩家且无伤害事件 |
| 右键放方块 | 开火时投递真实右击，检查石块位置、物品数量、箭的 inGround 和玩家生命值 |

at 为服务端调度偏移，客户端按自身时钟执行。按键在同一客户端队列中串行处理，必须给长按留足完成时间。精确判定请检查 input.scheduled、client.input 和 damage 的实际记录。相同结论允许不同渲染帧和环境粒子次数。

## 使用已有实体和建筑

~~~powershell
python GameBridge build
python GameBridge --name shared start
python GameBridge --name shared dimension enter minecraft:the_nether
python GameBridge --name shared teleport 0.5 82 -17.5
python GameBridge --name shared reset style=flat
python GameBridge --name shared spawn id=fixture type=minecraft:cow pos=[0,0,2] ai=false
python BattleStudio run BattleStudio/scenarios/existing_cow.yaml --name shared
python GameBridge --name shared stop
~~~

上面 reset 与 spawn 两行仅用于准备一次性的原版样本。用真实副本时省略这两行，直接连接载入该副本的隔离实例，调整维度、落点和目标。run 执行 YAML 时没有隐式清场，结束后保留现场。不会自动恢复物品、角色或方块。

[已有生物用例](scenarios/existing_cow.yaml) 不创建牛。先在附近按类型找到唯一目标，再用 UUID 锁定。两个模拟 ServerPlayer 按脚本顺序在同一冻结游戏刻内交互，合计消耗一份小麦。parallel 检查该刻没有推进。此测试覆盖服务端处理，不覆盖多台真实客户端、网络延迟和各自的画面。

- cursor 记下当前事件序号，events 可按 since、event、actor、where 匹配。last.count 是完整匹配数，last.rows 默认返回前 16 条。reset 和 reload 会开启新记录段。
- 用 mark 保存前态，可断言同一 UUID、血量或其他字段。用 entity 加 saved 键列表查随从、阶段或持久化数据。击杀随从后，可检查 damage 的 source 或使用 Mod 发出的自定义事件验证攻击区消失。没有公开数据时，单次未受伤不能证明攻击区域已删除。
- reload 实际保存、退出、重新进入，再用实体查询确认数量和 UUID。已有脚本见 跨维度验收（相邻仓库 `GameBridge/examples/expedition.yaml`）。对任意第三方 Mod，只能断言它公开给游戏、存档或适配器的状态。

## Agent 入口

GameBridge MCP 的 studio_guide 会列出 JSON 与 YAML 用例。传文件短名给 battle_check 或 battle_run。用返回的 run 和 case=experiment 调用 battle_evidence，可取断言、截图清单和事件统计。battle_audit、battle_replay_check 和 battle_replay 也能处理此类结果。跨进程的 reload 请通过 CLI 执行。

## 报告、核验和复跑

将下面的 paths 替换成两次运行打印的 folder。使用 GameBridge experiment 获得的结果也能生成同一报告。

~~~powershell
python BattleStudio report paths/first
python BattleStudio audit paths/first
python BattleStudio replay-check paths/first --current BattleStudio/scenarios/arrow_dodge.yaml --name shared
python BattleStudio replay paths/first --name shared
python BattleStudio audit paths/first --compare paths/second
~~~

index.html 供离线浏览，支持按字段、实体和事件筛选，完整数据在 results.json 和各段 JSONL。多数环境音、粒子和重复观测只在统计与原始记录中出现。hashes.json 用于检查运行后文件是否改变，不是来源签名。audit 中 intact 表示证据完整，passed 表示实验通过。比较模式分别列出脚本、环境、断言结论以及事件计数变化。

复跑前核对完整性、脚本、模组 JAR 摘要、种子、加载器、音频及起点。首步明确指定绝对传送点时允许不同初始维度和原点。未指定 --name 的 replay-check 只做离线检查。replay 会重新执行脚本里的写操作，不会恢复存档快照。已有副本需准备同等初态。YAML 采集指定截图和事件，逐刻 MP4 仍使用 JSON 入口。
