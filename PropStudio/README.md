# PropStudio 0.4.2

面向 Agent 的 Minecraft Java 1.21.1 方块制作工具。使用 MC Studio 的 Python 环境、统一命令和 MCP 服务。编译目标为 NeoForge 21.1.268、Java 21。源文件是 `propstudio/1` JSON。脚本可以直接用 [Python API](propstudio/project.py)，整个流程无需打开编辑器。

## Agent 最短路径

单独使用源码时，初始化、校验、检查和动作探测需要 `propstudio` 与 `studio_common` 及其 Python 依赖。嵌入式导出可随包生成注册表。`catalog` 查询与 `compare` 需要 BlockStudio。完整 Gradle 工程使用 MC Studio 随包提供的构建模板。

在[仓库根目录](../README.md)安装 `python -m pip install -e .` 后执行。已有同名文件时先 `inspect`，新建和首次导出使用空路径。下面的命令在当前目录生成可独立使用的示例。

```sh
mcstudio guide prop --modules prop
mcstudio guide drawer --modules prop
mcstudio prop init props.json --preset workshop --namespace workshop
mcstudio prop inspect props.json --block walnut_drawer
mcstudio prop probe props.json --block walnut_drawer --ticks 0 3 8 --ray 8 28 19 8 3 19
mcstudio prop validate props.json --strict
mcstudio prop catalog props.json -o blocks.json
mcstudio prop export props.json -o out/workshop --strict --build
```

`probe` 的这条射线从抽屉上方向下。第 0、3 tick 取不到物品，第 8 tick 可以看到 `take` 和 `insert` 候选。射线和活动范围用朝向变换后的局部坐标，每格 16 单位。`--origin X Y Z` 额外输出世界挂点坐标。多部件用 `--clip` 选择动作，其他部件保持初始姿势。邻块遮挡、库存、玩家距离和权限以服务端实机判定为准。

