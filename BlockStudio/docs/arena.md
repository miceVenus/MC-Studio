# 掩体试验场 · BlockStudio 0.7.0

[示例输入](../examples/refraction_arena.json) · [离线回归](../examples/arena_lab.py) · [验证记录](verification.md) · [WEB 交换](web.md)

## 从一个案例开始

独立安装 BlockStudio 后即可离线运行。最小输入为 `{"id":"lab:cover"}`。以下命令从 BlockStudio 源码目录执行。在 MC Studio 根目录使用 `python -m mcstudio block` 时给示例路径加 `BlockStudio/` 前缀。

```sh
python -m blockstudio guide --topic arena
python -m blockstudio arena sample examples/refraction_arena.json --variant dynamic --ticks 84 85 96
python -m blockstudio arena export examples/refraction_arena.json -o out/cover --enforce
python -m blockstudio arena verify out/cover --enforce
python -m examples.arena_lab -o out/lab
python -m blockstudio arena compare out/lab/pack/case.json out/lab/synthetic/control.json --enforce
python -m blockstudio arena compare out/lab/pack/case.json out/lab/synthetic/early.json
```

`arena_lab` 保留四向变换、正常、提前建墙和缺帧三个模拟回读。输出目录须为新路径。支持 `--enforce` 的命令在检查失败或证据不足时返回退出码 2。查看 `verified` 判断结构包内部一致性，查看 `passed` 判断验收条件。高度不足的石墙可以完整导出，遮挡验收会失败。浏览器打开包内 `index.html` 可在不同场景和技能刻间切换，点墙格查世界坐标和节点。3D 预览按 T 切换叠图，按 M 查看标记。

## 输入与坐标

`guide --topic arena` 和 `arena_schema()` 给出全部字段、默认值及上限。输入格式为 `blockstudio.arena/1`。使用固定的 `namespace:path` 作为 ID。更改案例后重新发布，旧目录保留用于比较。修订摘要对应补全默认值后的案例。与执行环境有关的路径不参与计算。

| 字段 | 约定 |
| --- | --- |
| `origin`、`rotation` | 已旋转结构的世界最小格。原朝向为 +Z，俯视 X 向右、Z 向下，顺时针 0 / 90 / 180 / 270 度。旋转后平移到最小格。导出的 NBT 已定向 |
| `dimension`、`seed` | 维度 ID 和世界种子。WorldStudio 场地文件用十进制字符串保存种子 |
| `floor` | `stone` 写入一层原版石头，顶面为 `origin.y + 1`。选 `preserve` 时地板不写入，原地形也不参与这份几何预测 |
| `distance`、`sidestep` | Boss 到玩家的水平格数，以及锁定后相对玩家沿原局部 X 轴的侧移量。默认 20 和 4 |
| `wall_distance`、`width`、`height`、`gap` | Boss 到墙体中心的距离、墙宽、高和竖缝宽度。墙厚 1 格，宽和缝宽均为奇数。缝小于墙宽，墙前表面须在发射点与玩家之间 |
| `ray_forward`、`ray_height`、`aim_height`、`range` | 发射点相对 Boss 脚点向前和向上偏移，瞄准点相对玩家脚点的高度，以及最大射程。单位为格 |
| `player_width`、`player_height` | 默认 0.6 × 1.8，用于玩家本体包围盒和中心视线。战斗命中扩张由 BattleStudio 处理 |
| `lock_tick`、`wall_tick`、`remove_tick` | 施法开始计为 0。锁定方向后插入墙，可选拆除刻。墙存在于 `[wall_tick, remove_tick)`，省略拆除时持续保留 |
| `ticks`、`ray_ticks` | 前者是计划观测刻，后者是要求回读射线的时刻。省略后者时所有锁定后的观测刻都要求射线。总是检查起点和锁定刻，动态用例还检查插入或拆除的前一刻与当刻 |

世界位置均为 XYZ。方块格为整数最小角，格心偏移 `[0.5,0.5,0.5]`，脚点偏移 `[0.5,0,0.5]`。标记的 `at/to` 以及 `min/maxInclusive` 包含两端所在格。`bounds` 是六个连续坐标表示的几何边界。以站位格和标记偏移重新计算射线，防止旋转后出现半格偏差。

| 标记 | 含义 |
| --- | --- |
| `@boss`、`@player`、`@side` | Boss 脚点、玩家脚点、侧移终点，含朝向 |
| `@center` | 玩家本体包围盒中心。玩家的两个站位都附有中心与包围盒 |
| `@axis` | 起点格和目标格，配合 `startOffset`、`aimOffset` 得到连续位置。世界方向与最大射程在 `geometry.json` 中 |
| `@slot` | 整个墙体的闭区间，包括留空部分 |

此案例假定 Boss 正对站位，已提供锁定后的方向参数。它以完整方块碰撞体求交，未写入的空间在模型中视为无障碍。原图的地形、其他实体和实际锁定误差须另行核实。直线指向配置的瞄准点，不模拟宿主转身速度、近距离瞄准修正、技能启停、免疫或伤害。视线与激光轨迹分别计算。锁定前返回空射线。锁定后，场地几何随墙状态改变，射线方向保持不变。

