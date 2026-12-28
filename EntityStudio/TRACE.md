# 移动攻击联合检查

`combat-trace` 用同一条世界时间轴对齐攻击骨骼、技能挂点、攻击判定区、玩家碰撞箱和可选的实机记录。它可以分析一次转身冲锋，不修改模型、世界、AI 或已有的伤害逻辑。

## 跑一次离线对照

在 MC Studio 根目录运行。单独安装 EntityStudio 时可改用 `python -m entitystudio`，并按当前目录调整文件路径。

~~~powershell
mcstudio entity combat-trace crystal_crab --plan EntityStudio/examples/turning_charge.yaml
mcstudio entity combat-trace crystal_crab --plan EntityStudio/examples/turning_charge.yaml --capture EntityStudio/examples/trace_evidence.json
~~~

第一条使用[模拟冲锋](examples/turning_charge.yaml)。第二条另加载[模拟的服务端和特效记录](examples/trace_evidence.json)，用于演示差异定位。示例的 `synthetic` 标志会显示在报告里。水晶螃蟹内置施法原本会停步，这些数据不代表实机伤害。

将短名换成 `--source 路径.json` 可以检查未加入工作区的源文件。默认在 EntityStudio 输出目录创建独立报告，也可用 `--out 新文件夹` 指定空闲路径。命令返回 JSON，成功生成报告的退出码为 0。加 `--strict` 后发现差异或证据警告返回 1，报告照常写入。无效输入返回 2。

| 文件 | 如何使用 |
| --- | --- |
| `index.html` | 离线三维回放。拖动旋转，滚轮缩放，空格播放，方向键逐帧，点击热力图切换玩家 |
| `results.json` | 包含源修订、帧、世界姿态、挂点速度、观察记录、差异区间和每位玩家的摘要 |
| `contacts.csv` | 每位玩家每个采样点一行。空白代表缺失或不适用，布尔值代表几何结果 |

## 阅读结果

先选玩家，再看三个时间。以样例的 `front` 为例，几何扫掠约在第 22.153 刻进入玩家碰撞箱，模型首次采样接触在第 22.75 刻，伤害事件安排在第 24 刻。只有另外导入命中记录后，才能知道结算结果。

- `firstModel` 表示所选骨骼的模型方块首次接触玩家。每个方块按完整骨骼矩阵变换，使用分离轴检测旋转和缩放后的几何体，包含边界相切。回放采用材质基础色，忽略透明纹理和宿主自定义渲染层。
- `firstRegion` 表示所选判定策略首次覆盖玩家。`delay` 等于覆盖时间减去模型首次接触时间，负数表示判定先到。模型接触仍按帧采样，增大 `substeps` 可减小可能漏掉的接触区间。
- `firstServerHit` 只来自导入的 `hit`。`damageCue` 表示时间轴安排了结算。视线、阵营、无敌帧、格挡与额外伤害由宿主决定。没有记录时不推断真实伤害。
- `outcomeDiff` 标出所选策略判定在外但记录为命中，或策略判定在内但服务端明确记录为区域外或高度不符的玩家帧。请复核事件时间与实际的宿主策略。免疫、掩体、格挡和普通拒绝不会触发该项。
- `modelOnly` 和 `volumeOnly` 按玩家分别合并相邻差异帧。对同步扫掠，会记住历史窗口中已采到的模型接触。其他策略对照当前帧。一个攻击可以故意比武器更宽，报告中的差异需要按设计目标判断。
- `worstPath.tick` 是执行扫掠的时刻，`pathTick` 是偏差最大的历史时刻。`distance` 比较同一挂点分别套用当前根姿态和历史根姿态的位置。示例第 24 刻回看第 20 刻时约差 1.969 格。这不等于实际漏判距离。
- `serverGeometryDiff` 统计外部区域和本地轨迹对玩家整箱的覆盖结论不同的玩家数。`serverShapeDiff` 统计形状类型、有效窗口、尺寸或轨迹差异帧。扫掠轨迹误差取两条路径顶点到另一条折线的最大距离，允许不同的采样密度。挂点、骨骼关节和跟随特效的空间误差独立计算。

## 编写计划

YAML 或 JSON 均可。时间从施法开始的第 0 刻计算，空间单位是世界格，Y 向上，身体偏航角用度表示。0° 朝 +Z，90° 朝 −X。所有输入先统一坐标原点，尤其注意 GameBridge 的实验场相对坐标。

