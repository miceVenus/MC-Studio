# 逐刻拍摄与战斗取证

用 [原版校准计划](examples/take.yaml) 检查从施法开始到最后一帧的时间、镜头和伤害记录。校准使用原版羊、两种羊毛颜色和 GameBridge 的测试光束。服务端调用原生碰撞查询和受伤流程，客户端抓取真实帧缓冲。导出的共享记录带有 `synthetic: true`，只用于验证工具。实际作品需要自己的宿主适配器。

## 使用 WorldStudio 平地机位

在 MC Studio 根目录，给 `--arena` 传 WorldStudio 平地对照场的目录。它包含 `placement.json`、`report.json` 和 `layout/`，上一层有 `arena.json`。先用新构建的桥启动隔离实例。整个过程不需要浏览器。

```powershell
$flat = "work/world-arena-05/terrain/0/flat"
$plan = "GameBridge/examples/take.yaml"
python GameBridge take check $plan --arena $flat
python GameBridge --name views start --preset benchmark --extended --seed 771 --size 1280x720
python GameBridge --name views take run $plan --mode material --arena $flat --variant A --out work/views-a
python GameBridge --name views take run $plan --mode material --arena $flat --variant B --out work/views-b
python GameBridge --name views stop
python GameBridge take pair work/views-a work/views-b --out work/views-pair
```

Python 入口 `gamebridge.takes.run(bridge, plan, mode="material", arena=flat, variant="A", out=folder)` 接收同一目录。指定场地后，镜头和视场角来自放置记录，计划中的默认高度和 FOV 由场地覆盖。5、15、30、60 格均为水平距离。相机瞄准 `anchors.focus`，拍摄前反算方向并检查四个机位。实际眼位偏差须小于 0.001 格，yaw、pitch 与 FOV 偏差须小于 0.01°。yaw 按最短角差比较。回放使用随计划保存的场地和布局修订，配对仍逐帧核对投影、光照、动作和 LOD。

桥只接受无掩体的 `flat` 对照场，使用布局原坐标，放置前后都检查种子、维度和修订。每组结束时移除校准实体，恢复布局并逐格复查。使用自定义实体时仍需安装宿主及其适配器。示例测的是原版羊毛。地形、遮挡和战斗回读使用 [range-review](RANGE_REVIEW.md)。

## 从这里开始

以下命令在 MC Studio 根目录执行，使用已安装 GameBridge 的 Python 环境。也可以在单模块目录中运行 `python -m gamebridge`，将样例和输出路径中的 `GameBridge/` 去掉。

先离线检查。`check`、`replay`、`pair` 都不会启动或连接游戏。

```powershell
python GameBridge take check GameBridge/examples/take.yaml
```

实机命令会反复重置实验平台，丢弃附近的实体和方块，把玩家切换到指定模式并调整生命值。**只在新建的一次性 benchmark 实例中执行**。请勿加载需要保留的存档。每次使用空的新目录名，下面用同一个实例按顺序执行。

```powershell
python GameBridge build
python GameBridge --name film start --preset benchmark --seed 771 --size 960x540
python GameBridge --name film take run GameBridge/examples/take.yaml --mode material --variant A --out GameBridge/out/take-a
python GameBridge --name film take run GameBridge/examples/take.yaml --mode material --variant B --out GameBridge/out/take-b
python GameBridge --name film take run GameBridge/examples/take.yaml --mode combat --out GameBridge/out/take-battle
python GameBridge --name film take run GameBridge/examples/take.yaml --mode performance --out GameBridge/out/take-perf
python GameBridge --name film stop
python GameBridge take pair GameBridge/out/take-a GameBridge/out/take-b --out GameBridge/out/take-pair
python GameBridge take replay GameBridge/out/take-battle --scene T1 --tick 96 --expect sheep-v1
```

