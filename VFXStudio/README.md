# VFXStudio

[打开本地编辑器](index.html) · [挂点编排](sockets.html) · [返回总览](../README.md)

以下命令都在仓库根目录执行。每秒 20 tick，位置单位为格，Y 轴向上。`garden`、`sword` 和 `portal` 是三套内置预设。

## 时间轴与战斗事件

```sh
python -m VFXStudio init work/king.json --preset garden
python -m VFXStudio patch work/king.json --set tracks.vines.count=8 --dry-run
python -m VFXStudio patch work/king.json --set tracks.vines.count=8 -o work/king-v2.json
python -m VFXStudio player work/king-v2.json --package example.boss.fx --sync-track shock --event-ticks 40 -o work/player
```

原工程的 `shock` 轨在第 45 tick 开始。播放器按 `40 / 45` 缩放整条时间轴，把爆发对齐到事件的第 40 tick。余下的花粉和结束标记依然播放。查看 `work/player/player.json` 的 `timing` 和同目录接入说明。

播放器输出 Java 源码与 VFX1 资源，支持跟随、脱离、取消和按施法实例中断。预警用几何面直接绘制，支持圆形、环形、扇形、矩形、十字和花瓣。它们独立于原版粒子数量设置，实际可见程度仍受地形、遮挡和相机影响。`Ground` 可将预警投影到已加载的碰撞面。伤害判定留给宿主 Mod 的服务端。

- `player --entitystudio` 额外生成调用 EntityStudio API 的适配器。默认生成物只要求目标游戏与 NeoForge 环境。
- `bake` 单独导出 `.vfxclip`，用 [VfxClip.java](embed/VfxClip.java) 解码。`frame` 查询单刻，`markers` 查询指定时间段内的事件。
- 已配置 [浏览器依赖](../CONTRIBUTING.md) 时，可执行 `python -m VFXStudio storyboard work/king.json --ticks 10 25 40 45 55 68 -o work/shots.png`。

## 折光与动态光束

[折光小样](../examples/vfx/helix.json) 只需两个模拟汇聚挂点和一对世界坐标。目标在第 85 tick 跳到墙前。另有[紫黑变速射线](../examples/vfx/soul.json)和[移动挂点之间的曲线](../examples/vfx/tether.json)。这些样例都可以离线运行。

```sh
python -m VFXStudio beam --describe
python -m mcstudio vfx beam examples/vfx/helix.json --ticks 84 85 95 96 109 118 119 126 127 --detail -o work/lines.json
python -m mcstudio vfx beam_preview examples/vfx/helix.json --ticks 84 85 95 96 109 118 119 126 127 --verify -o work/prism-frames
python -m mcstudio vfx player examples/vfx/catalog.json --package example.boss.fx -o work/beam-kit
```

`beam_preview` 生成逐帧 PNG、几何 JSON、`overview.png`、`index.json` 和一个可嵌入的 `player/`。启用 `--verify` 需要 JDK 21，可设置 `JDK21_HOME`。工具编译导出的 Java 采样器，逐段比较坐标、宽度、图层和颜色，再把两组线段投到相同的离线相机。查看 `comparison.maxErrorBlocks`、`changedPixels` 和 `firstFailedTick`。离线结果中的 `clientVisibility` 保持 `unobserved`。输出请使用新路径。

MCP 对应 `vfx_beam`、`vfx_beam_preview` 和 `vfx_player`。`vfx_beam` 接受 `{"options":{"describe":true}}` 查询组件声明，传入 `source` 可查看该配方实际使用的挂点。用 `python -m mcstudio guide vfx_beam` 查看参数。原生 `python -m VFXStudio` 可直接使用这三个子命令。

### 配方与坐标

`vfx-beam/1` 是声明式配方。`vfx:HelixBeam@1.0.0` 的 `params.geometry` 可选 `Beam`（直芯和可选外晕）、`Helix`（单螺旋）或默认的 `HelixBeam`（直芯和两根相差 π 的螺旋）。三者共用预警和汇聚阶段。`halo` 控制轴上外晕。

| 字段 | 约定 |
| --- | --- |
| `timing` | 技能局部 tick。`[start,focus)` 汇聚，`[focus,fire)` 预警，`[fire,fire+duration)` 主束，接着经过 `fade` 刻的余辉再清空。没有汇聚挂点时第一阶段不出线。 |
| `inputs` | `origin` 和 `target` 引用射线起点和当前截断终点，`feeders` 可选。所有输入均用世界坐标。宿主负责射线检测。 |
| `anchors` | 离线绑定可用 `[x,y,z]`、按技能 tick 递增的 `[[tick,xyz],…]` 或 `{"step":[[tick,xyz],…]}`。前者固定，中者线性插值，后者在事件发生时切换，适合突然出现的墙。 |
| `curves` | 键为 `[相对 fire 的 tick,值]`。范围外保持端值。`color / other / core / warning` 用 `#RRGGBB` 逐通道线性插值。`width / radius / curvature` 单位为格，`opacity` 取 0 到 1。 |
| `phase / pitch / speed` | 初始相位用弧度，沿轴旋转量用弧度/格，角速度用弧度/tick。对角速度曲线分段积分，跳帧、重放或倒序采样得到相同结果。 |