~~~yaml
animation: tidal_crush
movement:
  - {tick: 20, position: [0, 0, 0], yaw: 0}
  - {tick: 24, position: [0, 0, 3], yaw: 60}
attack:
  volume: dive
  bones: [claw_right]
  children: true
  sockets: [right_palm]
  window: [20, 24]
  policy: swept
player:
  id: front
  position: [-3.5, 0, 4.45]
sampling: {substeps: 8}
tolerance: 0.1
~~~

- `movement` 提供脚底位置、身体偏航角和可选的世界目标点 `aim`，按刻严格递增。位置线性插值，偏航走最短弧。转身超过 180° 时补中间点。超出轨迹范围时保持端点。缺省根姿态在原点、朝 +Z。锁定地面落点时，在所有关键帧写入同一个 `aim`。缺少目标点时按朝向及最大射程估计。
- `stage`、`hit` 和 `duration` 沿用技能排程。计划与观测使用游戏刻，`poseTick`、区域起止和扫掠历史使用原动画刻。历史采样反向映射到对应的游戏时刻再读取世界姿态。窗口为闭区间，默认取区域有效范围。指定局部窗口可能遗漏窗口之前的模型接触。
- `attack.volume` 缺省取伤害事件绑定的区域。无绑定的旧技能使用 `$default`，按锁定圆心、攻击半径和垂直距离生成诊断圆柱。可显式指定其他区域进行对照。每次分析一个区域，多角或双武器可用多个骨骼，独立判定区分别运行。
- `bones` 缺省取挂点父骨骼。对 `$root`、`$aim` 或默认攻击需指定实际参与攻击的骨骼。默认包含所有子骨骼，`children: false` 仅检查列出的骨骼。`sockets` 可追加任意已声明的技能挂点。
- 使用 `player` 或 `players`。每个玩家提供唯一的 `id`、固定 `position` 或按刻递增的 `movement`。站立、潜行、游泳分别写作 `standing`、`crouching`、`swimming`，默认宽 0.6，高 1.8、1.5、0.6。姿态在指定刻切换。跳跃、落地、潜水由脚底高度关键帧描述，不执行游戏物理。也可以直接提供 `box: [minX,minY,minZ,maxX,maxY,maxZ]`，实测盒子的六个分量分别插值。同一玩家不混用两种轨迹。
- `grid` 可单独使用或追加。给出左上角脚底 `origin`、列数 `nx`、行数 `nz`、间距 `spacing` 和可选 `pose`。合计最多 512 位玩家。热力图汇总整个窗口，时间条反映所选玩家每次采样的结论。
- `sampling.substeps` 每刻 1 到 64 等分，默认 8。另保留窗口端点、排程事件、轨迹转折和外部记录时刻。该值控制复核帧密度，扫掠折线仍由原技能的 `history` 和 `samples` 定义。`tolerance` 默认 0.1 格，只控制偏移告警，不扩张判定区。

| 策略 | 覆盖条件 |
| --- | --- |
| `legacy` | 固定当前根位置和朝向回推，检查玩家中心点。无绑定的旧攻击检查脚底 |
| `center` | 逐历史时刻取根姿态，检查当前玩家中心点 |
| `aabb` | 默认策略。移动轨迹与当前玩家完整碰撞箱相交，支持盒、球、胶囊、射线、扫掠、圆柱、扇区 |
| `swept` | 仅用于 sweep。在每个挂点线段上，求移动球与同时刻移动玩家碰撞箱的首次接触，按玩家转折和姿态切换分段 |
| `custom` | 仅用该帧实际传入的外部区域与玩家整箱求交，缺帧标为未知，仍单列真实结算结果 |

## 与其他模块交换记录

接口名为 `entitystudio.combat-trace-input/1`。可同时传入多份 JSON，按同一施法合并。以下文件名表示各模块自行保存的记录，可以只传一份。

~~~powershell
mcstudio entity combat-trace crystal_crab --plan EntityStudio/examples/turning_charge.yaml --capture movement.json --capture hits.json --capture effects.json
~~~

每份文件都需提供 `format`、源实体完整 `entity`、`animation`、`actor`、`cast`、`dimension` 和 `startGameTime`。推荐同时提供源文件的 `revision`。不同施法、维度、起始时钟或修订不能混用。缺修订时报告提示未核实。人工数据请设置 `synthetic: true`。跨维度、切换技能、传送或中断应拆开记录，不跨断点插值。

