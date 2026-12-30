# GameBridge 同屏性能基准

新版可在 `--variants` 中追加 `no_lod` 或 `lod_0` 至 `lod_7`。仅基准镜头坐标放宽到相对锚点 ±160 格，生物与目标仍受实验场边界约束。新版 EntityStudio 运行时提供动画、模型提交和实际档位统计。见模型报告及自动构建（相邻仓库 `EntityStudio/COMBAT.md`）。

运行环境为 GameBridge 的隔离单人测试实例。命令使用墙钟时间采集客户端与集成服务端数据。模型面数估算另见 EntityStudio 导出报告（相邻仓库 `EntityStudio/SHARED.md`）。

## 使用

在 game 工作目录打印计划，不启动游戏，也不连接已有客户端。

```powershell
python GameBridge benchmark entitystudio:crystal_crab --plan
```

需要实测时，可先用新名字建立一次性实例。以下 reset 命令会重建场地并清理其中的实体，仅适用于新建的空白实验场。如果已有准备好的实例，跳过这两条命令。

```powershell
python GameBridge --name perf_demo start --entities
python GameBridge --name perf_demo reset style=flat
```

以下命令使用当前维度的实验原点。测试自己的生物时，启动命令改用 `--mod 宿主.jar` 并加载所需依赖，测试目标改为宿主的注册 ID。

```powershell
python GameBridge --name perf_demo benchmark entitystudio:crystal_crab --counts 1 10 30 50 --spacing 3 --camera 0 10 23 --look 0 1.5 0 --warmup 3 --duration 12 --repeat 2
```

命令不会重置场地或清理玩家原有实体。它会暂时解冻模拟、生成一批有唯一标记的目标、移动测试镜头，在每个数量下使用同一批实体轮流采集各组数据。结束后移除本轮生成的目标，恢复镜头和冻结状态。测试期间游戏时间会前进，掉落物、随从和 Mod 副作用可能留在世界中，请使用隔离存档。测试中不要切维度或暂停。

- 默认数量为 1、10、30、50。每种数量有 4 组，默认预热 2 秒、测量 8 秒。每次重复轮换顺序，减少先后顺序影响。可以用 `--variants no_glow` 只测基准和关闭发光，基准组始终保留。
- 默认关闭 Mob AI，便于固定队形，服务端 MSPT 反映该设置。要包含 AI 成本请加 `--ai`，建议另开一轮。距离、实体大小、AI 和地形都会影响同屏数量。镜头坐标为实验原点相对格数。大型 Boss 建议先调整间距、镜头和朝向，检查 minRendered。
- 测量时临时解除隔离实例窗口的 FPS 限制，结束后恢复。垂直同步保持原样，开启时报告告警。raw 文件还记录分辨率、FOV、显卡和 Java 版本。
- 对已经布置好的场景，可直接调用 Python API 的 `bridge.call("profile_frames", subjects=["boss"], pos=[0,6,15], look=[0,2,0], variant="baseline", warmupMs=2000, durationMs=8000)`。先 resume，subjects 填已跟踪的活体标识。此接口不生成或移除实体。

- 测方块场景时用 `subjects=[]` 和 `variant="scene"`，保留默认驱动排队方式。另跑 `scene_fenced` 可通过 OpenGL 3.2 同步对象把在途帧限制在两帧，帮助定位长帧。两种模式分开统计。自动布置与配对分析见 [PropStudio](../PropStudio/README.md)。

## 对照组和指标

| 组 | 测量范围 |
| --- | --- |
| baseline | 正常绘制 |
| no_glow | 跳过新版 EntityStudio 渲染器的发光绘制 |
| no_animation | 跳过新版 EntityStudio 骨骼动画，保留默认姿态和骨骼显隐 |
| no_particles | 跳过 Minecraft 粒子引擎绘制。粒子模拟和自定义几何预警仍运行 |

开关在本次测量窗口对隔离实例的相应渲染路径生效。旧运行时和未接入开关的自定义渲染器会把发光、动画组标为不支持。请用当前 EntityStudio 重导渲染器后再比较。

默认写入 GameBridge/out/benchmark-时间戳，或用 `--out` 指定未使用的目录。plan.json 记录计划与实验环境，results.csv 和 results.json 汇总每个窗口。每个窗口另存逐帧原始 JSON。

| 指标 | 计算口径 |
| --- | --- |
| meanMs、p95Ms、p99Ms | 相邻渲染帧开始时钟的间隔，单位毫秒 |
| onePercentLow | 1000 除以最慢 1% 帧的平均耗时，向上取整。少于 100 帧会告警 |
| processCpuCores | JVM 进程 CPU 时间除以实际墙钟时间，包含集成服务器 |
| renderCpuMsPerFrame | 渲染线程 CPU 时间除以帧数 |
| gpuMs | OpenGL 异步时间戳之间的 GPU 时间，覆盖帧渲染事件区间。仅统计可读取结果，参见 gpuSamples |
| allocatedMiBPerSec | JVM 线程已分配字节的增量速率。renderAllocatedMiBPerSec 单列渲染线程 |
| gcCount、gcMs | JVM 各垃圾收集器次数和收集时间增量之和 |
| mspt、p95Mspt | 采样窗口内集成服务器正常运行的 Pre 到 Post 刻耗时 |
| minRendered | 每帧触发活体渲染完成事件的目标 UUID 去重数的最小值。无法保证每只实体在最终画面中都有可见像素 |
| savedMs | 同数量、同次重复的基准平均帧时间减去对照组平均帧时间。仅在双方有效时提供 |

如果目标数量不足、开关不受支持或采样提前封顶，行会标为 invalid（valid=false）。GPU 计时不可用、没有可用的服务器刻或系统不支持相应 JVM 计数器时，缺失指标用空值表示。测试结果反映整帧及进程开销，不能当作单个生物独占的 CPU 或 GPU 时间。
