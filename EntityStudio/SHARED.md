# 共享运行时与动作检查

在 game 目录使用配置好的 Studio Python 环境。以下示例只生成文件和编译验证宿主。示例中的水晶螃蟹和翠羽疾行龙使用同一份运行时，宿主仍控制实体类型、AI、战斗和网络同步。

## 导出与更新

```powershell
python EntityStudio/examples/plume_runner.py
python EntityStudio export-runtime --bundle EntityStudio/examples/shared_models.json --namespace fauna_demo --package dev.example.fauna --out EntityStudio/out/shared_demo --update --build
python EntityStudio export-runtime --bundle EntityStudio/examples/shared_models.json --namespace fauna_demo --package dev.example.fauna --out EntityStudio/out/shared_demo --update --strategy resources-only
```

[示例清单](examples/shared_models.json) 中的路径均相对清单文件。每个条目使用本地短名 `id`，可选 `source`、`motion`、`groups`、`performance`、`qa`。省略 source 时加载已登记的实体。Python 接口接受同结构的字典，source、motion 和 qa 可以是内存对象。

```python
from entitystudio.bundle import export_bundle

export_bundle(
    {"entities": [{"id": "rex", "source": rig.source,
                   "groups": {"crest": ["crown", "temple_l", "temple_r"]},
                   "performance": {"keep": ["head", "crown"]}}]},
    "fauna_demo", "dev.example.fauna", "generated/fauna", update=True,
)
```

| 策略 | 写入范围 |
| --- | --- |
| full | 共享 Java、模型、图集、动作、条件规则、验证工程和统计 |
| resources-only | 清单中的整批模型资源、换模规则和统计。更新时从清单移除的旧模型资源也会移除 |
| runtime-only | 更新 Java、Mixin 配置和验证工程，保留已有模型资源 |

重复导出用 `--update` 指向同一个工具输出目录。更新前检查命名空间、包名和已生成文件的摘要。检测到手改或未登记文件占用目标路径会停止。生成清单外的宿主代码会保留。建议把输出放到单独目录，通过 Gradle 导入生成的源码和资源，避免反复手工复制。

```gradle
sourceSets.main.java.srcDir('generated/fauna/src/main/java')
sourceSets.main.resources.srcDir('generated/fauna/src/main/resources')
```

只导入 `src/main`。`verify` 和验证 Jar 用于编译检查。原有单模型 [embedded、replace、standalone](RUNTIME.md) 仍可单独使用，单模型可传 `--groups groups.json`、`--optimize` 或 `--performance options.json`。MCP 提供 `entity_export_bundle` 和 `entity_motion_check`，限定本地已登记的实体。

## 宿主回调

共享模式的包名固定为 `<package>.entityrig`。在客户端注册渲染器事件内绑定宿主实体，控制器和业务逻辑放在宿主自己的源码目录。下面的 `MY_REX` 及其状态方法由宿主提供。

```java
StudioRenderer.bind(event, MY_REX.get(), "rex", (rex, partial, f) -> {
    f.playAt(rex.clip(), rex.phase(partial));
    f.visible("crest", rex.plates() > 0)
     .visible("temple_l", rex.plates() > 1)
     .deathFlip(false);
});
```

- 每次绘制创建独立 Frame。显示组中可以列出多根骨骼，隐藏父骨骼也会隐藏后代。组与单骨骼重复指定时，最后一次写入该骨骼的值生效。
- `playAt` 输入绝对动作刻，可带小数。宿主直接使用服务端同步进度，迟到客户端无需从头播放。循环动作对时长取余，非循环动作停在末帧。精确播放跳过自动混合与远景动画缓存。调用 `allowLodCadence()` 后可在远处复用同一个动画采样周期内的姿势。
- 不调用 `playAt` 时沿用控制器。可通过 `StudioRenderer.motion(entity, "rex")` 控制状态机。单模型的 bind 可省略模型名。Frame 可指定 `glow(false)`、`texture("modid:textures/entity/alternate.png")`、`packedLight(...)`、`flipDegrees(...)` 和 `fullDetail()`。自定义纹理须匹配原 UV。
- 服务端的 `RigPose` 只在访问 bone、socket、region 时求相应骨骼和祖先。同一实体同一姿态请复用同一个实例。可用 `solvedBones()` 查看已计算数量。服务端骨骼、时间轴和判定不经过客户端 LOD。

## 按实例换模

共享导出包含可选的客户端 Mixin。启用条件换模时在宿主 `META-INF/neoforge.mods.toml` 增加一次以下配置，文件名前缀改为导出命名空间。

```toml
[[mixins]]
config="fauna_demo.entitystudio.mixins.json"
```

同一个目标类型保留原渲染器注册。请勿再对该类型调用全局替换。示例清单只替换主世界未命名、未被牵引、没有骑乘关系的成年野生鸡。条件顺序按数组从前到后，第一条匹配生效。支持 dimension、baby、tamed、owned、named、leashed、passenger、vehicle 和 min_height_ratio。最后一项是实体当前高度与原始类型高度的最小比值，可用于初筛特殊形态。