| 提供方 | 可选字段 | 内容 |
| --- | --- | --- |
| GameBridge 或宿主 | `movement`、`players` | 与计划结构相同。实测轨迹覆盖计划中的对应项，每种轨迹只提供一次。额外站位网格仍保留 |
| 模型或技能宿主 | `bones`、`sockets` | 每条记录用 `bone` 或 `socket` 标明名称，`position` 填关节或挂点世界位置 |
| 服务端 | `server` | 每条含区域名 `volume` 和实际结算时的 `region`。可直接传入 StudioDebug 伤害事件的 `contact`，不要用预警预测代替 |
| BattleStudio 或宿主 | `hits` | 每条含 `player`、`result`、可选最终扣血 `damage`。支持 hit、outside、height、cover、rejected、blocked、immune、miss、unknown |
| VFXStudio 或宿主 | `vfx` | 每条含挂点名 `socket` 和实际 `position`。脱离或带独立视觉偏移的特效设置 `follow: false`，只显示位置 |

轨迹关键帧使用相对 `tick`。其余观测数组每项选择相对 `tick` 或绝对 `gameTime`，后者减去 `startGameTime`。未记录的当帧服务端判定区、扣血和命中结论保持未知。精确复核动作混合或程序化骨骼时请补充实测关节与挂点。离线网格按源动画和默认查询值采样，不能推断宿主自定义的骨骼覆盖。

自定义区域使用 `kind`、`pos`、`axes`，轴为右、上、前三个单位向量。尺寸以格计。box 提供完整 `size`，sphere 提供 `radius`，capsule 提供 `length` 和 `radius`，ray 只需 `length`，cylinder 与 sector 提供 `height` 和 `radius`，sector 再提供总角度 `angle`。sweep 提供 `radius` 和按时间排列的世界折线 `path`，末点等于 `pos`。球与扫掠可省略轴。

## Java 接入

[CombatTrace](runtime/src/main/java/dev/entitystudio/CombatTrace.java) 和 [CombatRecorder](runtime/src/main/java/dev/entitystudio/CombatRecorder.java) 随独立、嵌入、替换和共享运行时导出。已有宿主需要更新运行时代码，只更新资源不会新增 Java 类。

~~~java
// end 为结算时的 RigPose，两个查询函数均接受原动画刻。
DoubleFunction<RigPose> poses = t -> history.poseAt(t);
DoubleFunction<AABB> victim = t -> history.playerBoxAt(t);
boolean crossed = CombatTrace.test(end, "dive", CombatTrace.Policy.SWEPT, poses, victim, null);
var region = end.region("dive", poses);
~~~

`history` 代表宿主保存的同一施法历史。请在回调中把原动画刻转换为游戏刻，返回同一个 Definition、动作和时刻的姿态。沿用 `region(name)` 时行为保持原样。Java 的 `CUSTOM` 接受宿主 `BiPredicate<RigPose.Region,AABB>`。需要更精细的转折点或姿态切换时先拆段，再对每段调用 `CombatTrace.firstContact(from, to, radius, oldBox, newBox)`，返回 0 到 1 的首次接触比例或空值。几何命中后，宿主继续控制伤害时机、去重、遮挡和伤害结算。

~~~java
var rec = new CombatRecorder(sourceId, revision, "tidal_crush", actorId, cast, dimension, startGameTime);
rec.root(tick, feet, bodyYaw, aim);
rec.player(tick, playerId, target.getBoundingBox());
rec.bone(tick, "claw_right", pose.bone("claw_right").position());
rec.socket(tick, "right_claw_tip", pose.socket("right_claw_tip").position());
// 在实际判定回调中记录区域和结果。
rec.region(tick, "dive", actualRegion);
rec.hit(tick, playerId, result, finalDamage);
String json = rec.json();
~~~

每次施法维护一个实例，重复记录时刻有序的轨迹。导出重命名的 Mod 用原始模型 ID 和修订。未知扣血传 `null`。使用 `rec.vfx(tick, socket, position, follow)` 记录视觉锚点。记录器只保留数据，存储与传递由宿主负责。分享报告前请移除真实玩家标识。

## 本地回归

在 EntityStudio 目录执行下列命令。JVM 用合成数据生成测试记录，Python 用例再核对位置、时钟、扫掠和结算。设置 `STUDIO_TEST_BROWSER=1` 可启用浏览器交互测试。

~~~powershell
Push-Location runtime
.\gradlew.bat checkRigPose
Pop-Location
python -m unittest discover -s tests -p test_combat_trace.py
~~~