取起点指向终点的单位方向 `n`。局部零角指向归一化的 `(n.z,0,-n.x)`，垂直射线取 +X。正角转向 `n × 零角方向`。`curvature` 沿这个方向将中心线中点抬起，端点保持固定。`spacing` 控制轴向采样间距，上限 384 段。重合端点不生成几何。

`centerline`、`segments`、`warningRadius`、`coreRadius`、`outerRadius` 描述世界空间采样和主束的近似视觉范围。`--detail` 的 `lines` 每项为 `[用途,起点,终点,直径,ARGB]`。`warning` 是预警，`decoration` 是装饰，`feeder` 是汇聚，`core` 是亮芯，`afterglow` 是余辉。服务端单独计算伤害资格和真实碰撞范围。

### 共享战斗时间

[战斗样例](../examples/vfx/combat.json) 在工程内声明组件。`VFXStudio.beam_combat.adapters()` 将实现显式注册给 MC Studio。加载 JSON 时不会执行工程指定的代码。以下入口需要安装 MC Studio，省略 `--output` 的 `retime` 仅返回预演结果。

```sh
python -m VFXStudio.beam_combat combat sample examples/vfx/combat.json --ticks 119 13 109 96 96.5
python -m VFXStudio.beam_combat combat retime examples/vfx/combat.json --event fire --tick 100
python -m VFXStudio.beam_combat combat export examples/vfx/combat.json --output work/prism-schedule.json
python -m mcstudio vfx player work/prism-schedule.json --package example.boss.fx -o work/prism-player
```

要保存改时版本，先用 `combat inspect` 读取 `revision`，在 `retime` 后加 `--expect <revision> --output work/prism-100.json`，然后对新文件运行 `export`。单改 `fire` 从 96 到 100 后，`reset` 从 109 到 113，`end` 从 119 到 123，`clear` 从 127 到 131，`stunned` 保持 138。`reset` 由战斗层消费，光束持续播放。若设置 `data.rayTrack`，采样时读取前置轨道的 `ray.origin` 和 `laser.endpoint`。缺少上游射线会返回 `missing_ray`。

### 实机接入与可见性

导出目录的接入说明包含 `VfxPlayer.Follow` 示例。将 `player.json` 中的 `beam.sockets` 逐一绑定，传入施法开始的世界时间。实机使用宿主每帧返回的世界坐标，`anchors` 仅用于离线。折光采用锁定的射线起点，八个 `clasp` 只参与汇聚。若宿主按游戏刻缓存射线，应在障碍物发生变化时更新终点。`onBeamDraw` 记录几何提交和预算裁切情况。

```sh
python -m VFXStudio beam work/test.json --capture work/capture.json -o work/comparison.json
```

`vfx-beam-capture/1` 清单包含 `revision`、可选的 `runtimeHash`（`.vfxbeam` 的 SHA-256）、`instance`（`actor / cast / dimension / startGameTime`）及按技能 tick 递增的 `frames`。每帧包含 `tick`、`on / off / repeat` 三次观测及该帧的 `draw` 记录。完全消退后可以省略 `draw`。

- 观测使用同一机位、施法和世界时间。提供 `file`（清单内相对 PNG 路径）、`sha256`、`cast`、`gameTime`、`muted` 和 `camera`（`eye / yaw / pitch / fov / view / particles`）。只有 `off` 关闭本特效。若有 `sceneTick`，三次必须一致。
- 提交记录包含 `id / cast / gameTime / tick / origin / target / vertices / warnings / budget` 以及 `sockets` 中各汇聚点的世界坐标。`warnings` 是预警顶点数，`budget` 是预算裁切标记。端点和挂点容差为 0.0001 格。
- 通过 JDK 21 比较三张图片，统计稳定变化像素。结果针对整个特效。修订不符返回 `stale`，机位不匹配或缺少活跃帧证据返回 `insufficient`，几何或时序不符返回 `failed` 并记录首个失败 tick。

## 多段特效共用一个 Java 播放器

`player` 和 MCP 的 `vfx_player` 都接受单个 `vfx/1` 或 `vfx-beam/1`、按名称保存完整场景的 JSON 对象、`vfx-player-pack/1` 清单，或包含已编译光束的 `mcstudio.schedule/1`。可以混装烘焙场景和动态光束。导出共享时间表时只提取已注册的光束轨道。

接着上面的示例，先运行 `python -m VFXStudio init work/portal.json --preset portal`。把下列内容保存到 `work/clips.json`。

