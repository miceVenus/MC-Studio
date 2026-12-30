# WorldStudio 固定战斗试验场

[WorldStudio](README.md) · [样例源文件](../examples/arena.json)

`world-arena/1` 用一份可编辑的 JSON 固定场地、相机和待检射线。`world arena` 只读磁盘文件，始终写入新目录。工具不会启动客户端、写存档或自动调用其他 Agent。空间比较以方块为单位，仅涉及方块碰撞。激光是否造成伤害、模型实际显示了多少像素，都需要相应的游戏记录。

## 从源文件到回读

从 MC Studio 仓库根目录运行。`worldstudio arena`、`python -m WorldStudio arena` 与 `mcstudio world arena` 语义相同。

```sh
mcstudio world arena examples/arena.json -o work/flat-plan
mcstudio world arena examples/arena.json --case ridge -o work/ridge-plan
python -m WorldStudio.arena_lab examples/arena.json -o work/range-test
mcstudio world arena examples/arena.json --case steps --baseline work/range-test/0/inputs/flat/index.json --readback work/range-test/0/inputs/steps/index.json -o work/paired
mcstudio world arena examples/arena.json --readback work/range-test/wrong-input/index.json -o work/negative
```

前三条不依赖其他 Studio、游戏素材或 Java。最后两条使用第三条生成的模拟回读。预期 `paired/report.json` 中 `status=pass`，`changesFromBaseline` 的激光条目指向列 `[128,-152]`。`negative/report.json` 应为 `failed`，`firstFailure.at` 是额外石块的坐标。`missing-input/index.json` 缺一个区块，应得到 `incomplete`。命令执行成功只说明报告已生成，自动化应核对 `status` 与 `scope`。

| 输出 | 用途 |
| --- | --- |
| `placement.json` | 可复现放置的 `world-arena-placement/1`。记录源修订、原点、方块闭区间、区块、顺序填充、锚点、相机和射线。`anchorRevision` 可在地形变体之间比较。 |
| `columns.json` | 每个世界 XZ 列的地基 Y、最高碰撞格、碰撞形状最高点、地面上方连续净空层数及回读差异。`surfaceY` 取该列形状的最高点，不推断整格可站立。 |
| `report.json` | `world-arena-review/1`，区分设计预测、按回读方块重算的结果和独立采样的端点。包含缺区块、环境差异、首个错误和变动列。 |
| `layout/` | 指定 `--layout` 时由 BlockStudio 编码、GameBridge 客户端校验的 `blockstudio.chunks/1`。包含地板和上方所有受控空气格，不能应用到已有地图。 |
| `cover.json` | 指定 `--cover` 时输出已对齐世界坐标的 BlockStudio 配方。跨模块核对时使用这一版。 |

## 参数与坐标

- `id`、`dimension` 是带命名空间的资源 ID。`seed` 使用十进制有符号 64 位整数字符串。`dayTime` 范围为 0 至 23,999。`weather` 可取 `clear`、`rain`、`thunder`。
- `origin` 是局部方块 `[0,0,0]` 对应的世界方块。XYZ 中 Y 朝上。绕该格的底面中心 `[0.5,0,0.5]` 顺时针旋转，`rotation` 可取 0、90、180、270 度。90 度把局部 +Z 转到世界 −X。整数方块坐标用 `Transform.block`，连续点用 `Transform.point`，只做一次转换。
- `floor=[x,z,X,Z]` 是局部水平闭区间。石地板在局部 Y = −1，`height` 指其上方清空的层数。单边最多 256 格，高度 3 至 64 格，含地板最多 65,536 格。按顺序应用 `variants` 中的 `box=[x,y,z,X,Y,Z]` 与 `state`。`flat` 为内置平地。所有改动必须在受控体积内。
- `anchors` 中 `boss`、`player`、`sidestep` 均是脚点。`eyeHeight` 从玩家脚点量起。`focus` 是观察点看向的目标。`beamOrigin` 到 `aim` 决定锁定光轴，按 `range` 延伸。可添加 `wallSlot` 等其他命名锚点。样例的 `aim` 比脚点高 1.02 格，眼位高 1.62 格。激光与相机各用自己的起点和终点。
- `cameras.distances` 是从 Boss 脚点沿初始玩家方向量出的水平距离。`height` 相对 Boss 脚点，`fov` 为角度。样例距离为 5、15、30、60 格。拍摄时只成对比较同档同机位，材质 A/B 固定使用平地。地形变体要单独汇总。
- `predicted.beam.beforeAim` 表示光束在到达瞄准点前是否截断。向下的射线可能越过目标后碰到地板，因此 `blocked` 不能直接解释成玩家受到掩体保护。每条射线列出整段经过的区块，缺失列不会当作空气。

离线计算支持常用原版整格、半砖、楼梯与两种栅栏，具体列表见 [arena_shapes.py](arena_shapes.py)。非整格需要明确形状属性。水和岩浆遵循 `Fluid.NONE`。未知形状返回 `unknown`。碰撞检测使用静态方块形状和无实体上下文。相机只检查眼位到目标点的一条线。玻璃、透明贴图、实体特有碰撞和画面可读性须另查实机证据。出生与侧移检查覆盖脚下支撑及两格净空，完整实体体积由战斗模块核对。

