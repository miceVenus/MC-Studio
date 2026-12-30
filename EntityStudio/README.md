# EntityStudio

[返回 MC Studio](../README.md) · [统一 Agent 接入](../docs/agents.md)

已安装整套工具时，可在 MC Studio 根目录运行 `mcstudio entity validate crystal_crab --strict`。下文的单模块安装步骤可跳过，`.\.venv\Scripts\python` 可换成已激活环境里的 `python`。

用 Python SDK 或命令行为 Minecraft Java 1.21.1 / NeoForge 21.1.268 设计实体。编辑骨骼、模型、纹理和动画，在本地检查玩家视角与判定范围，再导出独立 Mod 或嵌入宿主工程的 Java 运行时。

[四距离对照、像素材质与联合采样](MATERIALS.md) · [移动攻击联合检查](TRACE.md) · [第一人称检查与性能](COMBAT.md) · [共享运行时与 LOD](SHARED.md) · [程序化动作](PROCEDURAL.md) · [运行时导出](RUNTIME.md) · [接口约定](entitystudio/handoff.md)

## 从水晶螃蟹开始

需要 Python 3.11 或更高版本。先在`EntityStudio/` 目录运行。离线创作与导出无需启动游戏或安装其他 Studio。

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -e .
.\.venv\Scripts\python -m entitystudio validate crystal_crab --strict
.\.venv\Scripts\python -m entitystudio preview crystal_crab
.\.venv\Scripts\python -m entitystudio combat-view crystal_crab --clip slam
```

打开 `out/crystal_crab/index.html` 查看三维模型，或使用 `combat-view` 输出的报告路径检查贴近战斗时的遮挡。样例源文件在 [entities/crystal_crab.json](entities/crystal_crab.json)。[混合动画配置](examples/crab_motion.json) 可以传给 `preview crystal_crab --motion examples/crab_motion.json`。

要检查远处的细节和运动闪烁，可以先跑公开的水晶螃蟹材质样例。以下命令在已安装 EntityStudio 的环境中执行，输出目录需为新路径。

```powershell
python examples/material_trial.py --out out/trial
python -m entitystudio distance-review --source out/trial/A.json --variant out/trial/B.png --plan examples/distance_trial.json --recipes out/trial/recipes.json --out out/paired
```

打开 `out/paired/index.html` 同步查看 5、15、30、60 格下的 A/B 原图、叠图和差异。Agent 可以先读 `summary.json`，再从问题帧反查骨骼、面与源贴图坐标。[操作指南](MATERIALS.md) 还包括 `material-audit`、`material-samples` 和 `joint-pose`，以及如何接入共享时间轴和外部观测。

接入固定试验场时，用 [arena-handoff](ARENA.md) 读取 WorldStudio 的放置记录和 MC Studio 的共享时钟。它会逐刻导出口器世界坐标，沿用四个机位，单列 60 格的 WebGL 提交记录和客户端 LOD 回读。

新建和导入的实体保存在 `entities/`。为了避免误传内嵌贴图，Git 默认只跟踪随仓库提供的示例。请为自己的模型单独备份或纳入项目版本管理。

| 要完成的工作 | 需要准备 |
| --- | --- |
| 编辑模型、生成 HTML、导出资源与 Java 源码 | 本仓库及其 Python 依赖 |
| 在浏览器查看模型、录制动画和批量截图 | WebGL 2 浏览器，批量截图可通过 `ENTITYSTUDIO_BROWSER` 指定 Chromium |
| 构建 Mod 或读取编译模型 | JDK 21，构建器首次缺缓存时加 `--online` |
| 实机验证、MCP、性能对照 | 平级的 GameBridge 仓库和本地游戏环境 |

## 第一次打开

用支持 WebGL 2 的桌面浏览器打开本地 `index.html`。页面内嵌模型和贴图，可以离线使用。默认停在潮汐重击的第 24 刻。点橙色战斗事件跳帧，点侧栏信号查看挂点，勾选图层后可用下拉框筛选单个区域。单击模型表面会高亮骨骼和被选中的方块，侧栏显示材质和源路径。按空格播放或暂停，用左右方向键逐刻查看。点击“导出事件”可下载全部动作的时间轴定义。

页面用于审阅。持久修改通过 Agent 或命令行写入 [实体源文件](entities/crystal_crab.json)，重新生成预览后刷新页面。浏览器下载的普通截图只含图像，供 Agent 反查的带索引图片用下面的 `render`、`sheet` 或 `compare` 生成。

下文用 `game` 表示各仓库的共同父目录，文件夹名保留 `EntityStudio`、`GameBridge` 和 `BattleStudio`。联动时从该目录运行 `python GameBridge setup` 可建立共享 Python 环境。生成图片和录像需要本机 Chrome、Edge 或 Chromium，可通过 `ENTITYSTUDIO_BROWSER` 指定可执行文件。构建游戏模组和读取 .class 需要 JDK 21，可设置 `JDK21_HOME`。构建默认使用 Gradle 离线缓存，首次没有缓存时使用 `python EntityStudio build --online`。

~~~powershell
python EntityStudio list
python EntityStudio validate crystal_crab --strict
python EntityStudio preview crystal_crab
python EntityStudio handoff crystal_crab
python EntityStudio handoff-check EntityStudio/out/crystal_crab/handoff/interface.zip --require-baked
python EntityStudio build
~~~

`build` 会检查 JAR 里的清单和源文件版本，JSON 返回值里的 `release` 是可安装包。主目录有多个实体时会把它们打进同一个 `entitystudio-catalog-1.21.1.jar`。不要把同一模组的多个构建同时放进游戏。普通游戏运行不需要 GameBridge、Python 或 GeckoLib。更改已加载的注册信息后重新构建并重启游戏。

## 水晶螃蟹的两种重击

在测试世界执行 `/summon entitystudio:crystal_crab ~ ~ ~`。自然生成在夜间沙滩，普通形态受击后反击。祭坛由中心的錾制砂岩和四个水平方向的海晶石组成，拿紫水晶碎片对中心使用可召唤守卫。半血转阶段，正在执行的攻击保持原来的参数。

| 动作 | 用法 | 战斗时间 |
| --- | --- | --- |
| `slam` | 默认反击 | 常态第 16 刻命中，共 36 刻。二阶段第 12 刻命中，共 30 刻 |
| `tidal_crush` | 附加技能，供宿主 Mod 或实验室主动调用 | 第 8 刻锁定，第 16 刻预警，第 24 刻按右钳扫掠判定伤害，第 28 刻额外击退，第 40 刻结束 |

角色的游戏逻辑可在服务端调用现有入口。这里的 `level`、`feet` 和 `target` 分别是 `ServerLevel`、世界格坐标 `Vec3` 和目标 `LivingEntity`。调用方负责选择关卡和刷新时机。

~~~java
EntityStudio.spawn(level, "entitystudio:crystal_crab", feet, yaw).ifPresent(mob -> {
    mob.enableBoss();
    mob.tryCast("tidal_crush", target, false);
});
~~~

`tryCast` 检查目标、射程和冷却，返回是否开始施法。非战斗动作使用 `mob.playOnce("reef_salute")`，需先添加该动作并构建。它在原地播放一遍，不能打断正在进行的技能。宿主 Mod 自行决定出场、受击等触发条件。Java API 位于 `dev.entitystudio`。

## Agent 如何检查动作

~~~powershell
python EntityStudio bones crystal_crab --bone claw_right
python EntityStudio timeline crystal_crab --clip tidal_crush
python EntityStudio sample crystal_crab --clip tidal_crush --tick 24 --point -1.5 0.9 3.65
python EntityStudio trail crystal_crab --clip tidal_crush --socket right_claw_tip --start 20 --end 24 --step 0.2
python EntityStudio render crystal_crab --clip tidal_crush --tick 24 --layers circle player --size 1280x854
python EntityStudio pick EntityStudio/out/crystal_crab/review/tidal_crush-24-angle.png 600 680
python EntityStudio sheet crystal_crab --clip tidal_crush --views front angle side top --ticks 8 24 --cols 4
python EntityStudio compare crystal_crab --clip tidal_crush --tick 24 --before-tick 8
python EntityStudio loop crystal_crab --clip tidal_crush --layers circle --repeats 3
~~~

- `pick` 以 PNG 左上角为原点。示例中的像素落在 `claw_right` 的 `bones.23.boxes.10`。保留同名的 `.ids.png` 和 `.frame.json`。反查读取可见实体表面，忽略辅助线、地板和尺寸假人。压缩、裁剪或覆盖图像后应重新生成索引。
- `sheet` 默认取事件刻和首尾帧。用 `--all-keys` 取骨骼键，数量过多时按 `--ticks` 分组。`compare --before <完整旧版本号>` 可从历史记录对照修改前后，亦可传另一个实体 ID。两边共用相机。默认输出 MP4，`loop --out 文件名.gif` 输出可循环 GIF。录像无音频。
- `--layers` 可组合 `circle regions anchors trail rig bounds player dark`。通过 `--socket`、`--bone` 或 `--volume` 检查指定对象。未绑定单个挂点时，运动轨迹显示当前动作有关联区域的挂点。播放 `slam` 时加 `--stage 2` 可检查二阶段。
- `sample` 和 `trail` 可指定 `--origin X Y Z --yaw 角度 --aim X Y Z`。离线判定只做几何检查。游戏里的视线、受击无敌、阵营及最终伤害由服务端决定。

## 用 Agent 追加动作

`entitystudio/1` 是编辑源格式。轴心相对父骨骼，1 格等于 16 像素，+Y 向上，+Z 朝前。关键帧为 `[刻, dx, dy, dz, rx, ry, rz]`，末尾可加三个缩放值。动作可选平滑或线性插值。先用 `inspect` 取得当前版本号。写入前检查 `--expect`，整批修改通过结构和贴图检查才会保存。以下示例先复制到临时工作区，主工程保持原样。

~~~powershell
$previousHome = $env:ENTITYSTUDIO_HOME
$env:ENTITYSTUDIO_HOME = Join-Path $env:TEMP ("entity-demo-" + [guid]::NewGuid().ToString("N"))
try {
    $dir = New-Item -ItemType Directory -Path (Join-Path $env:ENTITYSTUDIO_HOME "entities")
    Copy-Item -LiteralPath EntityStudio/entities/crystal_crab.json -Destination $dir.FullName
    $rev = (python EntityStudio inspect crystal_crab | ConvertFrom-Json).summary.revision
    $added = python EntityStudio edit crystal_crab EntityStudio/examples/add_claw_action.json --expect $rev | ConvertFrom-Json
    python EntityStudio preview crystal_crab
    python EntityStudio render crystal_crab --clip reef_salute --tick 16 --socket salute_tip --layers trail
    python EntityStudio restore crystal_crab $rev --expect $added.revision
}
finally {
    $env:ENTITYSTUDIO_HOME = $previousHome
}
~~~

[编辑示例](examples/add_claw_action.json) 演示怎样添加抬钳动作、骨骼挂点、扫掠和一个表现信号。`clip` 可以用 `copy` 克隆动作曲线，`key` 按刻更新位移、旋转或缩放，`socket` 和 `volume` 按名字写入完整定义，`cue` 按 ID 添加或替换表现事件，`uncue` 移除事件。`combat` 一次设置六个关键时刻，形如 `{"op":"combat","clip":"tidal_crush","ticks":[0,8,16,24,28,40],"volume":"dive"}`。同刻事件按列表顺序执行。当前内置战斗动作每次有一个伤害结算点，可在同一动作的任意时刻放置多个表现标记。区域类型和服务端采样见[接口约定](entitystudio/handoff.md)。

已有完整曲线可用 `add-clip 实体名 新动作名 曲线.json --expect 版本`。调整现有字段可用 `patch`。调整主攻击用 `retime --impact 目标命中刻 --duration 新总长`，会同步调整事件和有效窗口。历史保存在 `.local/revisions`。脚本化生成可参考 [Python 创作示例](examples/crystal_crab.py)。

## 导入、拆件与复用

使用你有权复用的本地资产。CLI 可直接读取目录、ZIP、JAR、模型 JSON 或 Java 文件。直接传模型文件时只在同级目录寻找配套资源，目录和压缩包使用内部相对路径。先扫描，再预检。下面路径为占位示例。

~~~powershell
python EntityStudio scan EntityStudio/inbox/my_mod.jar
python EntityStudio import EntityStudio/inbox/my_mod.jar garden_king --dry-run --model assets/garden/geo/king.geo.json --texture assets/garden/textures/entity/king.png --animation assets/garden/animations/king.animation.json
~~~

确认资源与警告后去掉 `--dry-run` 创建新源文件，已有 ID 不会被覆盖。普通外部模型初始状态为被动、不加入自然刷新、没有掉落、默认攻击伤害为 0。需要作者补充游戏规则和实际碰撞箱。导入已有 EntityStudio JAR 时保留其模型及原有战斗定义，同时关闭自然生成和祭坛配方，避免和原实体争用。

- **GeckoLib** 支持多级立方体骨骼、旋转方块、镜像、逐面 UV、定位点、PNG 和可选发光图。用 `--geometry` 选择同一文件中的模型，用 `--glow` 指定发光图。数值曲线按每秒 20 刻烘焙。常用 MoLang 表达式逐轴求值，未知表达式只回退对应分量。复杂缓动、定制查询及多控制器逻辑仍有兼容限制。查看 `warnings`，需要无警告再接受时加 `--strict`。原始模型、贴图和旧动画保存在编辑源里。转换参考 [GeckoLib 1.21.1 的模型烘焙](https://github.com/bernie-g/geckolib/blob/1.21.1/common/src/main/java/software/bernie/geckolib/loading/object/BakedModelFactory.java)及[动画读取逻辑](https://github.com/bernie-g/geckolib/blob/1.21.1/common/src/main/java/software/bernie/geckolib/loading/json/typeadapter/BakedAnimationsAdapter.java)。
- **Java** 仅分析静态常量构造的 `MeshDefinition`、`CubeListBuilder`、`PartPose` 等常见模式。传 `--method createBodyLayer` 可指定工厂方法。对 .class 使用 JDK 的 `javap` 读取指令，遇到分支、混淆、外部参数或未知方法可能失败。不会执行传入 Mod 的代码，也不会恢复任意 `setupAnim` 或自定义渲染逻辑。
- **拆件** 默认导出整棵子树。用 `--single` 仅取当前骨骼，用 `--boxes 1 2` 指定从 0 开始的方块索引。组件携带相关材质、贴图、动作、挂点和区域。挂接后同名动作按目标时长重采样，`--map 来源=目标` 指定动作映射，`--new-clips` 可创建缺少的动作，`--signals` 可带入有关联的表现信号。不会自动复制来源实体的战斗逻辑。源资产若含共享大图，组件内会保留该大图。
- **追加动画** 在导入的模型上添加新动作，`export-gecko` 输出含原模型、原 PNG 和合并后动画定义的资源 ZIP。只有原模型已有的骨骼可作为输出动画目标。重名动作会被拒绝。需要在宿主的 GeckoLib 控制器里调用新动作。导出不会重写原 JAR，也不会自动改动原 Mod 的 AI 和控制器。

~~~powershell
python EntityStudio extract crystal_crab claw_right
$rev = (python EntityStudio inspect garden_king | ConvertFrom-Json).summary.revision
python EntityStudio attach garden_king EntityStudio/out/crystal_crab/parts/claw_right.part.json --parent body --prefix reef_ --pivot -12 8 0 --expect $rev
python EntityStudio export-gecko garden_king --clip entrance=animation.king.entrance
~~~

示例假设存在目标骨骼 `body` 和已写好的 `entrance` 曲线。临时挂接的右钳不会写入原 GeckoLib 模型。若希望实际使用改过几何的版本，用 EntityStudio 的运行包。

## 交换包、实机验证与卸载

导出 `handoff` 后，`handoff-check` 会逐个核对成员、摘要、事件引用、阶段和姿态。默认导出逐刻姿态，`--no-bake` 适用于能自行采样的调用方。无烘焙包用于必须逐刻对照的流程时请传 `--require-baked`，避免把空姿态当成已校验。预警的未来命中区域在独立的 `contacts.json` 中。

在游戏中监听 NeoForge 的 `StudioCueEvent` 与 `StudioInterruptEvent`。同一施法按实体 UUID、cast 和 clip 管理，逐事件再加 cue ID。第一个事件的阶段取自起手快照。主动取消用 `cancelCast()`，替换技能用 `switchCast(clip,target)`，新动作与目标通过检查后才切换。卸载仅停止本次表现，保留服务端动作、目标与已经命中的对象用于读档，真正的取消、死亡或移除才清空本次施法。正式运行无需安装 GameBridge。

## 接入 MCP 和实机验收

以 `python GameBridge --name lab mcp` 启动本地 stdio 服务。无需启动游戏即可执行资源、编辑和视觉工具。MCP 导入限定在 `EntityStudio/inbox`，图片反查使用渲染返回的 `artifact` 文件名。

| 工作 | MCP 工具 |
| --- | --- |
| 读模型与拆件 | `entity_scan`、`entity_import`、`entity_bones`、`entity_extract`、`entity_attach` |
| 设计与回滚 | `entity_read`、`entity_edit`、`entity_add_clip`、`entity_patch`、`entity_restore` |
| 核对战斗 | `entity_timeline`、`entity_sample`、`entity_trail`、`entity_verify`、`entity_verify_all` |
| 视觉反馈 | `entity_preview`、`entity_render`、`entity_sheet`、`entity_pick`、`entity_compare`、`entity_loop` |
| 输出 | `entity_export_gecko`、`entity_handoff`、`entity_handoff_check` |

本地验收使用同级 GameBridge 提供的干净实验实例。运行 `doctor` 可查看当前 1.21.1 启动器资源配置。下列测试创建隔离存档，只装 GameBridge 和 EntityStudio。

~~~powershell
python GameBridge doctor
python BattleStudio demo BattleStudio/scenarios/entity_timeline.json --record TIDE-01
python BattleStudio restart-test --after-hit
~~~

已启动的实验室里，可在有 `crab` 和 `Diver` 的冻结场景使用以下命令。实验室脚本玩家出生后有原版保护期，示例场景会先推进 62 刻。

~~~powershell
python GameBridge --name lab plugin plugin=entitystudio action=cast id=crab target=Diver clip=tidal_crush
python GameBridge --name lab step 24
python GameBridge --name lab plugin plugin=entitystudio action=probe id=crab socket=right_claw_tip volume=dive
python EntityStudio verify crystal_crab --clip tidal_crush --actor crab --name lab
~~~

## 检查转身、冲锋和玩家碰撞箱

在 MC Studio 根目录运行下面的命令，检查水晶螃蟹移动 3 格并转身 60° 时右钳的轨迹。样例包含四条玩家轨迹和 63 个固定站位。打开返回的 `report`，可拖动时间轴、切换玩家、查看站位热力图和跳到最大偏移帧。

~~~powershell
mcstudio entity combat-trace crystal_crab --plan EntityStudio/examples/turning_charge.yaml
~~~

这是一组离线模拟轨迹。模型接触、攻击区覆盖和真实结算分开显示，未提供的实机结果会保留为未知。可重复传入 `--capture` 合并同一次施法的记录。详见[计划格式、报告解读和 Java 接口](TRACE.md)。

## 一次核对所有挂点与扫掠

下列命令在新测试世界里放置朝西的实体。脚底位置和朝向从运行时获取。核对期间不改变场地，也不推进游戏时钟。

~~~powershell
python GameBridge --name rig start --entities
python GameBridge --name rig reset style=flat
python GameBridge --name rig spawn id=crab type=entitystudio:crystal_crab ai=false 'pos=[0,0,0]' yaw=90
python GameBridge --name rig step 2
python EntityStudio verify crystal_crab --actor crab --name rig --clip slam --stage 2 --ticks 0 12 16 30
python EntityStudio verify crystal_crab --actor crab --name rig --all-clips --out EntityStudio/out/crystal_crab/validation/poses-all.json
python GameBridge --name rig stop
~~~

单动作传本次施法刻。全量核对含全部原动作和已配置的二阶段，不能与 `--ticks`、`--clip` 或 `--stage` 混用。结果含运行库摘要、模拟时钟、逐动作最大误差和对应原动画刻。仅核对成功才更新输出。探针用排程后的原动画刻查询 Java 姿态。实际技能触发时间可通过 BattleStudio 的事件追踪核对。

### 样件打包

演示包由用户在本地生成。需要游戏内记录的打包步骤依赖 GameBridge 与 BattleStudio，额外特效需要兼容的 VFXStudio 运行包。

复现打包前保留这里的预览、拆件、视觉反馈输出和接口包。对同一实体构建运行带录像的 `entity_timeline.json`、`crystal_crab.json`、命中前及命中后两次 `restart-test`。把这四个报告的父目录作为参数交给 `python EntityStudio/examples/package_crab.py`。程序读取上面生成的 `poses-all.json`，也可用 `--pose-report` 指定其他位置。测试过的 JAR、实体修订、阶段帧数或报告不匹配时，原演示包保持不变。

## 离线测试

以下命令运行离线测试。资源往返测试用自制水晶螃蟹生成 GeckoLib 数据和 Java 钳子样本，`--compiled` 只编译这个自带样本。请先运行一次 `python EntityStudio build` 准备编译依赖。

~~~powershell
$env:STUDIO_TEST_BROWSER = "1"
& .\GameBridge\.local\venv\Scripts\python.exe -m unittest discover -s EntityStudio/tests -v
& .\GameBridge\.local\venv\Scripts\python.exe EntityStudio/examples/resource_roundtrip.py --compiled --render
~~~

## Studio 系列

| 工具 | 用途 |
| --- | --- |
| GameBridge | 控制隔离的游戏客户端，记录输入、世界状态与性能 |
| EntityStudio | 制作实体模型、贴图、动画、挂点和 Java 运行时 |
| BattleStudio | 执行战斗场景，分析伤害、回放与实验报告 |
| BlockStudio | 设计方块建筑，导出结构、坐标标记与分片 |
| VFXStudio | 设计战斗特效与时间轴，衔接骨骼挂点和技能事件 |
| WorldStudio | 设计地形和世界生成规则，检查场景空间 |

各工具分别维护。BlockStudio、VFXStudio 和 WorldStudio 也计划开源，当前仓库不包含它们的源码或运行包。

## 参与与许可

[贡献指南](CONTRIBUTING.md) · [安全问题](SECURITY.md) · [MIT 许可证](LICENSE) · [第三方说明](THIRD_PARTY_NOTICES.md)

本项目是独立开发的 Minecraft 社区工具，与 Mojang 或 Microsoft 无官方关联。