自定义状态可用 `Coats.select(type, entity -> ...)` 代替该类型的规则。返回模型短名或 null，null 直接交回原渲染器及原附加层。调用 `Coats.select(type, null)` 恢复配置规则。`Coats.control("rex", controller)` 可给换模实例配置 Frame。换模表在 AddLayers 事件重建，条件按实例实时检查。第三方自定义蛋、驯服和变形状态需要按该 Mod 实际字段判断。与其他拦截同一渲染入口的 Mod 的兼容性留给宿主环境验证。

## 亚刻接触检查

```powershell
python EntityStudio motion-check --bundle EntityStudio/examples/shared_models.json --step 0.25 --tolerance 0.03 --preview-dir EntityStudio/out/review --out EntityStudio/out/review/report.json
python EntityStudio motion-check crystal_crab --clip slam --subtree hip_left_0 --floor 0 --step 0.25 --strict
```

`--source file.json` 可单独检查未登记的模型。打开预览目录下的 index.html，点击问题可跳到动作、小数刻和对应盒子。JSON 同时给出父链关键帧和每个动作最低点。检查仅报告问题，不改姿势、时长或战斗事件。输出 JSON 使用新文件名。默认报告每类问题按骨骼、盒子等合并后的峰值，`--strict` 有问题时返回 1。采样最深点只代表已检查的时刻，缩小步长能进一步定位。

每个模型可用 `qa` 配置，也可通过 `--config` 传 JSON。以下为水晶螃蟹的示意阈值。

```json
{
  "clips": ["walk","slam"],
  "subtrees": ["hip_left_0","hip_right_0"],
  "exclude": [{"clip":"slam","bone":"foot_left_0","start":15,"end":17}],
  "intersections": [["claw_left","shell"]],
  "plants": [{"clip":"walk","bone":"foot_left_0","start":1,"end":4,
              "point":[0,0,0],"velocity":[0,0],"tolerance":0.25}],
  "joins": [{"from":"walk","to":"slam","tolerance":2}],
  "maxSpeed": 8
}
```

- 坐标使用模型像素，时间使用刻。默认水平地面 Y=0，步长 0.25，容差 0.03。排除窗口只影响地面检查。可设置 `includeMotion: true` 并提供 motion 配置来额外检查离线混合轨。动态输入由混合轨的预览信号提供。
- 自相交只检查指定骨骼对，用分离轴检测有朝向的盒子。请避开正常嵌合的零件。脚步滑动检查支撑时间窗内指定局部点相对起点的水平位移。原地步行动画可提供预期的世界平移速度 [X,Z]，单位像素每刻。
- joins 比较前一个动作末帧与下一个动作首帧的角点距离，maxSpeed 检查相邻采样间的角点速度。实际播放有淡入淡出时，另检查混合轨。

## 性能计划

发光几何按图集中各面的遮罩分离。无发光面的盒子不参加发光层。额外优化默认关闭，设置 `"performance": true` 采用下面的试验预算，或使用对象覆盖配置。

```json
{"tiers":[[0,null,0],[24,200,20],[48,100,10],[80,45,5]],
 "keep":["head","crown"],"merge":true,"cull":true}
```

每档依次指定起始距离（格）、盒子预算和动画目标 Hz。首档保留全部候选盒子并跟随每帧。动画缓存以 20 TPS 为基准。自动 LOD 按表面积、发光和保护项排序。模型名中包含 crown、crest、eye、jaw、horn、warning、telegraph 的骨骼、显隐组、keep 以及挂点所在骨骼的主要部件优先。保护项超过预算时优先保留，报告标记 overBudget。特殊轮廓或预警请显式加入 keep。

静态合并限定无独立动作、无旋转、无挂点且未受保护的叶骨骼，只改渲染几何。隐藏面仅在同一骨骼内、被单个不透明盒子完整遮盖时剔除，并在每个 LOD 重新判断。若宿主换肤会把原本不透明的面变透明，建议设置 `"cull": false`。performance.json 给出各档面数、盒子数、三角形估算、合并部件和挂点父链。GameBridge 基准测试（相邻仓库 `GameBridge/BENCHMARK.md`） 用于测量游戏实际开销。

## 交给使用者的验收重点

1. 同屏放置两只相同类型的 Boss，交替渲染并切换骨冠状态。让第二客户端在动作中途进入，核对绝对动作刻和自定义倒地。
2. 对同一类型同时放置成年和幼年个体，反复命名、牵引、切换维度、重载资源。条件失效时应恢复原模型和原附加层。
3. 在 24、48、80 格两侧来回移动。检查剪影、眼睛、预警和骨骼显隐，尤其留意报告中 overBudget 的档位。对比未开启 LOD 的输出时保持场地、镜头和 AI 开关一致。