制作能实际阻挡射线的开合机关，使用 [`cover` 预设与离散碰撞](#离散碰撞与动态掩体)。用 `mcstudio mcp --root . --modules prop block --guide` 启动工作区服务。用 `mcstudio guide prop_patch` 查完整参数。MCP 路径相对工作区，构建和实机操作留在 CLI。仅按需用 `prop_render` 取图，可传 `image=true`。

| 任务 | 工具 | Agent 应检查的结果 |
| --- | --- | --- |
| 创建或读取 | `prop_init`、`prop_inspect`、`prop_read` | 先看 `items`、`next`、`path` 和 `revision`。大工程按方块或路径读 |
| 编辑 | `prop_patch`、`prop_write` | 局部修改先预检。完整文档写回用 `expected` |
| 回退 | `prop_history`、`prop_restore` | 选历史源版本并预检，外部 PNG 另行版本管理 |
| 检验 | `prop_validate`、`prop_probe`、`prop_render`、`prop_preview` | 状态数、运行开销、姿势和交互区域 |
| 提取单件 | `prop_extract` | 选择一个 `block` 或 `family`，核对实际带出的依赖、纹理摘要和姿态采样 |
| 实机排查 | `lab_prop_timeline`（`bridge` 模块） | 在单独的开发包中观察一个坐标的最近 64 条事件 |
| 交付 | `prop_catalog`、`prop_compare`、`prop_export`、`prop_bundle` | 校对实机注册表、生成目录或源码压缩包 |

### 小步修改与并发保护

`prop_inspect` 的 `revision` 对应源 JSON，`packRevision` 含解析后的贴图。`prop_validate` 的对应字段分别为 `sourceRevision`、`revision`。改源文件时用源版本。以下 `prop_patch` 入参按模型中稳定的 `id` 定位把手。支持点路径、斜杠路径、列表下标和列表项 ID。

```json
{
  "source": "props.json",
  "changes": {"blocks.walnut_drawer.model.main_pull.glow": 3},
  "strict": true,
  "dry_run": true
}
```

确认 `edits` 和警告，再传入 **原始** `expect` 并设 `dry_run=false`。遇到版本冲突先重读。也可以指定全新的 `output` 分叉。`append` 按路径追加单个元素，`remove` 依次删除字段或元素。CLI 的 `--changes` 接受 JSON、`@文件` 或标准输入 `-`。`patch` 和 `restore` 默认只预检，原地写入需要 `--apply --expect 源版本`。每次修改在源文件旁的 `.文件名.history/` 保存旧 JSON。

## 制作方块

[预设源码](propstudio/examples.py)同时提供可执行的字段示例。`block` 从一个方块开始，`chocolate` 生成九种建筑材料，`extended` 增加栅栏门、按钮、压力板和植物。`furniture` 演示静态和多状态模型，`parlour` 演示座椅、容器、食物与开关，`drawer` 演示抽屉与柜门，`workshop` 汇总 23 种方块及 707 个状态。

```python
from propstudio import MaterialFamily, Project

cocoa = MaterialFamily(
    "milk_chocolate",
    "chocolate.png",
    hardness=1.5,
    resistance=3.0,
    sound="minecraft:wood",
    recipes=True,
).generate()
cocoa.override("pillar", side="chocolate.png", end="cut.png")
cocoa.override("door", lower="lower.png", upper="upper.png", item="door.png")
pack = Project("prize").add(cocoa)
pack.save("prize.json")
```

PNG 相对于源文件所在目录，示例需要准备这五张图。`generate()` 默认包含方块、砖、楼梯、台阶、墙、栅栏、门、活板门和柱，也可显式指定子集。用 `derive` 复制同一套规格。无外部贴图时直接从 `chocolate` 预设开始。`--strict` 将警告视为失败。

自定义模型使用 `template="custom"`。原点为方块西北下角，正面为南方 +Z。`model` 由带 ID 的长方体组成，`box` 顺序为 `[x0,y0,z0,x1,y1,z1]`。`collision`、`outline`、`regions` 分别决定实体碰撞、选框和可交互区域。`sockets` 为座位、把手与陈列物提供挂点。`bones` 定义枢轴与父子关系，`clips` 关键帧为 `[tick,dx,dy,dz,rx,ry,rz]`，角度使用度。`components` 组合具体行为，详见[字段检查](propstudio/components.py)和[动画检查](propstudio/motion.py)。

需要核对模型时，可用本机 Chromium 输出 `mcstudio prop render props.json --block walnut_drawer --clip slide_main --tick 8 --layers model,collision,outline,regions,sockets -o drawer.png`。`preview` 导出离线 HTML，`edit` 可选择在本机可视化编辑碰撞箱。以保存后的 JSON 和验证报告为准。

## 提取单件或材质族

```sh
mcstudio prop extract props.json --block walnut_drawer -o parts/drawer.json --strict
mcstudio prop extract props.json --block milk_chocolate_stairs -o parts/stairs.json --strict
mcstudio prop extract props.json --family milk_chocolate -o parts/cocoa.json --strict
```

每次选择一个方块或一个家族，输出新的 `propstudio/1` JSON。`--dry-run` 做全套检查但不写文件。Python 使用 `Project.read("props.json").extract("parts/drawer.json", block="walnut_drawer")`。MCP 调用 `prop_extract`，传 `source`、`output` 和 `block` 或 `family`。

`selected` 是选中的根，`blocks` 含递归引用的本地基材、配方、原料标签成员和掉落物。`dependencies` 列出引用来源，`included=false` 标出宿主回调、外部物品、战利品表等接入项。命名空间保持原值，外部纹理 ID 保留在 `externalTextures`。本地 PNG 嵌入 JSON，程序材质继续保留可编辑参数。超过 16 MiB 的单件需要缩减资源，或另用 `bundle` 交付完整工程。

工具先序列化再重新编译，逐状态比对形状、模型和光照，并核对动画、区域、挂点、组件及纹理。`verified` 返回状态总数、每个动作首中尾的采样总数和 PNG 摘要。示例楼梯会带出砖和基础块，共 3 种方块、82 个状态。涉及 `host` 的机关还需要宿主接入业务逻辑。

## 导出与接入

- `standalone` 默认生成完整 Gradle 工程。只有 CLI `--build` 会执行构建，依赖已缓存时加 `--offline`。将 `build/libs/` 中的正式 JAR 部署到客户端和服务端。
- `--mode embedded` 输出宿主源码和资源。用宿主的 mod ID 作为命名空间，将两个源目录接入宿主，从构造器调用一次 `<生成包名>.StudioProps.register(modBus)`。宿主逻辑放到生成目录之外，合并同名语言、标签和资源。具体包名和依赖见生成的 README。
- `--mode resources` 仅生成资源和数据，方块注册与运行逻辑由宿主提供。`bundle` 另带 `authoring/project.json` 与源贴图。输出目录中的 `catalog.json` 可供 `mcstudio block build 场景.json --strict --catalog catalog.json -o out/scene` 使用。用 `prop compare props.json 实机快照.json` 检查 BlockStudio 导出的注册表。
- 重导时先加 `--update --dry-run` 检查差异，再用 `--update` 写入。保留 `propstudio-manifest.json`。已手改的生成文件会阻止覆盖。删除 ID、修改状态域或持久化结构时先制定存档迁移方案，`--allow-breaking` 只解除对应保护，不迁移旧存档。

带交互的项目按需生成 `PropActions`。在服务端线程通过 `setHooks` 接入权限判断、宿主自定义行为和变更通知。按实际组件可调用 `sit`、`socket`、`getStack`、`setStack`、`request`、`state`、`pending`。村民等 NPC 的目标选择由宿主 AI 负责。库存默认通过交互和宿主接口管理。

### 旧工程升级

从 0.4.0 升级不需要更改源 JSON。已生成的 Java 源码需重导、构建并部署才会使用新队列。以下示例在原导出目录之外另存一份文本差异，宿主项目需沿用原 `--mode` 和 `--package`。

```sh
mcstudio prop export props.json -o out/workshop --update --dry-run --patch-out review.patch
```

对照 `delta.previousTemplateVersion`、`delta.template.fixes`、`delta.local` 和 `delta.conflicts`。`coveredFixes` 只标注明确匹配新版输出或已核对过的完整修复文件。其他手改继续保留为待审冲突。冲突时返回 `ok=false` 和退出码 1，预检仍会提供差异。`patch_out` 的方向为当前磁盘文件到新版生成文件，跳过未接管的文件、二进制及过大文件，另列 `skipped`。清单由工具管理，不含在补丁里。保留手改时应在新目录生成干净版本，核对后迁移宿主逻辑。预检不会自动合并或更新原目录。

## L2 运行方式与范围

| 等级 | 实现 | 适用场景 |
| --- | --- | --- |
| L0 | 静态烘焙，沿用区块渲染 | 建材、静态陈设 |
| L1 | 有限状态或离散交互，按需保存库存 | 原版衍生、餐盘、开关、普通座椅 |
| L2 | 固定部分进区块，活动部分按事件播放 | 抽屉、铰链柜门、起身回弹 |

L2 的方块实体保存部件和库存，无逐件 Ticker 或常驻方块实体渲染器。服务端每个世界维护到期队列，开始、反向和结束时处理状态。客户端复用 EntityStudio 的姿势约定。静止部件按区段分批缓存到顶点缓冲，运动部件独立求姿并合批。相机距离和视锥裁剪作用于缓存页，陈列物额外限制在 24 格内。静止页仍占内存和渲染提交，装载、内容变更与光照变化会引起更新。玩家或 NPC 占座期间才需要座位实体。

L2 默认使用固定主体碰撞与开启路径阻挡检查。交互区域随骨骼运动，碰撞形状可以选择按动画阶段切换。材质支持 `solid`、`cutout`、`cutout_mipped`。静止部件光照与原版烘焙的环境遮蔽可能有差异。0.4 未覆盖任意多方块联动、持续旋转的 L3 设备、L4 载人平台和连续动态碰撞。原版双格门使用原版逻辑。

0.4.1 修复了区块短暂失去 FULL 时的到期任务丢失。到期时若实例仍存活，任务保留原截止刻，按区块等候。每个等候区块每刻只重试一次。恢复时按原截止刻和实例顺序结算，再检查当前位置是否仍是同一个方块实体。真实卸载会取消内存任务，重进时按存档恢复。此机制不主动加载区块，也不为闲置方块增加 Ticker。

排查宿主项目时另用 `--mode embedded --timeline` 导出到单独的开发目录。该选项保留宿主的 `PropActions.Hooks`，只接入时间轴。MCP 的 `prop_export` 可传 `timeline=true`。标准导出不含探针，独立的 `--lab` 包已包含时间轴。详见 [GameBridge 使用与回放](../GameBridge/README.md#l2-机关时间轴)。

## 离散碰撞与动态掩体

在 MC-Studio 根目录下执行。以下命令生成一个 `propstudio/1` 工程。`brass_shutter` 是单格黄铜防护窗，中心通道可开合，窗框和翻到侧面的门板仍有碰撞。门板上的 `beacon` 挂点留给 VFX，`shutter` 区域响应点击。宿主可调用 `PropActions.request` 控制 `main` 部件，使用 `PropActions.socket` 读取 `beacon` 的世界坐标。

```sh
mcstudio prop init cover.json --namespace brassworks --preset cover
mcstudio prop validate cover.json --strict
mcstudio prop probe cover.json --block brass_shutter --direction open --ticks 0 6 7 10 --ray 8 8 -8 8 8 24
mcstudio prop probe cover.json --block brass_shutter --direction close --ticks 0 3 4 10 --ray 8 8 -8 8 8 24
mcstudio prop export cover.json --strict --build -o out/shutter
```

MCP 使用 `prop_init` 的 `preset="cover"` 与 `prop_probe` 的 `direction="open"` 或 `"close"`。`ray` 传两组三维坐标，单位为朝向变换后的局部 1/16 格。`--origin` 可以平移世界挂点和截断点。`tick` 从本次动作起点算起，关窗时 `phase` 从 10 递减到 0。分数刻连续采样姿态，碰撞保留到上一个完整刻。传入乱序 `ticks` 不改变结果。

只加载 PropStudio 和 `studio_common` 时，可以用 `python -m propstudio` 执行 `validate`、`probe` 和 `export --mode embedded`，生成目录仍含 `catalog.json`。`catalog` 查询与 `compare` 需要 BlockStudio。完整 Gradle 脚手架使用 MC Studio 随附的构建资源。

### 绑定共享战斗时钟

先导出一份 `mcstudio.schedule/1`，也可由外部宿主提供。独立命令 `python -m propstudio probe` 和 MCP `prop_probe` 支持相同的 `schedule`、`event`、`offset`。

```sh
mcstudio combat export examples/combat/refraction.json --output clock.json
mcstudio prop probe cover.json --block brass_shutter --direction close --schedule clock.json --event fire --offset -4 --ticks 3 4 5 --ray 8 8 -8 8 8 24
```

`ticks` 仍是动作局部刻。每帧新增 `skillTick` 和 `gameTime`。有碰撞绑定和射线时，整数刻的 `timerOrder` 比较计时器执行前后的预期阻挡。此例在开火刻从通行变为阻挡。结果只描述本方块的离线预测，正式遮挡和扣血需要同次施法的服务端观测。

### 源文件与运行约定

在 `components.motion` 或 `components.motion.parts.<部件>` 内声明 `"collision": {"property": "open", "open_from": 7}`。布尔属性默认名为 `open`，省略顶层属性声明时自动建立 `[false, true]`。关闭形状由方块根上的 `collision` 指定，开启形状放在 `variants` 的 `when.open=true` 分支。可分别设置 `outline` 控制选框。现有工程不加这项配置时保留原碰撞行为。

- `open_from` 为 1 到动作长度之间的整数，含两端。整数相位达到该值时取开启形状，反向退到该值减一时恢复关闭形状。只支持 `toggle`。每个属性只能由一个部件持有，不能与开关、循环、放置或进食状态共用。两个形状必须存在实际差异。
- 形状随朝向预编译，射线查询直接读原生方块状态。每个运动部件至多保留一个到期任务。越过边界时才写一次状态，之后等待动作结束。反向从当前相位继续，读档根据保存的动作与方块状态恢复。变更绑定或阈值时检查导出预演的 `changedSavedData`。
- 新增碰撞体积被阻止放置的实体占用时，取消该动作并恢复上一个已提交姿态。空闲时不轮询。`--timeline` 开发包记录 `collision_commit`、`collision_occupied` 或 `collision_rejected`，以及属性值和下一次唤醒刻。`dueTick` 仍为动作终点。

### 证据与边界

`predictedEvents` 记录起动、预计状态提交和动画终点。选中动作驱动的属性按相位计算。根级 `state`、`physical` 表示动作起始状态，逐刻结果看 `frames`。`ray` 是交互候选，`modelRay` 是射线与姿态变换后的模型长方体求交，忽略贴图透明度。`collisionRay` 只检查当前方块的碰撞箱。`blockingMismatch` 只对比是否挡住，两个 `point` 仍可不同。`firstSampledMismatch` 只覆盖请求的采样刻。邻块、实体占位和真正的战斗结果需要独立回读。

| 样件动作 | 中心射线在计时器执行后首次变化 | 每刻先于计时器查询时首次变化 | 动画到位 |
|---|---:|---:|---:|
| 开窗，转为放行 | 7 | 8 | 10 |
| 关窗，转为阻挡 | 4 | 5 | 10 |

这些数值来自无打断的独立 NeoForge GameTest。每刻在 `LevelTickEvent.Post` 的计时器之前和之后各发出一次 `COLLIDER` 射线。同刻的查询顺序会影响结果，联调时需保留宿主实际截断点和事件顺序。样件只有两个离散形状，运动期间侧向射线可能与画面不一致。即使中心射线同刻被挡住，接触点也可能相差约 0.565 格。

### 无人值守复核

```sh
python PropStudio/tests/cover_case.py cover.json --fire 96 -o out/cover-96.json
python PropStudio/tests/cover_case.py cover.json --fire 100 -o out/cover-100.json
python PropStudio/tests/run_cover.py -o out/shutter-test
```

前两条只需 Python 环境，输出开火前关闭、持续期间打开和晚一刻阻挡的反例。反例仅在内存副本中把 `open_from` 从 7 改为 6，预期首个差异跟随 `--fire`。这些报告的 `evidence` 为 `offline_prediction`。

最后一条在全新目录导出带探针的测试包，使用 Java 21 启动隔离的 GameTest 服务端，无需 GameBridge 和宿主。检查 `result.json` 和 `qa/readback.json`。覆盖四个朝向、每向 21 帧、反向、拆除重放、动作存取、逾期恢复和盔甲架占位。已缓存依赖时可加 `--offline`。若 DevLaunch 仅保存在本地 Maven 仓库，环境变量 `PROPSTUDIO_DEV_LAUNCH_REPO` 可指向该仓库根目录。测试包不生成分发 JAR。

## 实机验收

只在专用空白实验存档运行。需要已配置的 [GameBridge](../GameBridge/README.md)。`--lab` 生成带探针的单独开发包，禁止混装同 ID 的正式包。沿用上文 `workshop` 示例，第一组在单独的终端运行。

```sh
mcstudio prop export props.json -o out/lab --lab --build
mcstudio bridge --name props start --preset benchmark --size 1280x720 --audio muted --mod out/lab/build/libs/workshop-0.4.0-lab.jar --hold
```

待客户端就绪后，保持模拟冻结，使用空的结果路径。

```sh
mcstudio prop smoke props.json --name props -o out/smoke --timeline
mcstudio prop bench props.json --name props --pairs 6 --require-target -o out/open
mcstudio prop bench props.json --name props --layout rooms --pairs 10 --require-target -o out/rooms
mcstudio bridge --name props stop
```

`smoke` 测玩家输入、物品存取、动作反向、越格交互、遮挡、多人争用、座位及资源重载。`--phase save` 与 `--phase restore` 分别在关闭前、重新打开同一存档后运行。多人争用使用脚本玩家，未覆盖两台远程客户端的网络延迟。

`bench` 生成同几何的 1,000 件静态与闲置家具，交错采样，另测 1、3、100 个活动件。每个目录保留逐帧数据、截图和 `report.json`。检查 `statistics.notes`、`bootstrap95Pct`、`upperWithinTarget`。最后一项必须为 `true` 才通过 5% 帧时间门槛。`null` 表示证据不足。`--fenced` 用于单独诊断驱动排队，测试口径见 [GameBridge 基准](../GameBridge/BENCHMARK.md)。

本机 Intel UHD、1280×720 的结果如下。开放场地使用较早的 0.4 实验包（项目版本 `9df5e4a7`），室内使用交付示例对应的实验包（`0b4fe398`）。各行单独配对，数字是每对平均帧时间的相对变化中位数，区间按配对窗口重采样。不同光照路径和长帧会影响结果，不宜据此推断其他地图或显卡的速度。

| 场景 | 组数 | 中位数 | 95% 区间 | 5% 验收 |
| --- | ---: | ---: | ---: | --- |
| 开放场地 | 6 | −14.42% | −17.88% 至 −11.62% | 通过，出现长帧 |
| 开放场地，限制在途帧 | 6 | −13.87% | −14.46% 至 −11.23% | 通过 |
| 四层室内 | 10 | +0.62% | −5.91% 至 +7.87% | 静态对照漂移 16.22%，无法判定 |
| 四层室内，限制在途帧 | 6 | −1.62% | −8.96% 至 +15.99% | 上界超预算 |

室内默认模式下，静态与闲置的 1% Low 约 4.85、4.88 FPS，均有明显长帧。闲置时每帧约 12 次部件批次提交，动画求姿和部件同步流量为零。3 个活动件时每帧约 3 次求姿。正式地图仍需在目标硬件上复测。
