# 用共享事件编排战斗

[Agent 调用指南](agents.md) · [折光](../examples/combat/refraction.json) · [水晶螃蟹](../examples/combat/crab.json) · [联调脚本](../examples/combat/linked.py)

技能的共享事件只在 `mcstudio.combat/1` 源文件里维护。单次施法的所有轨道共用该时钟。CLI、MCP 和 Python 都返回 JSON，无需启动游戏、浏览器或编辑器。以下命令在 MC Studio 根目录运行。已安装 wheel 时，先运行 `mcstudio init my-lab`，然后进入该目录执行基础样例。也可把 `--root my-lab` 放到 `combat` 前面。

## 第一次使用

```powershell
mcstudio guide combat
mcstudio guide combat_sample
$skill = "examples/combat/refraction.json"
$info = mcstudio combat inspect $skill | ConvertFrom-Json
mcstudio combat validate $skill
mcstudio combat sample $skill --ticks 119 13 109 96 96.5
mcstudio combat sample $skill --around fire end --output out/refraction
mcstudio combat sample examples/combat/crab.json --range 20 24 0.25 --output out/crab
```

`inspect` 列出组件、版本、参数、实现状态和修订号。先看 `out/refraction/index.json` 中的事件、帧路径和证据状态，再按需读取单帧。每帧的 `player.png` 是离线透视线框，`overlay.png` 在同机位加判定和包围盒，均属于 `simulated`。无可绘制内容时画面可能为空。玩家实拍只从 `capture` 读取。图像不用于推断实际扣血。

## 改动一个事件

```powershell
mcstudio combat retime $skill --event fire --tick 100
mcstudio combat retime $skill --event fire --tick 100 --expect $info.revision --output out/later.json
mcstudio combat export out/later.json --target schedule --output out/schedule.json
mcstudio combat sample out/later.json --around fire reset end clear
```

省略输出会返回预演、变更项与新源文件。改时和导入标记写入时必须提供 `expect`。文件和预览目录只允许新建，路径相对工作区根目录。改时后重新导出，结果满足下表。

| 轨道或事件 | 原版 | 改时后 |
| --- | --- | --- |
| 预警 | [74, 96) | [74, 100) |
| 喷射、光束、判定窗口 | [96, 119) | [100, 123) |
| 恢复资格 | 109 | 113 |
| 余辉 | [119, 127) | [123, 131) |
| 五次发射、虚弱开始 | 16、29、42、55、68、138 | 不变 |

`mcstudio.schedule/1` 包含解析后的事件、来源路径、轨道起止、参数默认值和适配器编译结果，可交给宿主消费。导出本身不更改 Mod 或构建 Java 播放器。

`revision` 标识源输入，`scheduleDigest` 覆盖解析后的编译产物，计算时排除自身和命令返回的 `ok`。独立消费端对旧文件仍会核对事件绑定、起止刻、编译窗口和施法信息。遇到 `schedule_conflict` 请按返回路径检查源稿并重新导出。修改弹速等非时间参数后，旧记录也应失效。

新适配器可设置 `Adapter(..., contextual=True)`，使 `validate(track, *, cast)` 与 `export(track, target, *, cast)` 接收同一份施法元数据的独立副本。元数据包含 `skill`、`instance`、`seed`、`revision`、`owner`、`events`。可以声明 `inputs={"rayTrack": ("ray","laser")}`。若轨道指定了 `data.rayTrack`，预检会核对之前的轨道是否存在、是否提供所需输出、活动区间能否覆盖使用方。旧回调无需调整。

## 源文件与对接约定

| 字段 | 规则 |
| --- | --- |
| `id`、`owner`、`seed` | 命名空间技能 ID、事件维护方、整数种子。修订摘要取规范化源文件及可选原生模型修订，见 `inspect.revision` |
| `instance` | `actor`、`cast`、`dimension`、`startGameTime` 共同标识施法。世界刻减起始世界刻得到技能刻。动作局部刻读 `trace.poseTick` |
| `events` | 整数 tick 或 `{"event":"fire","offset":13}`。施法起点为 0，每秒 20 tick。支持负偏移，结果在 0 到 12000 内。循环引用报错，同刻事件按 ID 排序 |
| `tracks[]` | 稳定 `id`、`lane` 为 entity、vfx 或 battle，`start` 与可选 `end` 引用事件名。区间含起点不含终点，省略 end 表示单刻。按数组顺序求值。每行带源路径、局部时间和解析后的起止刻 |
| `bindings` | 轨道内的命名引用。例如 `{"burst":"fire"}` 编译成 `timing.burst`。模块数据放在 `data`，适配器读取已解析的时间 |
| `anchors`、`camera` | 世界坐标以格为单位，Y 向上，Minecraft yaw 0 朝 +Z，正 90 朝 -X。相机用 eye、target 和垂直 fov 度数。挂点不允许与原生采样结果重名 |
| `trace` | 指定 EntityStudio 原生 `source` 与 `plan`，可将 `hit`、`duration` 绑定事件。轨迹、骨骼矩阵、挂点、接触及观测使用 [combat-trace](../EntityStudio/TRACE.md) 的原生语义。原生几何自身的闭区间沿用原定义 |

