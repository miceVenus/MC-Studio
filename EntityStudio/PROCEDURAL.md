# 程序化动作、MoLang 与 Java 姿态采样

## 先看翠羽疾行龙

在 game 目录使用已配置好的 Studio Python 环境。示例使用原创骨骼和纹理，仅写入 `EntityStudio/out/plume_runner`，不会注册实体或更改主工程里的水晶螃蟹。

```powershell
python EntityStudio/examples/plume_runner.py
```

打开 离线预览 `out/plume_runner/index.html`，默认播放「混合」。如果系统开启了减少动态效果，按空格播放。拖动时间轴可查看以下位置。

| 刻 | 观察内容 |
| --- | --- |
| 0–20 | 胸部起伏，两节颈部和头共同转向目标 |
| 42–77 | 双腿交替迈步，转身时六节尾巴依次跟上 |
| 105–118 | 左脚踩上四个模型像素的高差，身体随之抬高 |
| 122–146 | 从巡游切入咬击，随后恢复 |

[示例源文件](examples/plume_runner.py) 生成 `plume_runner.json`、`motion.json`、图集和预览。编辑动作配置后，可以单独重新生成预览。重新运行示例脚本会重写示例配置。

```powershell
python EntityStudio preview plume_runner --source EntityStudio/out/plume_runner/plume_runner.json --motion EntityStudio/out/plume_runner/motion.json --out EntityStudio/out/plume_runner
python EntityStudio export-runtime plume_runner --source EntityStudio/out/plume_runner/plume_runner.json --motion EntityStudio/out/plume_runner/motion.json --mode embedded --namespace fauna_demo --package dev.example.fauna --out EntityStudio/out/fauna_export --build
```

`export-runtime` 每次都需要新的输出目录。合并生成的 `src/main`，按生成的 README 注册渲染器。不要分发验证用的宿主 Jar。其他部署方式见[运行时导出](RUNTIME.md)。

## 给自己的模型叠加动作

在 game 目录先设置 `$env:PYTHONPATH = (Resolve-Path EntityStudio).Path`。下例使用示例中的骨骼。使用现有状态机时可改用 `Motion(base=已有配置)`。动作层在关键帧和状态过渡之后执行，足部解算最后执行。

```python
from entitystudio.motion import Motion
from entitystudio.preview import export
from examples.plume_runner import make

rig, _ = make()
legs = [[f"thigh_{s}", f"shin_{s}", f"foot_{s}"] for s in ("left", "right")]
m = Motion("idle", length=120)
m.breathe(["chest"], period=52, amplitude=0.65)
m.gait(legs, stride=2.6, amplitude=23, lift=26)
m.tail([f"tail_{i}" for i in range(1, 7)], amplitude=6, period=48, delay=3)
m.look_at(["neck_a", "neck_b", "head"], weights=[0.2, 0.3, 0.5])
m.foot_ik(legs, max_step=6, adjust_body=True)
m.sample(0, ground_speed=0, head_y_rotation=0, yaw_speed=0, ground={"foot_left": 0})
m.sample(40, ground_speed=4, head_y_rotation=35, yaw_speed=4)
m.sample(80, ground_speed=0, head_y_rotation=-20, yaw_speed=0, ground={"foot_left": 4})
m.sample(120, ground={"foot_left": 0})
export(rig.source, "EntityStudio/out/custom_motion", motion=m.document())
```

- 每秒 20 刻，每格 16 个模型像素，角度用度。预览中 `ground_speed` 用格每秒，`yaw_speed` 用度每刻。每个输入独立插值，采样区间外沿用最近值。用 `weight` 调强度，用 `states` 限定生效状态。
- `breathe` 默认沿 Y 轴平移。`wave` 可选 `x/y/z/pitch/yaw/roll`，`flap` 是绕 roll 轴的简写。周期和尾链延迟默认以刻计。尾链从根到尖必须逐节相连，`follow_turn=False` 可关闭转向跟随。
- `look_at` 读取头部相对身体的偏航和俯仰。默认限幅 65° 和 35°，再按归一化权重分给颈部和头。目标选择仍由宿主 AI 负责。
- `gait` 按累计移动距离推进，`stride` 为一周期对应的格数。四足模型可指定 `phases=[0,180,180,0]`。每条腿有髋、膝、足三节，只有单一子骨骼时可以只传髋名。
- `foot_ik` 在模型前后和上下构成的平面内解两段腿。按起始脚踝高度补偿地形高差，保留抬脚，允许用 `bend=-1` 反转屈膝方向。客户端按脚探测方块碰撞面并平滑高度，离地时暂停。复杂的横向跨步、大幅翻滚、超出腿长的高差可能仍有滑步或穿插。身体调整只改变根骨骼高度，不修改服务端碰撞箱、寻路或伤害。
- `preview.samples` 只驱动离线混合轨。Java 使用实时移动、头部朝向、转身速度和地形。宿主可通过 `StudioRenderer.motion(entity).input("floor.foot_left", 4)` 覆盖指定信号，调用 `clearInputs()` 恢复实时值。手动 `play` 单独播放一条动画，`resume` 返回状态机。

