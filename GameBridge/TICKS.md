# Tick 加速与事件停止

在冻结的隔离世界中，用 `step` 执行一段有上限的服务端模拟。每一刻都交给原版集成服务器执行，包括 AI、寻路、实体更新和当前规则允许的方块更新。命中目标后，GameBridge 会跑完这一刻、恢复任务前的 TPS、冻结世界并返回报告。已经发生的世界变化会保留。

## 先跑一遍

从 MC-Studio 根目录运行。先按 [README](README.md) 配置好 JDK、客户端和 Python 环境。更新桥接 JAR 后请开新实例，`--reopen` 会继续使用存档原来的 JAR。用 `status` 核对 `capabilities.speed.installed`。

~~~powershell
python GameBridge build
python GameBridge check GameBridge/examples/sprint.yaml
python GameBridge --name clock start --preset benchmark
python GameBridge --name clock step 6500 speed=max timeout=120
python GameBridge --name clock speed status
python GameBridge --name clock experiment GameBridge/examples/sprint.yaml
python GameBridge --name clock stop
~~~

[样例](examples/sprint.yaml) 会重建平坦实验场，生成一头从高处掉落的牛，在死亡事件发生后检查现场，随后以 5 倍目标速度精确推进 37 刻。只在可丢弃的世界中运行。受管终端如果会回收后台进程，请在一个终端使用 `start --hold`，用另一个终端发命令。

## 选择模式

| Python 示例 | 模式 | 目标 |
| --- | --- | --- |
| `b.step(100, mode="normal")` | normal | 20 TPS |
| `b.step(6000, mode="rate", tps=200)` | rate | 每秒 200 刻 |
| `b.step(6500, speed="max")` | sprint | 由原版服务端尽快执行所有刻 |
| `b.step(40, mode="slow", tps=5)` | slow | 每秒 5 刻，便于逐步检查战斗状态 |

`speed=10` 表示 10 倍速，目标为 200 TPS。`speed=0.25` 表示 5 TPS。倍率范围是 0.05～500。`speed` 与 `mode`、`tps` 两套写法任选一套。单独传 `tps` 默认为 rate，范围为 1～10,000。slow 默认 5 TPS，要求低于 20。`mode="sprint"` 等价于 `speed="max"`。实际速度受区块加载、实体和插件工作量限制。

每个时间控制任务最多 2,400,000 刻。普通 `step` 和 `continuous=true` 保留原先的 36,000 刻上限。`timeout` 是任务的现实秒数，取值 0.001～10,000,000。留空时按预算和目标速度计算，至少 30 秒。CLI 的全局 `--timeout` 用于通信，`step ... timeout=120` 才会给服务端设置 120 秒期限。

## 遇到事件就停

~~~python
from gamebridge.client import Bridge

b = Bridge("clock")
report = b.step(
    ticks=12000,
    speed="max",
    until=[
        {"event": "join", "type": "example:guardian", "dimension": "minecraft:overworld"},
        "boss.spawn",
    ],
    timeout=120,
)
if report["ok"]:
    print(report["executedTicks"], report["stopReason"], report["match"])
    b.call("photo", name="arrival", frames=8)
else:
    print(report["reason"], report.get("error"), report["restored"])
~~~

将 `example:guardian` 换成目标实体的注册 ID。`join` 表示实体加入当前维度，加载已有实体也可能触发。若要精确区分仪式生成、读档或阶段切换，需由服务端插件通过 `lab.v1` 上报对应的 `boss.spawn` 等事件。GameBridge 不会从实体名称推断剧情。

- `until` 接受一个事件名、一条过滤规则，或 1～64 条任选其一的规则。事件只看任务期间的新记录。命中后先完成同刻内的其他逻辑，再冻结。报告里的 `match` 保留首个匹配事件。
- 可用 `death`、`join`、`damage`、`effect.expire`、`projectile.impact` 等已有事件。`entity.death` 和 `entity.join` 也能匹配原生的 `death` 和 `join`。同一条过滤规则中的所有条件都要成立。
- `actor` 指实验场角色名或 `observer`，`uuid` 标识具体实体，`type` 指事件主体的注册 ID，`dimension` 用维度 ID。`data` 按给出的顶层键精确比较，例如 `{"event":"damage","actor":"boss","data":{"kind":"fall"}}`。等候尚未加载的实体时优先按类型过滤。
- 已开始的 trace 会继续记录。没有活动 trace 时，事件任务会自动开一个 `every=0` 的跟踪并在结束时关闭，报告包含 `trace` 文件名。真实客户端异步回报不参与加速停表。

## 在服务端检查状态

状态条件会在开始前及每个模拟刻结束时求值。启动时条件已满足，`executedTicks` 就是 0。数值比较支持 `eq`、`ne`、`lt`、`le`、`gt`、`ge`，默认 `eq`。布尔值和文字只支持 `eq`、`ne`。