## BlockStudio 联调

`--cover` 读取 `blockstudio.arena/1` 源文件。要求同一种子、维度、朝向、站位距离和光轴。WorldStudio 计算 Boss 脚点的整数平移量。模板内已经烘入旋转，`templateRotation` 固定为 0。

```sh
mcstudio world arena examples/arena.json --cover BlockStudio/examples/refraction_arena.json --case dynamic --layout -o work/field
mcstudio block arena export work/field/cover.json -o work/cover-pack --enforce
python -m WorldStudio.arena_lab examples/arena.json --cover BlockStudio/examples/refraction_arena.json -o work/cover-test
mcstudio block arena compare work/cover-test/0/wall/cover.json work/cover-test/0/wall/report.json --enforce
```

`flat` 使用空槽，`wall` 放整墙，`slit` 放留缝墙。`dynamic` 仅检查空槽初态并记录 `cover.schedule`。插墙需使用 BlockStudio 的 `patches/insert.nbt` 和 `dynamic.json` 中的世界原点。预定 85 tick 不能替代首次服务端生效刻。计划前、当刻、后一刻应读取全部槽格。没有相邻空槽和完整墙的记录时，首次生效刻保持未验证。

## 单模块与 MCP

在包含 `arena.json` 的已有目录启动 `mcstudio mcp --root <目录> --modules world`。调用 `world_arena` 的参数示例如下。

```json
{"source":"arena.json","options":{"case":"steps"},"output":"steps-plan"}
```

`source`、`output`、`readback`、`baseline`、`cover` 均为项目根下的相对路径。`options.case` 默认 `flat`，`options.layout` 默认 `false`。Python 可用 `WorldStudio.arena.compile_arena(doc, case)` 得到放置数据，用 `WorldStudio.arena_review.build(source, output, files, case=...)` 导出。`files` 是可选路径的字典，无可选路径时传 `{}`。

## 原版离线对照

在有本地 1.21.1 NeoFormRuntime 缓存及 JDK 21 的源码仓库中运行。缓存应含 `artifacts/minecraft_1.21.1_server.jar` 和一个有 Mojang 命名的 `intermediate_results/rename_*_output.jar`。命令在临时目录编译随附的 Java 样例。只使用本机文件，不下载或打包游戏。

```sh
python -m WorldStudio.arena_lab examples/arena.json --jdk <JDK21目录> --cache <NeoFormRuntime目录> -o work/vanilla-range
```

`arena_lab` 为每个朝向和变体重建布局，用原版 `BlockGetter.clip` 在内存中独立采样，重新编码区块列并做对比。可加 `--cover` 复核掩体，也可加 `--layout` 为源朝向导出布局。`index.json` 汇总样本数、端点误差和正反例。原版离线模式需要源码中的探针文件。未指定 JDK 与缓存时用合成数据测试交换流程。

## 由 GameBridge 回读真实场地

1. 在源码仓库用 Java 21 构建 `gradle -p WorldStudio/lab build`。用含 GameBridge 与 `worldprobe-1.1.0.jar` 的全新 `minimal --extended` 实例。布局原点需避开实验平台。按 `placement.json` 设定维度、种子、时间和天气，确保所有目标区块已加载。
2. 由实验负责人用 `place_layout` 应用布局，保留原始回执。移动观察者时保留 `anchor=false`。自由相机记录使用 `worldPos` 与 yaw/pitch。先把观察者移到对应机位附近，再设相机。玩家视角复用 `playerView`，核对实际眼高。
3. 冻结服务器后，使用以下只读调用。采样不会生成区块。探针读取天时、每条射线的实际方块端点和目标区块。成功输出 `work/captured/readback/index.json`。如果传入 `instance`，提供实际 `actor`、`cast`、`dimension` 和 `startGameTime`，用于计算技能刻。

```python
from gamebridge.client import Bridge
from WorldStudio.arena_review import capture

capture(Bridge("range-test"), "examples/arena.json", "work/captured", case="steps")
```

4. 采样后用同一会话的 `reset_layout(receipt)` 恢复。对照组另采一份 `flat` 回读。比较时保持源文件、环境、区域、模组和种子一致。

```sh
mcstudio world arena examples/arena.json --case steps --readback work/captured/readback/index.json --baseline work/flat-capture/readback/index.json -o work/observed
```

`scope` 区分 `plan`、`fixture`、`vanilla-offline`、普通 `snapshot` 和 `worldprobe`。`status` 为 `planned`、`pass`、`failed` 或 `incomplete`。无独立射线与天时的旧回读仍可查列差异，不能通过完整校验。仅在冻结的 WorldProbe 回读通过时，`serverClipVerified` 才为真。该标记不代表伤害、实际技能发射点、截图或插墙时刻已验证。
