# WorldStudio

[本地编辑器](index.html) · [建筑选址](plan.html) · [Agent 接入](../docs/agents.md) · [返回总览](../README.md)

WorldStudio 是 MC Studio 的世界设计模块。可以用它预览地形、剖切固定地图、检查建筑选址，再用游戏回读定位设计与实际生成结果的差异。

按[快速上手](../README.md#快速上手)安装并激活环境后，从仓库根目录运行下列命令。`mcstudio world` 也可写成 `worldstudio` 或 `python -m WorldStudio`。用 `mcstudio world guide` 查看操作和预设。

给 Agent 单独开放本模块时，指定一个已有的工程目录，例如 `mcstudio mcp --root work/reef --modules world`。Agent 可以先调用 `world_guide`，再用 `world_init` 创建地形。所有文件参数都相对于所选工程目录。

## 从地形到网格

```sh
mcstudio world init work/terrain.json --preset arches --seed 771
mcstudio world layers work/terrain.json
mcstudio world inspect work/terrain.json --pos 0 0
mcstudio world grid work/terrain.json -o work/grid.json
mcstudio world review work/grid.json -o work/review.json
mcstudio world preview work/review.json -o work/review.html
```

打开 `work/review.html` 查看结果。`ridge`、`sky`、`caves` 和 `arches` 是可编辑的参考地形。即使种子相同，实机生成器也可能给出不同的结果。

`studio-grid/1` 保存列采样。`review` 允许调整相机、环境色和视图，保留原始网格。`survey --count 50` 可批量运行参考生成器。已有真实的 `web-grid-source/1` 与配套网格时，用 `source` 核对维度、种子和摘要。

## 固定战斗试验场

从 [场地源文件](../examples/arena.json) 可以重建平地、半砖、台阶和高差场景。`arena` 生成世界坐标、四档相机、地表列与碰撞预测。传入冻结的区块回读后，可以定位首个改变射线的方块列。

```sh
mcstudio world arena examples/arena.json -o work/range-flat
mcstudio world arena examples/arena.json --case steps -o work/range-steps
python -m WorldStudio.arena_lab examples/arena.json -o work/range-regression
```

这三条命令可独立离线运行。`world_arena` 提供同一 MCP 入口。可选 `--layout` 导出 GameBridge 布局，`--cover` 导入 BlockStudio 掩体。`--readback` 和 `--baseline` 分别指定当前场地与平地对照的回读索引。使用方法、证据范围和联调流程见[试验场说明](ARENA.md)。

## 大型箱庭

`world-tiles/2` 使用全局 16 位调色板，在原始世界坐标上按 16 × 16 列独立压缩。导入时逐块校验一次，后续查询、裁剪和局部编辑只解压命中的区块。已有 `world-tiles/1` 工程仍可用 `window` 和 `diff` 读取。

### 导入与预览

在包含下列输入文件的工作目录运行。`--settings` 是可选的维度配置，例如 `{"id":"demo:estate","origin":[-768,0,-768]}`。`--checks` 是下文的测试清单。导入时使用新目录。

```sh
mcstudio world atlas estate.nfm --metadata estate.json --raw estate.raw --settings settings.json --checks checks.json -o atlas
mcstudio world voxel atlas/index.json --at 15 142 310
mcstudio world window atlas/index.json --bounds -25 217 18 356 --y-range 82 166 -o rise
```

打开 `atlas/overview.html` 浏览地表、切换高度着色、选择检查项目和框选区域。总览只包含地表抽样。打开 `rise/index.html` 查看逐体素剖切。`--bounds` 是世界 XZ 闭区间，`--y-range` 是可选的世界 Y 闭区间。局部 `--settings` 可以指定出生点、传送门与净空，原点和维度必须与裁剪范围一致。

| 输入 | 导入方式与限制 |
| --- | --- |
| NFM1 | `atlas estate.nfm`。保留原始模板引用、特殊覆盖记录和独立压缩帧。只给 NFM 时，`voxel` 会标记未解析的模板位置，涉及这些位置的精细剖切和 RAW 导出会停止。提供同一版本的 `--metadata` 和 `--raw` 可核对并解析模板槽。 |
| 设计稿 RAW | `atlas estate.json --raw estate.raw`。JSON 含 `size`、`palette`，可选 `origin`。RAW 是 Z、X、Y 排序的小端无符号 16 位索引，Y 最快。 |
| 紧凑 NBT | `atlas map.nbt`。原来的 `Voxels` 保留 8 位语义。新字段 `Voxels16` 是大端双字节索引的 NBT ByteArray。两种都能用 `fixed` 和 `partition`。 |

图集最多 65,536 个区块、高 2,048 格、65,536 个状态。NFM1 本身的状态数量上限为 65,535。索引 JSON 上限 48 MiB。大地图请使用 NFM1 或 RAW。局部 NBT 解压后上限 48 MiB，`window` 单次水平范围上限为 512 × 512，超限时缩小范围或分层取样。

### 修改、复查和撤销

`lamp.json` 示例移动灵魂灯和上方三节锁链，坐标均为世界 XYZ。选框含两个端点。先读出整个选区，再移动非空气格，因此移动前后重叠也能正确处理。目标有其他方块时默认拒绝覆盖。只有显式给 `move` 设置 `"replace":true` 才允许覆盖。原生模板占位和登记的特殊容器受保护。

```json
{
  "format": "world-edit/1",
  "ops": [
    {"op":"move","box":[15,142,310,15,145,310],"by":[1,1,0]}
  ]
}
```

```sh
mcstudio world edit atlas/index.json --edits lamp.json --trace
mcstudio world edit atlas/index.json --edits lamp.json --expect BASE_REVISION --layout --trace -o atlas/lamp.json
mcstudio world edit atlas/lamp.json --edits atlas/lamp.changes/undo.json -o atlas/restored.json
mcstudio world export_atlas atlas/lamp.json --kind nfm -o release
```

第一条命令只做预检。第二条命令的 `BASE_REVISION` 换成预检返回的 `base`，也可以将其写入编辑文件的 `expect`。支持单格 `{"op":"set","at":[1,2,3],"before":"minecraft:air","state":"minecraft:stone"}` 和批量 `{"op":"fill","box":[1,2,3,5,2,5],"state":"minecraft:stone"}`。可用 `before` 验证旧状态。一次最多选择 32,768 格，净变化也不能超过 32,768 格。

- 新版本索引必须与源索引同目录，使用字母、数字、下划线或短横线命名。旧版本始终可读。`lamp.changes/frames.bin` 只保存重烘的区块，未改动的区块引用已有数据。请保留整个图集目录及历次变更目录。每个版本单独生成索引与总览。
- `lamp.changes/review.json` 记录逐格前后状态、修改区块、外扩一圈的复查区块和命中项目。`undo.json` 只逆转方块修改，新增但已不用的状态可留在调色板中。要精确恢复原有元数据，直接选择原版本。
- `--layout` 通过 BlockStudio 编写仅含变更格的 `layout/`，由 GameBridge 的读取器验证。`--trace` 比对已命中视线的首个非空气体素，遇到缺失信息会标记 `unknown`。玻璃、锁链等特殊形状的实际可见性需要游戏截图。命令不启动游戏、不改存档。见 [GameBridge 联调清单](GAMEBRIDGE.md)。
- 发布时才重写完整目标文件。`--kind nfm` 仅用于原生 NFM 图集，沿用未改变区块的压缩字节。`--kind raw` 输出 `map.raw` 和 `map.json`。源文件和发布目录都不会被覆盖。

### 自动筛选测试

将下列示例保存为 `checks.json`。可在导入时登记，也可用 `edit --checks checks.json` 替换本次检查清单。每个 ID 必须唯一。

```json
{
  "format": "world-checks/1",
  "checks": [
    {"id":"rise","kind":"area","bounds":[-25,82,217,18,166,356]},
    {"id":"lamp","kind":"sight","mode":"first_person","eye":[15.5,139.62,315.5],"target":[15.5,142.95,309.5]},
    {"id":"road","kind":"route","path":[[15,141,307],[15,141,315]],"radius":2},
    {"id":"north","kind":"camera","mode":"free","eye":[14,144,320],"target":[15,142,310],"fov":70,"distance":80}
  ]
}
```

对于已登记的视线，`mcstudio world voxel atlas/index.json --sight lamp` 可直接查询当前版本。`sight.first` 是第一个非空气格。只有 `first` 和 `unknown` 都为 `null` 时，才表示这条线段内未遇到非空气格。

区域可用 `area`、`clearance`、`liquid`、`support`、`portal`、`combat`、`structure`。路线按折线段筛选，视线按眼位至目标的线段筛选，镜位按包围视锥的圆锥保守筛选。`radius` 以格为单位扩展复查范围。清单是候选集，可能多选。未登记的依赖无法自动推断。`diff --previous` 分别校验实际回读和设计区块摘要，未受影响的样区可以复用已有分析。

MCP 工具为 `world_atlas`、`world_voxel`、`world_window`、`world_edit` 和 `world_export_atlas`。`source`、`output`、`raw`、`metadata`、`edits`、`checks`、`settings` 是顶层相对路径。`options.patch` 可直接提供 `world-edit/1` 对象，和 `edits` 文件二选一。`options.expect`、`options.trace`、`options.layout` 分别控制版本、视线和布局。省略 `output` 的 `world_edit` 仅预检。

## 固定地图和分区

在源码仓库中执行一次 `python -m examples.generate work/demo`，生成本节和下一节使用的地图、建筑和模拟回读。若已运行总览里的同一条命令，可以复用输出。`mcstudio demo work/crab` 生成的是另一套水晶螃蟹示例。

```sh
mcstudio world fixed work/demo/map.nbt --settings work/demo/settings.json -o work/slice
mcstudio world partition work/demo/map.nbt --settings work/demo/settings.json -o work/tiles
mcstudio world window work/tiles/index.json --bounds 2 2 12 12 -o work/detail
mcstudio world plan work/demo/project.json --structure work/demo/structure/bundle.json -o work/plaza
```

- `fixed` 接收紧凑地图 NBT，`Size` 是 XYZ 整数数组，`Palette` 是方块状态字符串表。`Voxels` 或 `Voxels16` 按 Z、X、Y 排列。可附加 `--structure` 传入建筑 NBT 检查相交。`settings.json` 描述原点、出生点、传送门、净空与边界。输出含剖面查看器、地图、配置和诊断。
- `partition` 首次读取完整 NBT，按 16×16 列分区储存。8 位版本可用 `--previous` 复用历史分区。16 位版本使用上面的图集编辑流程。`window` 只读取与所选闭区间 `[x0,z0,x1,z1]` 相交的分区。
- `plan` 读取 BlockStudio 的 `web-structure/1` 结构包，生成 `placement.json` 和 `plan.html`。支持平移，旋转与镜像要在结构工程中完成。缺少地形证据时会保留未知项。

## 回读与差异

```sh
mcstudio world diff work/demo/sample.json --design work/demo/designs.json -o work/first-check
mcstudio world diff work/demo/sample.json --design work/demo/designs.json --previous work/first-check/report.json -o work/recheck
```

打开 `work/first-check/index.html`，查看示例在通道坐标 `(7, 1, 8)` 设置的漏水点。第二条命令使用上一次的报告做增量复查。

`world-readback/1` 提供种子、维度、分区摘要与实际列。`world-designs/1` 按样区名称关联设计地图、建筑范围与连通目标。样区中的 `offset` 是由设计到实际世界的平移量。`area` 为回读的水平闭区间。详见 [合成样例](../examples/generate.py) 和 [跨区块测试](../studio_common/tests/test_world_readback.py)。

报告区分普通方块变化和违反规则的异常。比如通道净空内有水会标记为 `leak`，未采集区块不会按空气推断。连通性计算使用方块网格近似步行，无法推断跳跃、飞行或特殊通行机制。结构检查基于起点、包围盒、跨区块引用和指定方块条件，包围盒相交只表示需要复核。

## 可选实机采样

1. 有本地的 1.21.1 NeoFormRuntime 缓存和 JDK 21 时，运行 `python -m WorldStudio.vanilla.sample --help` 查看基础列采样参数。该阶段不含后续结构、植被与完整地表处理。
2. MC Studio 已包含 [GameBridge](../GameBridge/README.md) 的 Python 客户端和 Mod 源码。用 `python -m WorldStudio.bridge sample --help` 查看网格采样参数。实际采样需要运行装有 GameBridge 的测试实例，默认只读取已加载的区块。
3. 完整回读使用 [WorldProbe](lab/) 的 NeoForge 工程。在源码仓库运行 `gradle -p WorldStudio/lab build`，将探针装入已有 GameBridge 的隔离测试实例。插件通过 `lab.v1` 接入，依赖宿主提供测试会话。使用 [Capture](record.py) 将区块写到新目录。

```python
from gamebridge.client import Bridge
from WorldStudio.record import Capture

capture = Capture(Bridge("test-instance"), "work/actual", generate=False)
capture.area("minecraft:overworld", [0, 0, 15, 15])
capture.finish()
```

将 `test-instance` 换成实际会话名，输出目录需使用新路径。上例只采集一个区块。需要检查样区或结构时，在 `finish()` 前为 `capture.index` 配置对应的 `sites` 或 `targets`。`generate=True` 会生成新区块，仅用于隔离的 `minimal` 环境。游戏客户端、目标维度 Mod 和测试存档请按[游戏集成说明](../docs/integration.md)准备。