| field | 含义 |
| --- | --- |
| `elapsedTicks` | 本任务已模拟的刻数 |
| `tick` / `gameTime` | 实验场相对刻 / 世界累计刻 |
| `dayTime` | 当前日内刻数，0～23,999 |
| `weather` | `clear`、`rain`、`thunder` |
| `health` / `healthRatio` / `alive` | 生命值、生命比例、是否存活。指定 `actor` 或 `uuid` 其中一个 |
| `entityCount` | 当前维度全部已加载、存活且匹配 `type` 的实体数。每刻遍历，群体压力测试应计入这笔开销 |
| `block` | `pos` 为绝对世界方块坐标。`value` 为完整方块状态，缺省属性使用默认值。只读已加载区块 |

条件可带 `dimension` 限制求值维度。监测的角色或区块如果在中途卸载，任务会报告错误。需要捕获死亡瞬间时，优先使用 `death` 事件。

~~~yaml
dimension: minecraft:overworld
mode: spectator
steps:
  - accelerate:
      ticks: 24000
      timeout: 180
      until: {field: dayTime, compare: eq, value: 18000}
  - assert: {last.reason: condition, last.restored: true}
  - screenshot: midnight
~~~

`accelerate` 默认选择 sprint。`step` 也接受相同参数。实验脚本按顺序执行，不能使用后台任务。时间控制任务未达目标时，实验会在该步失败，完整回执保存在 `results.json`。日夜和生态测试请用 `--preset survival` 或[单独覆盖游戏规则](WORLDS.md)。laboratory 和 benchmark 默认关闭昼夜、天气、自然刷怪与随机刻。加速不会替你打开这些规则。

## 后台进度、取消与报告

~~~python
job = b.start_step(24000, mode="rate", tps=100)
job_id = job["jobId"]
print(b.speed_status(job_id))
print(b.cancel_step(job_id))
print(b.speed_status(job_id))
~~~

~~~powershell
$job = python GameBridge --name clock speed start ticks=24000 tps=100 | ConvertFrom-Json
python GameBridge --name clock speed status "jobId=$($job.jobId)"
python GameBridge --name clock speed cancel "jobId=$($job.jobId)"
~~~

- `start_step` 和 `speed start` 默认 sprint。`step(..., background=True)` 也可以立即返回任务 ID。MCP 使用 `lab_step` 和 `lab_speed`，长任务建议传 `background=true` 和明确的 `speed`，随后按 `jobId` 查询或取消。
- 同一世界只运行一个任务。`speed status` 返回进度或空闲状态和上次结果，`status.activeStep` 标识当前任务。按 ID 查询可取回本次会话中的历史报告。使用 `state` 判断是否完成，原版限速步进期间 `frozen` 也可能为真。
- 不带 ID 的 `speed cancel` 会取消当前任务。指定其他任务的 ID 会被拒绝。`freeze`、`stop` 也会终止正在执行的任务。取消回执中的 `result` 是实际停止报告。任务期间其他操作会被拒绝。
- `requestedTicks`、`executedTicks`、`elapsedSeconds`、`averageTPS`、`effectiveSpeed` 分别是预算、实际刻数、服务端单调时钟耗时、平均 TPS 及与 20 TPS 的比值。测量包含启动调度和条件检查，不包含客户端启动或最后的文件传输。`restored` 和 `restoredTPS` 用来检查恢复状态。
- `reason` 为 `completed`、`event`、`condition` 时表示成功。`stopReason` 在命中事件时为真实事件名。时间控制任务返回 `tick_limit`、`timeout`、`cancelled`、`interrupted` 或 `error` 时，`ok=false`。为兼容旧脚本，普通步进耗尽预算仍可成功，查看 `untilMatched` 判断是否命中。
- 带时间控制的任务把报告写到 `b.io / report["report"]`，通常位于 `GameBridge/.local/runs/<实例ID>/.bridge/<会话ID>/speed_<任务ID>.json`。写盘失败时查看 `reportError`。查询和取消发生在模拟边界，阻塞中的单刻可能使超时延后。进程崩溃或被强杀时无法保证恢复或落盘。

## 适用范围与复测

当前保证服务端逐刻执行，`clientSynchronized=false`。开始前请先冻结世界、释放按键并结束帧率采样。时间控制不接受 `continuous=true`、预排客户端输入或 `scope=client`。真实玩家攻防、蓄力、动画、音频、GPU 帧时间及现实时间相关的问题，请用[常速实验](EXPERIMENTS.md)或[性能基准](BENCHMARK.md)。

服务端完成任务时会通知客户端清空待执行步数。客户端处理数据包可能稍晚，复拍前可以查询 `observe` 返回的 `clientClock`，确认 `frozen=true`、`pendingSteps=0`、`running=false` 和 `simulationRate` 已恢复。这些字段只反映计时状态，渲染就绪请另外使用 `photo` 的帧或事件等待。

以下命令各自创建并关闭一个全新的原版隔离实例，只加载 GameBridge。结果写入 `GameBridge/out/ticks*/results.json`。

~~~powershell
python GameBridge/examples/check_speed.py
python GameBridge/examples/check_speed.py --survival
~~~

默认测试检查四种模式、单刻边界、事件过滤、条件、超时、取消、异常恢复及 YAML。预热后对 6,500 和 24,000 刻分别跑三次，同时核对世界时间和牛的年龄。`--survival` 会开启原版世界生成规则，从日内 23,990 刻开始检查跨天停止，再把观察者切到创造模式以避免长测中死亡。两段长测各跑一次，核对日夜与世界时间增量。
