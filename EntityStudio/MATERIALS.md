# 四距离对照、像素材质与联合采样

[返回 EntityStudio](README.md) · [已有战斗记录格式](TRACE.md) · [运行时 LOD](SHARED.md)

这些工具读取可移植的 `entitystudio/1` 源文件。原始实体、导入贴图和默认绘制器都保持原样。批量渲染使用本机 Chromium 的离线 WebGL 2，静态分析、绘制和纯数据采样只需要 Python 环境。以下命令在 `EntityStudio/` 目录执行，先按 README 安装并激活环境。统一入口可把 `python -m entitystudio` 换成 `mcstudio entity`。

## 用公开样例跑通

[样例脚本](examples/material_trial.py) 复制水晶螃蟹到一个新目录。它用公开动作重排出两段测试动作，用模拟挂点验证接口。A 在 `reef` 材质加散点，B 把散点移到 `jade`，可同时观察改善与退化。该样例只用于检查工具，没有使用项目方的模型或实机记录。

~~~powershell
python examples/material_trial.py --out out/trial
python -m entitystudio material-samples --out out/swatches
python -m entitystudio material-audit --source out/trial/A.json --settings out/trial/audit-A.json --out out/audit-A
python -m entitystudio material-audit --source out/trial/B.json --settings out/trial/audit-B.json --out out/audit-B
python -m entitystudio distance-review --source out/trial/A.json --plan examples/distance_trial.json --out out/baseline
python -m entitystudio distance-review --source out/trial/A.json --baseline out/baseline --variant out/trial/B.png --recipes out/trial/recipes.json --out out/paired
python -m entitystudio joint-pose --source out/trial/A.json --plan examples/refraction_joint.json --ticks 119 13 109 96 96.5 138 149 150 151 --images --out out/joint
~~~

输出目录需为新路径。CLI 在临时目录完成后一次发布，保留既有证据。上面的 `--source` 也能换成工作区实体 ID。每次运行返回 JSON，回执中的 `command` 是可重放的参数数组，`environment.componentRevision` 是当前模块 Python、JS、HTML 和 CSS 源码的内容摘要。`revision` 或 `sources` 记录实体源修订。报告内的文件名均相对于报告目录。

**反例**　把第一条审计命令的 `--settings` 改成 `out/trial/audit-B.json` 且指定新输出路径。工具会拒绝把 B 的绘制参数归到 A。对照时改动 B 的透明度、发光图、映射、骨骼或动作也会失败。若重复拍摄 A 的原始 PNG 与已存基线不一致，先排查源修订、渲染器和环境。

## 怎么读四距离报告

1. 打开 `index.html`，按采样顺序查看原图、骨骼挂点叠图、RGB 绝对差图。播放速度方便审阅，真实采样时刻以 tick 为准。点选像素会给出原尺寸坐标和反查命令。
2. Agent 先查 `summary.json` 的 `priority`、`B_higher`、`B_lower`，再按 `clip`、`tick`、`distance` 找 `index.json.frames` 中的记录，选择 `versions.A` 或 `versions.B`。`byMaterial` 按动作、距离、材质汇总变化，附可比区域数。`byClip` 保留无有效样本、弱点不可见和裁切的次数。
3. `sheet` 在相同 tick 按 5、15、30、60 格排列两行。`image` 始终保留原尺寸。`coverage.pixelSize` 是可见像素包围框，`watch` 统计指定骨骼组的可见像素。5 格画面触边时保留裁切结果，并附标有自动取景的 `overview`。该图不参与统计。完全不入镜或完全被遮挡时标记 `offscreenOrHidden`。触边是保守提示，无法据此判断出框部分的精确大小。
4. `temporal.peak` 包含当前和上一帧同一 UV 区域的一个代表像素。只对 `image` 原图使用 `pick`。同目录保留 `.ids.png`、`.uv.png`、`.frame.json` 和按哈希共享的 `faces-*.json`。工具会核对侧文件。图像坐标从左上角算起，单位为实际像素。

~~~powershell
python -m entitystudio pick out/paired/idle-00001-05-A.png 283 142
~~~

反查结果给出 `bone`、`box`、`face`、`path`、`rect`、`atlasPixel` 和 `facePixel`。自定义 UV 有 `sourcePixel` 和原始变换，支持负宽高、翻转、旋转和缩放。默认绘制器会返回图案、颜色、面索引和种子。外部绘制脚本可通过 `--recipes` 提供 `{"A":{"材质名":{...}},"B":{...}}`。缺少参数时 `authorRecipe` 留空，无法仅凭 PNG 恢复绘制程序。`seam=true` 表示采样落到面外，保留实际图集坐标，跳过源像素推断。

### 相机与复跑

