# 玩家第一人称检查和性能基准

## 第一人称

在三个工具的父目录运行。离线几何检查不启动游戏。加 `--images` 时用现有本地 Chromium 离线渲染贴图与发光层。

```powershell
python EntityStudio combat-view crystal_crab --clip slam --images 3 --out EntityStudio/out/slam-view
python EntityStudio combat-view crystal_crab --clip tidal_crush --cue right_claw_tip --weak crystal_core --directions front left right --distances 2 4 6 --fovs 70 90 --step 0.5 --edge
```

- `index.html` 可按机位与问题筛选，点击时刻跳到贴图预览，保留眼位、视场角和阶段。可继续逐帧查看、播放或导出 PNG。切回实体取景即可自由转动。逐帧数据和链接保存在 frames.csv，配置和完整结果在 results.json。
- 默认 6 档距离、正面、左右两侧、背面、下方和 70、90、110 度垂直视场角，共 90 个机位。宽高比为 16∶9，+Z 为正面，近裁剪为 0.05 格。普通机位从实体原点量水平距离。加 `--edge` 后从实体碰撞箱边缘量起。下方机位将玩家脚底置于实体原点正下方对应距离，视线指向目标，未模拟地面阻挡。
- `--pose standing|crouching|swimming` 对应眼高 1.62、1.27、0.4 格。默认瞄准碰撞箱高度的 55%，可用 `--aim 0 2 0` 设定固定目标。所有坐标和射线距离以格计，时长以游戏刻计。支持 `--source`、`--stage 2`、多次指定 cue 和 weak，以及 MCP 的 `entity_combat_view`。
- 指定前摇和弱点时可填骨骼或挂点。默认取 attack、guide、weak 判定区引用的挂点。未配置时返回 unknown。前摇检查覆盖 warning 到首次 damage 之前。采样骨骼最大几个部件的中心，或挂点本身。可见性是几何估计，不判断玩家能否理解前摇。遮挡会区分离开视野与被其他骨骼挡住。
- 眼位和遮挡在插值后模型上测量。中央区域用 25 条射线计算近处覆盖率。近战窗口估算准星射线是否在 reach 内碰到实体轴对齐碰撞箱、球形或方盒形局部受击区。未考虑透明像素、特效、方块、网络、游戏内自定义碰撞、技能冷却和宿主脚本。离线预警计数按机位和持续区间统计，同一遮挡可能触发多次预警。用 `--strict` 让预警产生非零退出码。

`--config` 可传入 JSON 字典。下面将近处遮挡范围设为 1.25 格，覆盖率 70% 持续 3 刻时报告，近战窗口最短 4 刻。

```json
{"near":1.25,"cover":0.7,"sustain":3,"reach":3,"window":4,"step":1,"eye":1.62}
```

## 实机性能

```powershell
python EntityStudio benchmark crystal_crab --launch --compare-lod --plan
python EntityStudio benchmark crystal_crab --launch --compare-lod --repeat 3 --out EntityStudio/out/crab-bench
python EntityStudio benchmark benchrig:crystal_crab --name bench --counts 1 10 30 --distances 24 48 96 --compare-lod --variants no_glow no_animation no_particles
```

第一条只列计划。第二条会在本地离线构建带 LOD 的独立测试 Mod，开启一次新的 GameBridge Benchmark 实例，保存报告并关停。可附加 `--source`、`--motion` 或 `--performance`。第三条适用于已启动的空 Benchmark 平台和其中注册的实体，按需设置 `--spacing`。默认无 AI，自动选取 1、10、30、100 只适合的机位，并为最大组追加 64、96 格远景。显式指定距离则逐一交叉测试。距离是到群体中心的水平距离，每个实体的实际 LOD 依摄像机三维距离而定。过宽的阵列需要减小数量。

`report.json` 和 `report.csv` 汇总帧时间、1% Low、整帧 GPU、进程 CPU、分配量、GC、MSPT 和模型耗时。每组目录保留原始样本。animationMsPerFrame 包含姿态选择、采样或复用，meshSubmitMsPerFrame 包含基础层与发光层提交，均为主渲染线程内计时求和后的每帧均值。modelDraws、poseSolves 和 tiers 可核对实际绘制、求解次数和档位分布。模型耗时与整帧 GPU 耗时不能相加。

`--compare-lod` 增加全精度对照。Saved 字段为全精度减去自动档，正值表示本轮自动档较快。检查 valid、reduced 和 warnings，区分未切档、未渲染全数、版本不支持和测量缺失。只对有效配对计算差值。不支持独立计时的第三方渲染器返回 null。还可指定 lod_0 到 lod_7 强制已有档位。所有开关只作用于视觉层，不调整服务端判定。
