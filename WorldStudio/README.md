# WorldStudio

[本地编辑器](index.html) · [建筑选址](plan.html) · [返回总览](../README.md)

命令从仓库根目录执行。`ridge`、`sky`、`caves` 和 `arches` 是可编辑的参考地形。它们适合观察参数变化，使用同一种子也不能预测实际游戏地形。

## 从地形到网格

```sh
python -m WorldStudio init work/terrain.json --preset arches --seed 771
python -m WorldStudio layers work/terrain.json
python -m WorldStudio inspect work/terrain.json --pos 0 0
python -m WorldStudio grid work/terrain.json -o work/grid.json
python -m WorldStudio review work/grid.json -o work/review.json
python -m WorldStudio preview work/review.json -o work/review.html
```

`studio-grid/1` 保存列采样。`review` 允许调整相机、环境色和视图，保留原始网格。`survey --count 50` 可批量运行参考生成器。已有真实的 `web-grid-source/1` 与配套网格时，用 `source` 核对维度、种子和摘要。

## 固定地图和分区

执行一次 `python -m examples.generate work/demo` 即可得到下述输入。若已运行总览中的示例，可以复用。

```sh
python -m WorldStudio fixed work/demo/map.nbt --settings work/demo/settings.json -o work/slice
python -m WorldStudio partition work/demo/map.nbt --settings work/demo/settings.json -o work/tiles
python -m WorldStudio window work/tiles/index.json --bounds 2 2 12 12 -o work/detail
python -m WorldStudio plan work/demo/project.json --structure work/demo/structure/bundle.json -o work/plaza
```

- `fixed` 接收紧凑地图 NBT，`Size` 是 XYZ 整数数组，`Palette` 是方块状态字符串表，`Voxels` 是按 Z、X、Y 排列的单字节索引。可附加 `--structure` 传入建筑 NBT 检查相交。`settings.json` 描述原点、出生点、传送门、净空与边界。输出含剖面查看器、地图、配置和诊断。
- `partition` 首次读取完整输入，按 16×16 列分区储存。`--previous` 可复用历史分区。`window` 只读取与所选闭区间 `[x0,z0,x1,z1]` 相交的分区。
- `plan` 读取 BlockStudio 的 `web-structure/1` 结构包，生成 `placement.json` 和 `plan.html`。支持平移，旋转与镜像要在结构工程中完成。缺少地形证据时会保留未知项。

## 回读与差异

```sh
python -m WorldStudio diff work/demo/sample.json --design work/demo/designs.json -o work/first-check
python -m WorldStudio diff work/demo/sample.json --design work/demo/designs.json --previous work/first-check/report.json -o work/recheck
```

`world-readback/1` 提供种子、维度、分区摘要与实际列。`world-designs/1` 按样区名称关联设计地图、建筑范围与连通目标。样区中的 `offset` 是由设计到实际世界的平移量。`area` 为回读的水平闭区间。详见 [合成样例](../examples/generate.py) 和 [跨区块测试](../studio_common/tests/test_world_readback.py)。

报告区分普通方块变化和违反规则的异常。比如通道净空内有水会标记为 `leak`，未采集区块不会按空气推断。连通性计算使用方块网格近似步行，无法推断跳跃、飞行或特殊通行机制。结构检查基于起点、包围盒、跨区块引用和指定方块条件，包围盒相交只表示需要复核。

## 可选实机采样

1. 有本地的 1.21.1 NeoFormRuntime 缓存和 JDK 21 时，运行 `python -m WorldStudio.vanilla.sample --help` 查看基础列采样参数。该阶段不含后续结构、植被与完整地表处理。
2. 已安装独立 GameBridge 客户端并启动测试实例时，用 `python -m WorldStudio.bridge sample --help` 查看网格采样参数。默认只读取已加载的区块。
3. 完整回读使用 [WorldProbe](lab/) 的 NeoForge 工程。在源码仓库运行 `gradle -p WorldStudio/lab build`，将探针装入已有 GameBridge 的隔离测试实例。插件通过 `lab.v1` 接入，依赖宿主提供测试会话。使用 [Capture](record.py) 将区块写到新目录。

```python
from gamebridge.client import Bridge
from WorldStudio.record import Capture

capture = Capture(Bridge("test-instance"), "work/actual", generate=False)
capture.area("minecraft:overworld", [0, 0, 15, 15])
capture.finish()
```

这里的实例名由操作者设置。实际检查前为 `capture.index` 配置对应的 `sites` 或 `targets`，再调用 `finish()`。`generate=True` 会生成新区块，仅用于隔离的 minimal 环境。该仓库不包含 GameBridge 本体、业务维度、存档或第三方依赖。