[短计划](examples/distance_trial.json) 使用显式 tick。[完整计划](examples/distance_full.json) 对 `idle`、`walk`、`prism`、`stunned` 逐整数刻采样，含动作终点。`clips` 也接受 `"keys"`，采样关键帧、动作事件和相邻整数刻。每段可用严格递增的分数刻数组。长序列会产生较多 PNG，可先按动作分批检查。

| 参数 | 含义 |
| --- | --- |
| `size`、`fov` | 默认 960×540，垂直视场角 70° |
| `eyeHeight`、`targetHeight` | 相对起始脚点的相机和目标高度，单位格。默认眼高 1.62，目标与眼位同高 |
| `azimuth` | 以起始朝向为基准，0° 为正面，正值转向局部 +X |
| `movement` | 按动作名提供 `[{ "tick":0, "position":[0,64,0], "yaw":0 }]`。时刻间插值，朝向走最短弧。相机固定在起始坐标，`view.horizontal`、`view.distance` 分别记录当前水平和三维距离 |
| `lod` | `"full"` 使用完整模型。`"auto"` 使用编译器默认档位，也能填 [性能配置](SHARED.md)。按三维距离应用每个面的可见掩码，记录档位和实际方块数。动作按精确采样时刻计算，未模拟运行时动画降频 |
| `lighting`、`seed` | `day` 或 `night`。WebGL 使用固定的模型空间光照，无天气和随机粒子。种子记录绘制批次，实际绘制随机流由配方控制 |
| `watch` | 例如 `{"jaw":["mask"],"crystal":["spire_0"]}`。仅填模型中实际存在的骨骼名。`bones` 和 `sockets` 可限制姿态输出及叠图 |
| `skin` | 多张源贴图时填写允许修改的皮肤名。`--variant` 支持 B 的实体 JSON 或单张基础色 PNG。PNG 只在内存替换，必须保持尺寸和逐像素透明度 |
| `patch`、`protect` | 默认使用同一面的 4×4 图集像素区域。`patch=1` 严格对应单个纹素。保护区域在 A 上冻结，A/B 使用同一掩码 |

`--plan` 和 `--baseline` 互斥。只有 A 时可先导出展开的 `plan.json`，等 B 就绪后传 `--baseline` 指向 A 的目录。两版同时就绪时可用 `--plan ... --variant ...` 一次完成。每段动作每个距离的前两个采样点都重拍 A，保留 A/A 原图与差图。A/B 的只读验收范围是实体源文件和离线渲染配置，宿主逻辑、资源包和天气需由内容与实机组另行核对。

### 亮度波动怎么判读

每帧按可见的**部件面 ID 和面内 UV 分区**对齐，聚合同一分区投影到屏幕的亮度均值，再对两帧交集求绝对变化。`mean` 和 `p95` 分别表示均值与第 95 百分位。`lostOrOccluded` 及 `newOrUnaligned` 只计数，不当成闪烁。首帧、跨度大于 1 tick 的间断帧和零交集均不评分。A/B 同刻的面 ID 图、UV 图和 LOD 必须一致。

`change` 为 B 减 A。两帧差分使用两倍 A/A 最大通道差作为保守噪声界，超出后分别记 `B_higher` 或 `B_lower`。亮度还受法线、边缘抗锯齿和采样覆盖率影响。保留反例与样本数，特别检查 15 格的口器与弱点、30 格的甲片和 60 格的轮廓。可见像素数量不能证明玩家能识别前摇。最终可读性和实机表现留待使用者确认。

## 材质审计与绘制

`material-audit` 只读，输出 `audit.json`、`atlas.png`、`heat.png`、`faces.json` 和压缩的逐窗口记录 `windows.jsonl.gz`。相同 UV 岛计一次，`ids` 列出所有引用面。透明度低于 26/255 的像素按查看器阈值跳过。透明区、保护区、UV 留白和跨面接缝均不参与相邻比较。自定义映射在 `materials` 中列出绕过的默认颜色、图案和发光参数。若同一 UV 被多根骨骼复用，静态审计对共享岛采用保护并集。

`--settings` 接受 `sourceRevision`、`recipes`、`window` 和 `protect`。`recipes` 是当前版本按材质名提供的绘制参数。`window` 默认 8，步长为半窗，覆盖末端。`protect` 可含 `bones`、`materials`、`colors`、`border`、`atlas`、`skins`。矩形格式为 `[x,y,w,h]`，`skins` 按皮肤名给出原 PNG 像素范围。下面的配置会保护眼睛、一个高光像素和一圈面边缘。

~~~json
{"window":8,"protect":{"materials":["pupil"],"skins":{"study":[[2,3,1,1]]},"border":1}}
~~~

每项统计包括可见样本数、有效 RGB 色数、四邻域孤立点比例、相邻亮度差均值和差值至少 24 的边比例。热图红色表示局部最大亮度差，绿色标记孤立点。`priority` 结合孤立比例、高频比例和归一化亮度差排序，降低极小区域权重。适合找优先复查的位置，不能代替美术判断。

