# GameBridge

[返回 MC Studio](../README.md) · [统一 Agent 接入](../docs/agents.md)

已安装整套工具时，可在 MC Studio 根目录运行 `mcstudio bridge check GameBridge/examples/expedition.yaml`。下文的单模块安装步骤可跳过，`.\.venv\Scripts\python` 可换成已激活环境里的 `python`。

使用 Python、命令行或本地 stdio MCP 控制 Minecraft Java 1.21.1 / NeoForge 21.1.268 的隔离测试客户端。你可以让玩家进入指定维度、执行操作、在关键时刻截图，并保存带有游戏刻和实体标识的事件记录。

[生存建档和快照分支](WORLDS.md) · [实验脚本与真实输入](EXPERIMENTS.md) · [同屏性能基准](BENCHMARK.md)

[Tick 加速、事件停表和任务报告](TICKS.md) · [原版 YAML 样例](examples/sprint.yaml)

[固定机位 A/B、战斗取证和帧时对照](TAKES.md) · [原版取证计划](examples/take.yaml)

[WorldStudio 增量复拍与 BlockStudio 实走](REVIEW.md) · [离线协议检查](tests/test_world_review.py)

## L2 机关时间轴

用 [PropStudio](../PropStudio/README.md) 的 `--timeline` 或 `--lab` 构建启动隔离实例。`status.capabilities.<模组 ID>.propTimeline` 为 `1` 表示支持。每个模组只观察一个位置，默认关闭。下面以 `workshop` 为例，先开始观察，在游戏中操作抽屉，再停止并保存。

```sh
mcstudio bridge --name props prop-timeline start --plugin workshop --pos 0 0 0
mcstudio bridge --name props prop-timeline read --plugin workshop
mcstudio bridge --name props prop-timeline stop --plugin workshop -o trace.json
mcstudio bridge prop-timeline replay trace.json
```

`--pos` 以实验场为原点。实际地图用 `--world-pos -30 77 148` 传当前维度的绝对方块坐标。记录固定在开始时的维度和坐标，玩家离开依然有效。`read` 也可带 `-o`，既有文件受保护。重启前保存当前记录，重进后重新开始观察。历史存在进程内，保留最近 64 条，`dropped` 记录已淘汰数量。

MCP 调用 `lab_prop_timeline`，例如 `{"plugin":"workshop","action":"start","pos":[0,0,0]}`。绝对坐标用 `worldPos`。`{"plugin":"workshop","action":"stop","save":true}` 会在 `GameBridge/out/` 写入新文件并返回路径。Python 使用 `bridge.call("prop_timeline", plugin="workshop", action="read")`。

回放按 `seq` 还原事件先后，同一游戏刻也能区分先后顺序。加 `--seq 10` 只读第 10 条快照。离线回放不会重新发送点击或发放物品。用 `instance` 区分同位置的不同实例，用 `part`、`revision`、`dueTick` 跟踪同一动作。`chunk_full` 表示服务端 `hasChunkAt` 的采样值变化。`defer → resume → settle` 对应同实例延后，`cancel → detach → attach → restore_settle` 对应卸载后恢复。若重进时仍未到期，装载时会重新排队。

`hit` 表示通过服务端校验的命中区，`accepted`、`denied` 带请求版本及玩家 UUID。`inventory_full` 和 `slots` 有助于判别满背包或重复领取。槽位只含物品 ID 和数量，不含 NBT。请按测试数据管理含玩家标识和物品信息的记录。

## 单独使用