首次启动和资源检查见 [安装说明](README.md#单独使用)。管理终端会在父进程退出时结束游戏的环境可另开一个终端运行带 `--hold` 的 `start`。每条命令输出 JSON。脚本应检查退出码和 `ok`。出现异常时用 `stop` 关闭这次实例。

反例可以直接用同一份记录。下面的修订检查会返回 `ok=false` 和 `firstFailure.code=stale_revision`，原片保持不变。

```powershell
python GameBridge take replay GameBridge/out/take-battle --expect edited-after-capture
```

```python
from gamebridge.client import Bridge
from gamebridge.take_plan import describe
from gamebridge.takes import replay

print(describe("GameBridge/examples/take.yaml")["timeline"])
# 只有这两行需要已启动的独立测试实例。
bridge = Bridge("film")
result = bridge.take("GameBridge/examples/take.yaml", mode="combat")
print(replay(result["output"], scene="T5-after", tick=110)["frame"])
```

MCP 使用 `lab_take_check`、`lab_take`、`lab_take_replay`、`lab_take_pair`。前两者接收内联 `plan` 对象，实录还要给 `mode`，材质组可给 `variant`。实录返回 `run`，回放接收 `run` 和可选的 `scene`、`tick`、`expect`。配对接收 `a`、`b` 两个目录名。MCP 只打开 `GameBridge/out/` 下的本地 `take-*` 目录，并为新记录生成独立目录。

## 计划与验收

- `format` 固定为 `gamebridge.take/1`。`skill` 和 `subject` 使用命名空间 ID。`revision` 记录被测源修订。`seed` 同时用于实验世界和宿主特效，必须与启动种子相同。`reset: flat` 明确授权清空实验平台。桥检查主世界、初始锚点、固定天气和日照、冻结状态、20 TPS、会话与玩家输入。
- `timeline` 都是本次施法内的整数刻。`reset = fire + resetOffset`，`stop = fire + duration`，`fade = stop + tail`。伤害窗口右端不含 `stop`。`transition` 是第二段动作起点，`last` 是最后拍摄刻，包含该刻。`volleys` 增加采样点。`check` 可直接查看改时后受影响的刻和移动计划。
- `camera.height` 是相机相对脚底的高度，`fov` 是游戏 FOV 设置。材质 A 先在 15 格拍两次 `controlTicks` 短片。A、B 在 5、15、30、60 格各拍完整序列。观察者位于机位与主体之间，以便在远距离保持主体加载。拍摄期间关闭移动云层，结束后恢复。原版样例的动作是转头和转身。远处只记录实际 LOD。
- `combat.distance`、`wallZ` 是相对实验场原点沿 +Z 的格数。`wallTick` 决定动态墙放置时刻。`samples` 追加第一人称原片。`sidesteps` 和 `stepSize` 额外测试从某刻起每刻横移指定格数的结果。位移通过服务端逐刻设置并回读，可用于检查接触边界。它不能证明真人按键移动也能在同一刻躲避。
- `performance.warmupMs` 和 `durationMs` 是每窗的预热和记录时长。独立跑关、开、开、关四窗。分析帧时中位数、P95、样本数、两次配对差、MSPT 和环境配置。支持的实例使用 `scene_fenced` 限制在途 GPU 帧。窗口内不截图。抓图与像素读回成本另列。缺少有效数据标记为 `unmeasured`。先看每窗和重复性，再讨论特效开销。

| 场景 | 行为和需要检查的记录 |
| --- | --- |
| T1 | 玩家站在轴线，逐次核对生命变化和攻击编号 |
| T2 | 在 `lock + 1` 横移 4 格并保持，回读实际位置 |
| T3 | 第 0 刻放置 3 × 4 石墙，记录首个阻挡块、渲染终点和墙后像素证据 |
| T4 | 默认在第 85 刻模拟前放墙。记录写后回读的 `readGameTime` 和首次参与模拟的 `effectiveGameTime`。对照 `wall.visibleTicksAfterPlacement` 和 `wall.firstZeroPixelTick` 查看画面变化 |
| T5-before、T5-after | 在 `fire + 1` 离开，分别在 `reset - 1`、`reset + 1` 返回，检查重复命中和窗口结束以后的伤害 |

校准光束沿 +Z，起点离地 1 格，原始长度 20 格，接触使用玩家 AABB 外扩 0.84 格。每个窗口最多尝试一次 2 点原生伤害。仅校准期间对观察者添加临时抗击退修饰符，防止站桩位置变化。拆除探针时移除。原版样例不生成弹幕。真实宿主负责所有技能、受击、动画与特效。

## 怎么读证据

| 产物 | 内容 |
| --- | --- |
| `plan.json`、`run.json` | 实际计划、摘要、环境、模组文件指纹、会话、清理动作和错误 |
| `evidence.json` | 按场景的验收、缺帧、补拍、尝试、扣血、其他攻击、可见证据和耗时 |
| `场景/record.json`、`场景/trace.jsonl` | 原始相机、施法标识、世界时间与场景时间、按序号排列的服务端和客户端事件 |
| `场景/raw/`、`场景/overlay/` | 同尺寸第一人称或固定机位原片，以及独立的投影标注图。青色框是实体包围盒，橙线是服务端射线 |
| `场景/shots/` | 客户端绘制事件当帧抓取的无标注 PNG。`bridgeFrame` 指向该帧，不能用附近补拍帧代替 |
| `场景/index.json`、`场景/capture.json` | 逐刻索引、通过检查的 `mcstudio.capture/1`。图片路径相对于场景目录。新录制显式标注 `pathBase=capture`，原图与叠图各有 SHA-256，旧版录制也可直接回读。原版附配套 `source.json` |
| `profile/frames-*.json` | 保留预热后每一帧的原始数据 |
| `comparison.json`、`contact.png` | A/A 噪声、A/B 各帧配对、RGB 绝对误差均值、变化像素和机位对照缩图 |

用 `gameTime - startGameTime` 对齐技能刻，另保留 `sceneTick`、`clientTime` 和客户端事件到达刻。`take.sample` 逐刻回读玩家脚底、眼位、包围盒、护甲、格挡、无敌帧、状态、生命与吸收量。用同一施法、目标 UUID、伤害源 UUID、世界刻和 `attackId` 连接 `attack.begin` 与 `attack.end`。仅计入明确归属的激光伤害，其他来源列在 `otherAttacks`。无法判断的免疫原因保留为 `unknown`。

`visibility.phases` 分开列出服务端触发、客户端接收、首个有证据的可见帧。校准在绘制前后比较实际帧缓冲 RGB，再用同帧 PNG 关联。`changedPixels=0` 记录此次绘制没有改变颜色，被墙遮挡时可以出现。缺少更早的证据时只保留 `firstObserved`，不把它当成 `firstVisible`。逐刻空缺见 `missingPixelTicks`。不依据客户端通知推断可见性。

材质配对核对环境、实际相机、动画、帧内偏移、光照与 LOD。相机位置容差为 0.00001 格，FOV 容差为 0.00002 度，矩阵元素容差为 0.000001。相机相对矩阵按列主序保存。每次取帧失败在同一冻结刻再试最多两次，保留 `attempts`。无法配对的帧列在 `missing`。全屏误差包含背景变化，不能单独用它评价表面质量。原版玩家视角要求处于生存模式，眼位与当刻服务器回读相差小于 0.06 格。

`replay` 从原始记录重新校验，`--expect` 可传完整计划摘要或源修订。检查失败先看 `firstFailure`，再从 `scene`、`tick`、`seq` 定位原始行。请保留整份目录。实验输出含玩家标识和游戏截图，默认不进入 Git。

## 宿主需要提供什么

在同一隔离构建内提供 A、B 两套材质，通过 `start --mod` 安装宿主与它的依赖。`driver` 改为 `host`，`plugin` 填提供 `lab.v1` 的模组 ID，`subject` 改为实际生物。以 `clips: {first: prism, second: stunned, marker: pearl_open, localTick: 12}` 指定两段动作和第二段里的标记。`last` 至少覆盖标记之后一刻。桥在平坦实验场生成关闭普通 AI 的主体，预热 25 刻后启动施法。宿主需支持这种受控启动方式。

1. 服务端 `take_start` 收到主体、`targetUuid`、`skill`、`revision`、`cast`、`seed`、`startGameTime`、`dimension`、`timeline`、`scene`、`kind` 和 `variant`。从当前冻结刻开始，返回 `actor` 的 UUID 以及匹配的 `skill`、`revision`、`cast`、`startGameTime`、`seed`、`variant`。若共享工程的修订包含本次实例，另返回绑定本次实例的 `captureRevision`。`take_stop` 释放该次施法。`take_effects` 切换性能窗口并回传 `cast` 和 `enabled`。
2. 材质拍摄由实体命名空间的 `visual` 回调返回真实绘制状态。提供 `cast`、`skillTick`、`clip`、`localTick`、`frame`、`renderedFrame`、`bridgeFrame`、`markers` 数组、`partialTick`、`lod` 和 `packedLight`。回调请求带本帧编号。需从实际绘制记录确认 `renderedFrame`，动作帧与渲染帧相同才可配对。可附 `poseHash` 及世界坐标 `worldBox`。保持 A/B 相同的模型、动画、特效种子、光照、着色器与层映射。
3. 战斗在服务端以主体为发送者，每一刻含第 0 刻发出一条 `take.ray`。包含 `cast`、`skillTick`、`targetUuid`、`phase`（`off`、`warning`、`active`、`fade`）、世界坐标 `origin`、`endpoint`，以及布尔值 `blocked`、`contact`、`eligible`、`attempt`。发生阻挡时给 `block` 整数坐标。另可报告 `clear` 和 `reason`。在一次激光 `hurt` 调用前后分别发 `take.attempt.begin`、`take.attempt.end`，两者带 `cast`、`skillTick`、`targetUuid`。也可在 `take.ray` 上直接给桥端 `attackId`。嵌套或重复导致归属不唯一时报告缺项。
4. 客户端用主体发送 `vfx.received`，绘制时发 `vfx.rendered` 或 `vfx.visible`。三者都带 `cast`、`skillTick`、`phase`。绘制事件还要提供实际的 `proof`（`rgb_delta` 或 `host_pixels`）、非负整数 `changedPixels` 和绘制的 `endpoint`，可附 `probeMs`、`outer`、`core`、`decor`。每刻只为目标光束提交一次确证，每次施法自动抓取上限为 180 帧。没有像素证据就保留为未证实。
5. 标准场景在共享记录中追加 `kind=battle` 观测，T5 按 `before`、`after` 区分。只传递实际观察到的数据。与其他模块核对时，统一实例、修订、坐标、位移脚本和模型尺度，勿直接套用不同场地的预测结果。

宿主模式不会创建校准光束或替宿主造成伤害。插件、动作标记、施法绑定或渲染证据缺失时要补齐对应的观测点，不能用校准结果代替。