## 文件交接

| 相对路径 | 用途 |
| --- | --- |
| `arena.json`、`case.json` | 交付索引及规范化输入。索引固定文件摘要、版本和三份 WEB 入口 |
| `sources/*.json` | 可独立编译的场景源。要同时修改几何、时刻和预测，请改源案例后重新导出 |
| `structures/{empty,wall,slit}/` | 原生 `structure.nbt`、标记、分片与可校验的 `web-structure/1` 包。整块和分片选一种放置 |
| `sites/*.json` | 对应的 WorldStudio `world-site/1` 规划，含结构修订、种子、维度和世界原点 |
| `geometry.json`、`cells.json` | 世界标记、边界、插槽、所有写入格的局部坐标、世界坐标、节点和三种状态 |
| `dynamic.json`、`patches/*.nbt` | 初始场地、施法刻、插入和清空操作。两个补丁只写插槽，使用各自记录的世界最小角 |
| `expected.json`、`checks.json` | 逐刻预测、静态对照和失败原因。未核验注册表时 `verified_states` 为 false |
| `index.html`、`views/*.html` | 本地检查页与三维视图。数值验收直接读取 JSON，不需要浏览器 |

**T3 预置墙**直接使用 `wall`。**T4 动态墙**只放置 `empty`，按 `dynamic.json` 的计划在第 85 刻放置 `patches/insert.nbt`，单独记录服务端实际生效刻。空场和留缝墙都显式写空气，清除上一轮的残墙。保存 `cells.json` 所列位置的原始状态后再放置。恢复试验前地形须使用原快照。`clear.nbt` 仅将插槽清空，未列出的格保持原样。

`ray.first` 给出首个碰撞格、方块状态、节点及边界，无碰撞时为 null。斜向激光穿缝后可能打到玩家背后的地板。判断掩体时同时查看 `ray.wall_hit`、`ray.reaches_player_plane` 和 `center_clear`。前两项检查光轴，最后一项检查发射点到玩家中心。均不报告扣血。

## WorldStudio 和 GameBridge

`arena sample --placement placement.json` 可读取带依赖校验的 `web-placement/1`，有多个实例时用 `--instance-id`。也可读取 WorldStudio 使用同一朝向的 `--cover` 生成的 `world-arena-placement/1`。两者均从原始标记投影一次，输出 `case` 是放置后实际应核对的案例。WorldStudio 的 `flat` 对应 `empty`。单独复查场地时使用同一目录下的 `cover.json` 和 `report.json`。

```sh
python -m blockstudio arena sample examples/refraction_arena.json --variant wall --placement out/site/placement.json --ticks 96
python -m blockstudio arena compare out/site/cover.json out/site/report.json
```

单帧 `world-arena-review/1` 只检查初始场地，返回 `scope=initial_geometry`。`initial_matches` 仅比较实测光轴。`initial_verified` 还要求 WorldStudio 场地报告通过，可作为开始采集的条件。动态场景即使初态一致，单帧结果仍为 `passed=false`、`outcome=unverified`，须另用施法记录确认建墙。

逐刻回读采用 `blockstudio.arena-readback/1`。用 `examples.arena_lab` 输出的 `synthetic/control.json` 查看完整格式。GameBridge 或宿主适配器应从独立观测生成以下字段。

- 提供 `id`、放置后的 `revision`、`dimension`、`variant`、`instance`、`actor`、`cast` 和整数 `startGameTime`。实例、角色和施法标识使用非空字符串。原始服务端记录声明 `source=server`，合成样本声明 `source=synthetic`。
- `frames[]` 每项含整数 `tick` 与 `gameTime`。两者之差必须等于 `startGameTime`。同刻只接收一次完整采样。每帧的 `slot` 是全部插槽格的数组，每项如 `{"cell":[0,66,10],"state":"minecraft:stone"}`。
- 测量射线时记录 `first` 整数碰撞格和 `endpoint` 连续世界坐标。确认无碰撞才写 `first: null`，缺少观测时省略字段。可选 `center_clear` 布尔值。默认端点误差容限 0.0001 格，可用 `--tolerance` 调整。
- 缺帧、缺格或缺必要的射线数据会导致 `unverified`。明确矛盾优先报告 `failed`。第一个矛盾在 `first_failure`，`issues` 最多返回 32 项。前一刻完整空场、下一刻完整实墙才能确认 `confirmed_insert_tick`。只知道第一次看到墙的时刻时另报 `first_observed_full_tick`。
- 取证来源由记录提供方声明，校验器不认证服务器身份。模拟通过时 `live_status` 仍为 `not_tested`。BlockStudio 不会启动客户端、操作玩家、读写世界或发送网络请求。

## 核验动态墙首次生效刻

`arena timing` 只验收建墙时刻及相邻两刻，返回 `scope=wall_timing`。用同一场地、同一施法的记录。默认检查 84、85、86，每刻都要有 12 个槽格、首个碰撞格和光轴终点。改变 `wall_tick` 后窗口随之移动。若延迟建墙，继续采到首次完整墙，保留前面各刻。工具会检查所有额外提供的观测。整次施法仍用 `arena compare`，按 `dynamic.json` 补齐采样。