~~~python
from entitystudio import materials as m

recipe = m.parameters("carapace", seed=42, noise=0, perturb=0,
                      size=8, direction="horizontal", connectivity=4,
                      palette=["#104250", "#237c86", "#76ddbf"],
                      reserved=["#ffffff"], limit=4)
patch = m.paint((32, 24), recipe)
report = m.diagnose(patch, recipe)
if report["overLimit"] and report["canQuantize"]:
    reduced = m.quantize(patch, recipe)
~~~

`parameters` 展开预设与版本。`noise` 调整单像素亮度，`perturb` 调整整簇亮度，二者均可设零。`clusters` 为落笔次数，`size` 为单簇目标面积，边界或遮罩可能让簇变小。`cluster` 可单独生成连通坐标，支持 4/8 邻接和 `horizontal`、`vertical`、`diagonal`、`any` 四种方向。面积 1 可画单点。`paint` 接受 `base` 和同尺寸 L/1 模式的 `protect` 掩码，非零区域受保护。

`diagnose` 不改图。只有显式调用 `quantize` 才会缩减 RGB，优先保留保护色，其余按声明的色板顺序选取目标色。保留色超额则拒绝。`material-samples` 导出糖果、金属、皮肤、甲壳、骨骼五套小样及参数，并附纯色、散点、成簇、保护高光四个对照。

## 给联合时间轴的接口

[联合计划样例](examples/refraction_joint.json) 展示事件输入、动作段、锁定偏移和机位。调用方传入**已经解析好的整数事件表**。主时钟负责依赖关系，EntityStudio 只消费解析结果。示例中的固定时刻为离线夹具，正式调用时可用 `plan["events"] = dict(clock.events)` 并传入 `clockRevision`。省略修订时采用事件表的内容摘要。重绘 A/B 与开火改时请分开执行。

~~~python
from entitystudio.joint import JointSampler
from entitystudio.schema import read

source = read("out/trial/A.json")
plan = read("examples/refraction_joint.json")
sampler = JointSampler(source, plan)
report = sampler.batch([119, 13, 109, 96, 96.5])
frame = sampler.at(96)
throat = frame["sockets"]["throat"]["pos"]
~~~

- `segments` 从 0 开始连续衔接，边界取下一段，最终端点可查询。`markers` 把本地 marker 显式绑定到共享事件。固定动作端点和其余 marker，在锚点间分段线性换算姿态时间。倒序、冲突、未解析事件都会报错。动作 marker 保留原始局部刻和来源路径。
- `--ticks` 支持乱序和分数刻，`--range 94:98:0.5` 按步长取样，`--around` 追加事件前后各一刻。`--images` 另外输出同机位原图、带标签叠图及像素反查文件。默认只计算姿态，无需浏览器。
- 每帧分别记录 `sceneTick`、`skillTick`、`clipTick`、`poseTick`、`gameTime` 和 `partial`。窗口左闭右开。`bones` 与 `sockets` 的 `modelPx` 使用模型空间，`pos` 使用世界坐标，16 像素为一格。+Y 向上，+Z 向前，Minecraft yaw 正角转往 −X。`axes` 是右、上、前列向量。`at(t)` 额外返回按骨骼顺序排列的 `rig`，后三列以格/模型像素计。
- `camera` 只需世界空间 `eye`、`target` 和垂直 `fov`。投影以左上角为原点，默认 960×540，近裁面 0.05 格。`view.lens` 可直接供查看器使用。`reproject` 能将同一姿态投影到其他相机。
- 无筛选时返回全部骨骼与挂点，包括口器、喉部、核心和八个扣环。`lock` 在锁定时按根姿态和目标计算计划射线，`ray.source` 为 `planned`。各个特效挂点仍随姿态移动。射线起点、特效汇聚点和实际命中独立。
- `--capture` 接受 `{"clockRevision":"…","trace":{…}}`。`trace` 使用 [Combat Trace 输入](TRACE.md)，`animation` 填首段动作，观测按整次施法计时。源修订、时钟修订、角色、施法、维度和起始世界刻必须匹配。若包含服务端区域，在计划中用 `volume` 指定对应名称。实际伤害只取 `observations` 中的 `hits` 记录。未提供证据标为 `untested`，合成或缺少命中记录标为 `insufficient`，实际记录标为 `observed`，不推断零伤害或战斗通过。

把 `fire` 从 96 移到 100 时，由时间轴方一并解析出 113、123、131 等依赖事件。此时 `lance` 的原始第 96 刻姿态会出现在技能第 100 刻，138 仍切到下一动作。糖珠露出时刻从下一段自己的 marker 读取。可用 `python -m unittest tests.test_distance_review tests.test_materials` 检查这些边界。设置 `STUDIO_TEST_BROWSER=1` 可加跑浏览器重拍、LOD 和像素反查测试。
