# 对接 WorldStudio 固定试验场

[返回 EntityStudio](README.md) · [四距离报告](MATERIALS.md) · [WorldStudio 放置记录](../WorldStudio/ARENA.md) · [GameBridge 取帧](../GameBridge/TAKES.md)

`arena-handoff` 读取同目录的 `placement.json` 和 `report.json`，使用 `mcstudio.schedule/1` 已解析的事件。只读输入，不放置方块、不启动游戏。Python 可用 `entitystudio.arena_link.prepare(data, scene, review, clock, bindings)` 获得逐刻数据、四距离计划和联合动作计划。

## 复跑公开样例

在 MC Studio 根目录执行。`$schedule` 指向共享时间轴导出的场次文件，下面使用折光联调包的平地时钟。已拿到 01 的回传包时，也可以用其中的 `flat/schedule.json`。输出目录需为新路径。

~~~powershell
$schedule = "work/combat-p0-review/schedule.json"
mcstudio world arena examples/arena.json --case flat -o work/arena-plan
python EntityStudio/examples/material_trial.py --out work/arena-skins
mcstudio entity arena-handoff --source work/arena-skins/A.json --variant work/arena-skins/B.png --recipes work/arena-skins/recipes.json --arena work/arena-plan --schedule $schedule --plan EntityStudio/examples/arena_refraction.json --out work/arena-pair
~~~

单模块用 `python -m entitystudio arena-handoff`。只有 A 时省略 `--variant`。没有浏览器或只需要口器轨迹时，用 `--poses-only` 并省略 `--variant`、`--recipes`。地形和掩体场地只允许此模式，材质 A/A 与 A/B 只在没有掩体配方的 `flat` 对照场地进行。报告与放置修订、相机锚点、种子或维度不一致时会拒绝对接。`planned` 场地仅表示有设计坐标，回读失败的场地不能当基线。

## 挂点与动作

在 [绑定文件](examples/arena_refraction.json) 中用 `mouthSocket` 指定真实挂点名。这个样例把 `throat` 绑定到水晶螃蟹口部，用合成动作验证协议。换模型后请使用该模型实际提供的挂点和 marker。缺失挂点会报错，无默认偏移补位。

- `segments` 和 `windows` 使用 [joint-pose](MATERIALS.md) 的语义。`stop` 指向右端不含的结束事件。`shots` 可用 `"all"` 或事件名、技能刻组成的列表，`neighbors` 在每个指定时刻两侧补整数刻。`size` 为图像尺寸，`lod` 接受 `"auto"`、`"full"` 或编译器的优化参数。多张皮肤时明确填写 `skin`。
- `index.json` 的 `frames` 包含所有整数技能刻和指定的分数刻。`skillTick` 从施法开始，`clipTick` 从当前动作段开始，`poseTick` 是考虑 marker 改时后的动画采样刻。第 138 刻进入 `stunned` 第 0 刻。共享时钟把开火推迟到 100 时，原始第 96 刻的姿态会对应技能第 100 刻。
- `mouth.world`、`mouth.forward` 随动作变化。`mouth.screen` 以图像左上为原点，点在近裁面后时为 null，出框时保留画面外坐标。`mouth.deltaToBeamOrigin` 是挂点世界坐标减场地光束起点。`lock` 单独保留从 `beamOrigin` 指向 `aim` 的计划射线，不用移动口器替换服务器锁定点。
- `scene.cameras` 带原始观察者和 GameBridge 自由相机参数，`views` 带 EntityStudio 使用的镜头。水平距离按脚点量，渲染档位使用眼位到脚点的三维距离。直接使用世界坐标，避免重复旋转或平移。相机瞄准 `focus`，激光瞄准 `aim`，两者高度可能不同。

## LOD 证据

打开 `material/index.html` 看离线对照。`frames[].draws` 和 `lod60.json.offlineDraws` 来自 WebGL 模型颜色通道实际提交的绘制范围。`level` 从 0 开始，`calls`、`boxes`、`baseFaces` 分别为模型提交次数、方块数、基础面数。`visiblePixels` 是 ID 图中可见的主体像素。统计排除地面、参照玩家、ID 和 UV 通道。预览按精确姿态绘制，未模拟宿主着色器、地形遮挡和远距动画缓存。

`lod60.json.gameDraws` 只使用对应场次的客户端回传。未采到 60 格时为 `[]`，`gameStatus` 为 `unverified`。实机可能禁用简化或强制完整精度，因此禁止用预算表填回。场次分开导入，实际回传档位与预览不同也保留。

嵌入式渲染器的控制器可在新导出的 `Frame` 上注册一次性回调。基础网格提交后回调一次。被跳过的渲染不会触发，发光层不会重复触发。下面的 `recordDraw` 由宿主按角色、施法和客户端帧编号记录，禁止沿用上一帧的结果。

~~~java
frame.playAt(clip, poseTick).onBaseDraw(draw ->
    recordDraw(entity, draw.lod(), draw.clip(), draw.poseTick(), draw.packedLight(), draw.reused()));
~~~

自动动作的 `clip` 和 `poseTick` 可为 null。允许远处复用姿态时，`poseTick` 回传真正复用的时间，`reused` 为 true。`Frame.fullDetail()` 实际提交的档位为 0。该接口报告网格提交，屏幕可见性仍需帧缓冲或截图核对。

## 导入 GameBridge 记录

`--readback` 接受以下封装。`shot` 填入对应取帧记录的原始 `shot` 对象。下方变量由采集程序提供。用 `--poses-only --readback ...` 可以单独核对实机记录。

~~~python
envelope = {
    "format": "entitystudio.arena-draws/1",
    "placementRevision": placement["revision"],
    "clockRevision": schedule["revision"],
    "sourceRevision": actor_source_revision,
    "instance": schedule["instance"],
    "frames": [{"tick": skill_tick, "distance": 60, "shot": frame["shot"]}],
}
~~~

场次需要真实 actor、cast、dimension 和 startGameTime。核对实际世界刻、天气、日照、角色脚点、朝向、自由相机位置、yaw、pitch、FOV、分辨率与帧编号。使用 `shot.entities.subject.draw.feet` 的世界脚点，不能把 `subject.pos` 当绝对坐标。非标准渲染器缺少 `draw` 时，可在 `visual` 提供 `feet` 和 `bodyYaw`。`visual` 还需要带当帧的 `cast`、`skillTick`、`clip`、`localTick`、`partialTick`、`frame`、`renderedFrame`、`bridgeFrame`、`lod` 和 `packedLight`。可选 `poseTick` 与 `mouthWorld` 用于输出时间差和空间差。若启用了动作降频，记录仍保留原有偏差。

固定试验场的镜头可能有俯仰角。GameBridge 若使用水平相机模板，应先按放置记录配置相机并核对该模板的角度条件。跨场地、跨施法或不匹配的镜头不应混入成绩。