单独运行 BlockStudio 可直接读 `blockstudio.arena-readback/1`。下面的第一条使用离线示例，第二条用于正式服务端记录。

```sh
python -m blockstudio arena timing out/lab/pack/case.json --readback out/lab/synthetic/control.json --enforce
python -m blockstudio arena timing cover/0/dynamic/cover.json --readback actual/cast.json --require-server --enforce
```

安装 WorldStudio 后可直接读取多份 `world-readback/1`。每次冻结后用 `WorldStudio.arena_review.capture` 采集同一份动态场地，传入同一 `instance`（`actor`、`cast`、`dimension`、`startGameTime`）。采集用原配方 `cover/0/cover.json`。下方核验命令使用已经平移的 `cover/0/dynamic/cover.json`，保留每次输出的整个 `readback/` 目录。插墙后仍沿用动态场地的放置修订。

```sh
python -m mcstudio block arena timing cover/0/dynamic/cover.json --placement cover/0/dynamic/placement.json --snapshots actual/84/readback/index.json actual/85/readback/index.json actual/86/readback/index.json --require-server --enforce
```

工具通过 WorldStudio 原有读取器校验区块摘要和冻结时钟，从方块列提取槽格，从 `arena.rays.beam` 读取实测射线。它拒绝混用不同施法、原点、放置修订、环境和来源的帧。缺区块、缺槽格、缺射线时保留证据缺口。独立的 WorldProbe 射线只证明固定光轴的方块遮挡，宿主技能和画面仍需各自取证。

GameBridge 也可在建墙后用完整墙作为独立比对场景。这时给 `--snapshots` 传各刻的 `binding.json`，保留同级的 `observed/placement.json`、`capture/readback/index.json` 和区块文件。工具会核对原始动态修订、每刻对照修订、布局实例、施法标识和独立探针读数。没有绑定记录时，不接受把静态墙快照拼到动态场景。下面的 `actual` 为 GameBridge 的动态场景目录。

```sh
python -m mcstudio block arena timing cover/0/dynamic/cover.json --placement cover/0/dynamic/placement.json --snapshots actual/ticks/84/binding.json actual/ticks/85/binding.json actual/ticks/86/binding.json --require-server --enforce
python -m mcstudio block arena compare cover/0/dynamic/cover.json actual/readback.json --enforce
```

| 字段 | 解释 |
| --- | --- |
| `window` | 三刻各自的世界时间、读到的格数、石头数量、首个碰撞格和端点 |
| `first_observed_full_tick` | 首次读到全部为石头的时刻，前一刻可能缺失 |
| `confirmed_insert_tick`、`confirmed_insert_game_time` | 仅当前一刻完整为空、紧接着完整为墙时，给出技能刻及对应世界时间 |
| `insert_delta_ticks` | 生效刻减计划刻。延迟一刻会同时报告 `failed`、实际生效刻和 `+1` 偏差 |
| `first_observed_slot_hit_tick` | 首次观察到射线碰到插槽内方块。可用来发现光轴遮挡晚于建墙。玩家背后的地板不计入 |

GameBridge 在模拟前写墙时，`readGameTime` 可能仍是上一世界刻。以相邻模拟刻的观测及 `gameTime - startGameTime` 核对生效刻。仅有写入事件或 `wallConfirmed` 布尔值无法补出 12 格的前态。`--require-server` 要求标为 `server` 的逐刻记录或 `worldprobe` 快照。此模式下离线正例为 `unverified`，不确认生效刻。配合 `--enforce` 可让自动化在失败或未验证时以退出码 2 结束。

## Python、JSON 和 MCP

```python
from blockstudio import Arena, export_arena, verify_arena, sample_arena

case = {"id": "lab:tower", "rotation": 90, "origin": [-160, 72, 24]}
frames = sample_arena(case, "dynamic", [85, 84, 85])["frames"]
assert frames[0] == frames[2] and frames[0]["ray"]["wall_hit"]
assert not frames[1]["ray"]["wall_hit"]
assert Arena(case).predictions["slit"]["center_clear"]
export_arena(case, "out/tower")
assert verify_arena("out/tower")["passed"]
```

`request` 接收命令数组或单条 JSON。使用 `-` 从标准输入传入案例。

```json
{"command":"arena sample","args":["-"],"stdin":{"id":"lab:cover"},"options":{"variant":"dynamic","ticks":[84,85]}}
```

MCP 的 `sample_arena`、`export_arena`、`compare_arena` 在内联 `case` 和路径 `file` 之间选一项。导出传 `tag` 写入工作区下的新目录 `out/arena/<tag>`。比较时传 `readback` 路径。`verify_arena` 接收 `folder`。所有路径均限定在本地工作区。

Python 的 `check_arena_timing(source, readback, require_server=True)` 也可将第二个参数换成 `placement=...` 和 `snapshots=[...]`。同名 MCP 工具用 `file` 或 `case` 指定放置后的配方，其他参数同名。