在`GameBridge/` 目录，用 Python 3.11 或更高版本创建项目环境。以下命令可在没有游戏的机器上检查 [实验样例](examples/expedition.yaml)。

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -e .
.\.venv\Scripts\python -m gamebridge check examples/expedition.yaml
.\.venv\Scripts\python -m gamebridge schema
```

实机启动器面向 **Windows x64**。准备 JDK 21 和已安装的 Minecraft Java 1.21.1、NeoForge 21.1.268。首次构建缺缓存时使用 `build --online`。用 `doctor --runtime <游戏目录>` 指向包含 versions、assets 和 libraries 的安装根目录。

```powershell
.\.venv\Scripts\python -m gamebridge doctor
.\.venv\Scripts\python -m gamebridge build --online
.\.venv\Scripts\python -m gamebridge --name demo start
.\.venv\Scripts\python -m gamebridge --name demo status
.\.venv\Scripts\python -m gamebridge --name demo stop
```

每个实例拥有自己的世界和 Mod 副本。将已有存档留在原位置，在隔离实例中进行会改变世界的测试。实验平台的 reset 会清空锚点附近的方块与实体。

## 与其他仓库配合

以下文档用 `game` 表示共同父目录，文件夹名保留 `GameBridge`、`EntityStudio` 和 `BattleStudio`。进入父目录后运行下列命令。共享环境由 `GameBridge/.local/venv` 管理。使用 `--entities` 前需要构建相邻的 EntityStudio，运行 YAML 演示只需 GameBridge 和 BattleStudio。

```powershell
python GameBridge setup --tools
python GameBridge doctor
python GameBridge build --online
python EntityStudio build --online
python GameBridge --name demo start --entities
python GameBridge --name demo step 2
python GameBridge --name demo stop
python BattleStudio demo GameBridge/examples/expedition.yaml
```

## 本地配置

可以在私有文件 `GameBridge/.local/toolchain.json` 中用 `jdk` 和 `gradleHome` 指定绝对路径。环境变量 `JDK21_HOME` 和 `GRADLE_USER_HOME` 优先。

`JDK21_HOME` 可指定 Java。`GAMEBRIDGE_RUNTIME` 可指定已安装的版本目录根。Windows 默认使用独立桌面，可用 `start --visible` 显示客户端。托管终端可在单独终端执行 `start --hold`，用第二个终端发命令。`start --reopen` 只恢复同名实验实例，复用之前的模组文件，生成新 session。不要把这里的测试 JAR 加入整合包发布目录。

## Agent 的入口

- `python GameBridge schema` 读离线参数表，`status` 读当前支持的插件、操作、版本、限制、维度、种子、世界名和两个坐标原点。`plugins` 保留原来的服务端名称列表。可选能力查 `capabilities`。
- `python GameBridge --name demo mcp` 提供逐行 JSON-RPC。`studio_guide` 给出操作表。`lab_command` 和 `lab_photo` 用于实验场，`lab_sample_grid` 读取地形，`lab_place_layout` 与 `lab_reset_layout` 使用显式开启的大场地。MCP 只从 `GameBridge/inbox/<input>/layout.json` 装入分片包，重试传上次返回的 `receipt` 令牌。CLI 与 Python 可用受信任的本地文件路径。
- Python 从 `gamebridge.client` 导入 `Bridge`。创建 `Bridge("demo")` 后，`call("status")`、`step(8)`、`paste(template, pos, markers)`、`sample_grid(...)`、`place_layout(...)` 和 `reset_layout(receipt)` 共用同一会话。旧客户端可以继续使用已有命令。命令支持 `key=value`、JSON 对象或 `@请求文件.json`。PowerShell 数组参数建议加单引号。
- 常规命令的服务端上下文在 `Bridge.last_receipt`。结构和截图结果还含自己的 `context`。命令超时先查询现状，重读回执不会自动重发输入。

## 实验场与放置

新建实例的初始主世界中，连续位置 `[0,0,0]` 表示世界脚底 `[0.5,208,0.5]`，方块 `[0,0,0]` 表示世界格 `[0,208,0]`。跨维度或传送重新锚定后，以当前 status.origin 和 status.blockOrigin 为准。实验场 X/Z 为 −22 到 22，Y 为 −3 到 16。结构每轴上限 45 × 20 × 45，原点加尺寸必须完全落在边界内，压缩 NBT 小于 2 MiB。放置忽略模板内实体，普通场地快照只面向无方块实体的方块。

~~~powershell
python GameBridge --name demo reset style=flat
python GameBridge --name demo paste template=BattleStudio/scenarios/altar.nbt 'pos=[-3,-1,-3]' markers=BattleStudio/scenarios/altar.markers.json
~~~

回执 `markers.*.at / to / path` 已平移至实验场，`markers.*.world` 仍是原工程坐标。`resolved.*.at / to / path` 是本次世界方块坐标，`resolved.*.feet` 是连续脚底。可传 `templateSha256`、`markersSha256`、`revision` 锁定输入。

## 事件、相机和插件

- `trace` 为每次跟踪发放独立 traceId，记录 seq、session、world、dimension、tick、gameTime 和 monotonicNs。`tick` 从该次追踪起点计，实体施法刻见 `timeline.data.frame`，原动作刻见 `timeline.data.cue.tick`。
- `step ticks=20` 使用冻结步进，`step ticks=20 continuous=true` 连续运行指定时长后自动冻结。连续模式使用本机集成服务器，测量包含同 JVM 内的包投递与客户端调度。`resume` 会持续运行直至 `freeze`。
- `step 6500 speed=max` 让服务端逐刻尽快跑完，`step 6000 speed=10 until=death` 会在首次死亡事件所在刻结束时停下。用 `speed status` 查看进度，`speed cancel` 取消。返回实际刻数、耗时和速率恢复结果。真实输入与帧率测试请保持原速。参见[时间控制](TICKS.md)。
- `photo name=... frame=N` 指定尚未到达的桥接帧。`sync` 可按角色名等待指定的实体动作帧与实际渲染帧，`waitFor` 在当前追踪中匹配已发生的客户端事件后取下一张符合条件的画面。精确取首次提交画面要在 `trace` 里声明 `captureEvents=["vfx.rendered"]`，追踪文件中的 `client.frame` 关联同帧的所有 `matches`。这与等待观测后另行截图的语义不同。
- 用 `plugin` 传 `plugin=vfxstudio action=status` 等字段。服务端 IMC 为 `lab.v1`，另有 `lab.client.v1` 和 `lab.capabilities.v1`。支持 `client=true` 的动作在客户端主线程执行。实际绘制请在渲染回调中上报。完整请求和负例见 [check_vfx.py](examples/check_vfx.py)。单观察者，不能据此判断远程玩家或多客户端效果。

## 关卡实走与地图复拍

BlockStudio 可以用 `settings autoJump=false` 关闭自动跳跃，从 `observe.player` 获取真实起跳累计次数 `jumpCount`、水平碰撞 `horizontalCollision` 和顶头碰撞 `headCollision`。验收时对比起止计数，结束后恢复原有设置。

WorldStudio 的 `world-review/1` 可以直接从目录或交接 ZIP 读取。用 `python GameBridge check-review <交接包> --check rise.lamp` 做离线检查。需要实机写入时，用 `world-review` 显式指定新建隔离会话和种子。工具批量核对旧方块，复拍修改前、修改后和回滚后的同一机位，核对客户端网格与光照，并保留逐格回执。具体命令、限制和失败恢复见[联调指南](REVIEW.md)。

## 地形与大场地

用 [固定场地联调](RANGE_REVIEW.md) 复查 WorldStudio 的 0° 布局和 BlockStudio 的动态墙。`range-review` 默认离线检查，显式执行时会逐场放置、冻结读回、拍摄、恢复，并比较放置前后的全部方块状态。已有回传目录可用 `--verify` 独立复查。EntityStudio 的四距离材质拍摄可通过 [`take run --mode material --arena`](TAKES.md#使用-worldstudio-平地机位) 读取实际仰角。

下列放置命令需要先将一份 BlockStudio 分片包放在 `GameBridge/inbox/core`。`examples/check_layout.py --fixtures <目录>`、`check_grid.py` 和容量检查脚本是可选联调入口，需要对应工具。`examples/check_delivery.py --folder <目录>` 检查自行准备的三份交付清单。

~~~powershell
python GameBridge --name spatial start --extended --seed 771
python GameBridge --name spatial sample-grid dimension=minecraft:overworld seed=771 x0=-56 z0=-56 size=32 step=1 noiseY=64 out=GameBridge/out/new-grid
python GameBridge --name spatial place-layout layout=GameBridge/inbox/core 'origin=[-80,56,-94]' out=GameBridge/out/new-placement.json
python GameBridge --name spatial reset-layout receipt=GameBridge/out/new-placement.json out=GameBridge/out/new-reset.json
python GameBridge --name spatial stop
~~~

输出请选新路径。`grid` 的 `start/status/cancel` 可分开调用。缺列或取消只输出来源与缺失原因。默认 `policy=loaded`，只读可用区块。仅在隔离测试世界显式用 `policy=generate` 请求新区块。输出 `studio-grid/1` 以 X 最快变化，列段按包含的末端 Y 与方块索引排列，保留十进制字符串种子。`grid action=capture` 导出带方块状态的局部 NBT，最多 65,536 格。

`--extended` 在全新实验世界内使用独立目标区域，拒绝与默认场地相交。按 `blockstudio.chunks/1` 分两遍处理，先验证全部分片再放置。固定位置用原 `world`，指定新原点则重新加 `offset`。支持 4,096 片、2,100,000 条记录，单片小于 8 MiB。失败后可在同一会话通过 `place-layout layout=... retry=<失败回执> out=<新路径>` 重试。可按 `layout action=status` 取回活动任务身份。恢复范围是写过的方块与原方块实体可序列化的 NBT，按反序恢复。不会撤销测试世界生成的区块、计划刻、实体或其他模组副作用。未知 NBT 字段可能被原版方块实体丢弃。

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