```json
{
  "format": "vfx-player-pack/1",
  "default": "bloom",
  "clips": [
    {"key": "bloom", "source": "king-v2.json", "sync_track": "shock", "event_ticks": 40},
    {"key": "gate", "source": "portal.json", "substeps": 1}
  ]
}
```

```sh
python -m mcstudio vfx player work/clips.json --package example.boss.fx -o work/boss-fx
```

清单内的 `source` 可以是完整场景对象，或相对清单目录的 JSON 路径。每段的 `sync_track`、`event_ticks`、`substeps` 优先于命令行的同名选项。默认使用第一段，也可用 `default` 选定。一个包可含 1 至 256 段。片段名符合 `[a-z0-9_][a-z0-9_.-]{0,63}`，名称与资源 ID 均须唯一。任一段校验失败都不会发布半成品。再次导出请使用新目录。

Python 脚本已持有 `(名称, 场景路径)` 列表时，直接调用 `player.build_many(stages, root, pkg, substeps=2)`。它也接受字典，值可以是路径、完整场景或 `Project`。`root` 为输出目录，`pkg` 为 Java 包名。

将输出的 `src/main/java` 和 `src/main/resources` 一起合入 Mod。`player.json` 列出每段的路径、校验值、时间映射和事件标记。随包生成的 `README.md` 包含实际片段表和接入示例。

```java
// 客户端初始化一次。默认片段随播放器加载，其余片段首次使用时加载并缓存。
var fx = new VfxPlayer();
fx.preloadAll(); // 可选

// 同一次施法用不同实例 ID 分别起播。两段在第 40 tick 交叠。
fx.play("bloom", bloomId, castId, VfxPlayer.fixed(origin), startTick);
fx.play("gate", gateId, castId, VfxPlayer.fixed(origin), startTick + 40);
// 收到打断事件时调用 fx.interrupt(castId)，连同该组预警一起移除。
```

`VfxCatalog.contains(name)` 可用于区分特效与其他战斗消息。`fx.clip(name)` 和 `fx.play(name, …)` 接受片段名、资源 ID 或包内完整 `/assets/…` 路径。每段使用自己的挂点和时间轴。运行时需要改变节奏时，可给上述 `play` 追加 `fx.timing(name, actualTicks)`。起播顺序由宿主控制。

旧的 `new VfxPlayer()`、`new VfxPlayer(clock)` 和 `fx.play(id, origin, startTick)` 仍使用默认片段。`new VfxPlayer(clock, name)` 支持为实例另选默认片段。单个播放器共享 128 个活动特效名额和每帧 25 万个特效顶点的预算。

## Photon 原生后端

```sh
python -m VFXStudio photon_create work/spray.fxproj --id demo:spray
python -m VFXStudio photon_inspect work/spray.fxproj
python -m VFXStudio photon_patch work/spray.fxproj --set spray.count=36 --set "spray.speed=[2,6]" -o work/spray-v2.fxproj
python -m VFXStudio photon_build work/spray-v2.fxproj -o work/resource-pack
python -m VFXStudio photon_build examples/photon.json -o work/catalog
```

适配 Photon 2.2.14 的版本 10 NBT。生成目录包含 `assets/`、`projects/` 和 `manifest.json`。单独的 `.fx` 可能没有资源名，构建时可用 `--id demo:spray` 指定。`photon_patch` 支持 `--expect` 和 `--dry-run`，也可按 JSON Pointer 调整已有的 NBT 字段。请保留原件。贴图 ID 和混合方式由实际客户端解析。

`vfx/1` 与 Photon 是独立工作流。选择前者可以直接检查时间轴与导出嵌入式播放器，选择后者可以读写原生粒子资源。网页不会模拟 Photon 的 GPU 运算。

## 实体、路径与预警

先在根目录执行一次 `python -m examples.generate work/demo`。如已按总览生成，可复用该目录。

```sh
python -m VFXStudio link work/demo/interface.zip --clip pulse --tick 15
python -m VFXStudio pack work/demo/interface.zip -o work/kit
```

在挂点页导入 EntityStudio 的 `interface.zip`。`reef/*` 信号有演示绑定，其他 `fx` 信号默认用冲击效果占位。自定义动作请先在挂点页核对信号、挂点与停止规则，导出编排文件后用 `pack ... --editor editor.json`。`streams` 接收 WorldStudio 的放置记录，按结构版本和路径 UID 生成环境特效。

`python -m VFXStudio visibility capture.json -o work/visibility` 需要 JDK 21 和已有的 `vfx-sight/1` 证据。命令会对照预警前、开始、中段、命中前和命中这五个时刻，检查其中三组开启、关闭、恢复画面的相机与姿态是否一致，生成 HTML 和 JSON 报告。变化像素比例只度量这一层预警的贡献。仓库不含专用 Boss 测试 Mod 或实拍画面。输入示例见 [可见性测试](../studio_common/tests/test_java.py)。

双后端运行时、环境流光 Mod 和第一人称采样插件的可选构建与接入步骤见 [游戏集成](../docs/integration.md)。