一次最多取 2048 帧。`--ticks` 保留顺序和重复项，`--range first last step` 可取到末端，`--around` 取每个指定事件的前一刻、当刻、后一刻，起点处截断。三种选项可组合。原生 trace 默认使用整个动作，窗口外为 null。非网格采样从相同历史重演，每次最多 32 个额外时点。批量采样优先把 `plan.sampling.substeps` 调整到匹配的刻度。

### 导入动作标记

```powershell
mcstudio combat import-markers $skill --interface out/boss/interface.zip --clip prism
```

上例需先提供对应的 EntityStudio 交换包。通过原生包校验后只读 `marker` 轨道，按 ID 导入，来源记录在 `imports`。同名不同刻返回 `event_conflict` 以及两处路径。确认后追加 `--expect $info.revision --output out/imported.json`。新文件由原 owner 维护，后续取样不依赖 ZIP。

### 组件与只读采样器

- 在 `components` 注册命名空间 ID、精确三段版本、参数 schema、输入挂点、输出、依赖、预览和导出目标。参数支持数字、整数、布尔和字符串，填写单位，可声明默认值、枚举、数值范围和必填项。轨道通过 `component` 和 `params` 选择实例。
- 纯数据 `recipe` 用 `{"$param":"color"}` 代入参数。示例中的 `demo:HelixBeam@1.0.0` 可改 `color`、`other`、`turns`、`speed` 和 `radius`。线框支持世界折线 `guides[].points` 或起止挂点 `from/to`，颜色为 #RRGGBB，线宽为像素。可用 `guideBoxes` 传世界包围盒。
- 本地代码只接受宿主显式传入的 `{完整ID及版本: Adapter(...)}`。入口为 `mcstudio.combat.run(root, tool, arguments, adapters=...)`、`mcstudio.cli.main(adapters=...)` 或 `mcstudio.mcp.Server(..., adapters=...)`。工程和 Atlas 数据不能指定导入模块。维护者修改适配器实现时应同步更新组件版本。
- `validate(track)` 可选，`export(track,target)` 返回可序列化数据。可选 `advance(ctx,state)` 从开始刻逐个整数刻推进，初始状态为 None。`sample(ctx,state)` 只读采样，返回 JSON。上下文含 tick、localTick、events、seed、instance、track、sockets、trace。sample 还可读 `upstream[轨道ID]`，内容仅限同一帧之前已求值的活动轨道。按时间排序计算后恢复原请求顺序。
- 默认目标为 `wire` 和 `schedule`。未知实现、版本不符、缺挂点、目标不支持时，检查 `error.code`、`path`、`expected`、`actual`、`hint`。原文件保持不变。CLI 领域校验失败返回 1，调用方式错误返回 2。

### 接入实测记录

`combat validate` 和 `combat sample` 可传 `--capture 文件.json`。以下为合成数据的最小结构。替换修订号后，作为例子使用时保留 `synthetic: true`。

```json
{
  "format": "mcstudio.capture/1",
  "skill": "demo:refraction",
  "revision": "REPLACE_WITH_INSPECT_REVISION",
  "instance": {"actor":"demo-queen","cast":"cast-01","dimension":"minecraft:overworld","startGameTime":1000},
  "synthetic": true,
  "frames": [{"gameTime":1096,"observations":[{"kind":"attempt","target":"front"}]}]
}
```

同一帧只写 tick 或 gameTime 之一。可附 `view`，含共享的相机记录 `camera` 和原图路径 `player`、`overlay`。顶层 `pathBase` 默认 `capture`，路径从录制 JSON 所在目录解析。旧工程若按工作区根目录记录，在输入清单显式指定 `"pathBase":"workspace"`。不会尝试其他目录。GameBridge 新录制的 `view.sha256` 分别记录两张图片的摘要。读取器核对静态 PNG、相机尺寸与可用摘要，输出帧路径统一从工作区解析。拍摄端负责保证机位和曝光时刻相同。原生观测可在顶层 `trace` 内嵌 `entitystudio.combat-trace-input/1`，其中 revision 取原生模型修订，身份与合成标记须一致。

来源状态为 `recorded`、`synthetic`、`unobserved` 或 `stale`。不同施法直接拒绝。修订过期时仅列出原文件与修订，不移动旧数据。生成报告成功只表示处理完成，判定是否有实测证据必须另看状态与具体观测。

## 联调与回归

默认 MCP 暴露六个 `combat_*` 工具。单独启动可用 `mcstudio mcp --root my-lab --modules combat --guide`。原有模块筛选不自动加入战斗工具。执行 `mcstudio guide combat_sample` 查看输入定义。

安装合集后可直接运行可选联调样例，源码检出仍可用 `examples.combat.linked`。它通过显式注册替换示例配方，T4 在第 85 tick 放墙，后续光束直接读取同一帧的弹道截断点。原生模块缺席时仍可运行纯数据样例。

```powershell
python -m mcstudio.linked create work/linked.json
python -m mcstudio.linked combat sample work/linked.json --ticks 84 85 96 109 119 --output work/paired
python -m mcstudio.linked combat retime work/linked.json --event fire --tick 100
python -m unittest discover -s tests -p test_combat.py
```

参考反例为 `mcstudio combat sample examples/combat/refraction.json --ticks 96 --target unknown`，预期 `unsupported_target`。联调样例按模拟数据验证端点、弹道和窗口，实机可见性及扣血由 GameBridge 和宿主实测。
