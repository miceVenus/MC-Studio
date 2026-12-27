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

## 固定地图和分区

在源码仓库中执行一次 `python -m examples.generate work/demo`，生成本节和下一节使用的地图、建筑和模拟回读。若已运行总览里的同一条命令，可以复用输出。`mcstudio demo work/crab` 生成的是另一套水晶螃蟹示例。

```sh
mcstudio world fixed work/demo/map.nbt --settings work/demo/settings.json -o work/slice
mcstudio world partition work/demo/map.nbt --settings work/demo/settings.json -o work/tiles
mcstudio world window work/tiles/index.json --bounds 2 2 12 12 -o work/detail
mcstudio world plan work/demo/project.json --structure work/demo/structure/bundle.json -o work/plaza
```

- `fixed` 接收紧凑地图 NBT，`Size` 是 XYZ 整数数组，`Palette` 是方块状态字符串表，`Voxels` 是按 Z、X、Y 排列的单字节索引。可附加 `--structure` 传入建筑 NBT 检查相交。`settings.json` 描述原点、出生点、传送门、净空与边界。输出含剖面查看器、地图、配置和诊断。
- `partition` 首次读取完整输入，按 16×16 列分区储存。`--previous` 可复用历史分区。`window` 只读取与所选闭区间 `[x0,z0,x1,z1]` 相交的分区。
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