## 导入或修复动态 MoLang

新导入沿用 `import`，报告中的 `dynamicAxes` 统计动态分量。比如旋转 `[10, "math.sin(q.anim_time * 360) * 20", 15]` 会保留两个固定轴，另一个轴按时间求值。未知表达式仅将对应关键帧的该分量退回零，缩放退回一。警告给出动画、骨骼、通道、轴和秒数。要求无警告时给导入命令加 `--strict`。

已在本地登记的旧模型如仍保存着原始 GeckoLib 动画，可以直接修复副本。以下用 `my_dino` 代表本地实体短名。

```powershell
python EntityStudio repair-molang my_dino
python EntityStudio repair-molang my_dino --out EntityStudio/out/my_dino.fixed.json
python EntityStudio preview my_dino --source EntityStudio/out/my_dino.fixed.json --out EntityStudio/out/my_dino_preview
```

不带 `--out` 只输出报告。修复先核对原始文件摘要，只重算旧版明确标记为跳过的通道。`reprocessed` 表示已重算，仍不支持的公式见 `warnings`。已改动的非中性关键帧、不同长度或循环方式等会进入 `conflicts`。工具不会覆盖现有输出或写回实体目录。可将副本继续传给 `export-runtime --source`。

支持常见算术、比较、逻辑、三元条件和 `math.sin/cos/abs/clamp/lerp/min/max/pow` 等函数，三角函数使用度。常用输入包括 `query.anim_time`、`query.life_time`（秒）、`q.ground_speed`、`q.modified_distance_moved`、`q.limb_swing`、`q.head_y_rotation`、`q.is_on_ground`、`q.health`。可用同名的 `v.` 和 `variable.` 输入别名。完整列表见 [molang.py](entitystudio/molang.py)。暂不执行变量赋值、多语句脚本、自定义查询和外部控制器。

选择带动态分量的原始动画可操作 MoLang 滑块，也能调用 `window.EntityStudio.inputs({ground_speed: 4, head_y_rotation: 20})`。混合预览使用整刻采样的配置轨，修改混合环境请改 `preview.samples`。手工写入某骨骼的旋转、位移或缩放关键帧后，该组三轴以手工曲线为准。原始 GeckoLib 动画保存在编辑源中，新增动画导回 GeckoLib 时使用数值曲线。

## Java 动画的两种接入方式

有模型源码时可以提取常量参数的辅助调用。这里的映射方向为 Java 字段名到本地骨骼名。

```powershell
python EntityStudio java-motion my_dino Model.java --map tailBase=tail_1 --out EntityStudio/out/my_dino.motion.json
python EntityStudio preview my_dino --motion EntityStudio/out/my_dino.motion.json --out EntityStudio/out/my_dino_motion
```

工具识别 `walk`、`swing`、`flap`、`bob`、`chainSwing`、`chainFlap` 和 `chainWave`，生成可调的近似动作层。查看 `converted` 和 `unresolved` 的行号，`--strict` 会拒绝未能转换的已识别调用。工具不会执行 Java，也不推导条件分支、循环、继承和自定义数学逻辑。不同分支中互斥的动作需要自己指定 `states`。

复杂 Java 动画可由宿主接入生成的 `client.PoseRecorder`。把模型部件按本地骨骼名放入 `Map<String, ModelPart> parts`，在绑定姿势创建记录器，之后每个采样刻在 `setupAnim` 完成后记录一次。

```java
var recorder = new PoseRecorder(PoseRecorder.read(parts));
// 在每个采样刻调用一次，从 0 开始，严格递增
recorder.sample(relativeTick, PoseRecorder.read(parts));
// 采样结束后由宿主把字符串写入 capture.json
String json = recorder.json();
```

自定义骨骼也能直接提供 `Map<String, float[]>`，数组依次是 Minecraft 局部位置 XYZ、旋转 XYZ（弧度）、缩放 XYZ。起止至少相隔两刻，最多 1200 刻。录制只保留本次动作的姿态，无法恢复原有决策逻辑。

```powershell
python EntityStudio capture-clip my_dino capture.json --out EntityStudio/out/captured.json
python EntityStudio inspect my_dino
python EntityStudio add-clip my_dino recorded EntityStudio/out/captured.json --expect CURRENT_REVISION
```

把最后一行的 `CURRENT_REVISION` 换成上一步的 `summary.revision`。只有最后一行会追加到登记的实体。需要闭合循环时给 `capture-clip` 加 `--loop`，末帧会替换成首帧。
