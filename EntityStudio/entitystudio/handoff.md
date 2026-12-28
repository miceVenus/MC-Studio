## EntityStudio 事件与挂点接口 v1

这份包给战斗逻辑和特效开发者共用。接收方按实体 ID 和 `revision` 匹配资源。所有 JSON 与 JSONL 使用 UTF-8。包里没有贴图、粒子实现、声音文件或游戏代码。

实体的完整方块模型、贴图与发光图、特效材质和音频需单独提供。仅检查骨架、轨迹或命中区时可直接读本包。以 ZIP 中的文件清单为准，每次解压到空目录，避免混入上次导出的动作。执行 `python EntityStudio handoff-check 路径/interface.zip --require-baked` 验证摘要、版本、引用和帧范围。可加 `--entity` 和 `--expect` 锁定实体和修订。

## 先拿一个事件调试

读取 `timeline.json` 下的 `clips[动作名].events`。用 `poses/动作名.1.jsonl` 的第 `tick + 1` 行取该刻的挂点。文件从第 0 刻开始，包含结束刻。二阶段取 `stage2` 及对应的 `.2.jsonl`。如果导出时选了 `--no-bake`，使用 `rig.json` 自行采样。

水晶螃蟹示例中，第 24 刻有单次伤害、`reef/impact` 和 `reef/strike`。后两条都指向 `impact_origin`。第 28 刻的 `reef/debris` 使用 `right_claw_tip`。这些名字是双方约定的信号，特效侧决定具体素材和生命周期。

~~~python
from pathlib import Path
import json

root = Path(".")
plan = json.loads((root / "timeline.json").read_bytes())
action = plan["clips"]["tidal_crush"]
poses = (root / "poses/tidal_crush.1.jsonl").read_bytes().splitlines()
for cue in action["events"]:
    if cue["track"] != "fx":
        continue
    frame = json.loads(poses[cue["tick"]])
    anchor = frame["sockets"][cue.get("socket", "$root")]
    print(cue["tick"], cue["action"], anchor["pos"], anchor["forward"])
~~~

## 运行时接入

NeoForge 1.21.1 的 `dev.entitystudio.StudioCueEvent` 在服务端游戏线程通过 `NeoForge.EVENT_BUS` 派发。每次施法、每条事件派发一次。同刻遵循数组顺序。事件触发后立即复制需要的数据。结束刻派发完后，实体会回到待机。

~~~java
import dev.entitystudio.StudioCueEvent;
import net.neoforged.neoforge.common.NeoForge;

// 在模组初始化时注册一次
NeoForge.EVENT_BUS.addListener((StudioCueEvent event) -> {
    var cue = event.cue();
    if (!cue.track().equals("fx")) return;
    var mob = event.mob();
    var cast = event.cast();
    var clip = event.clip();
    var tick = event.tick();
    var socket = event.anchor();
    var origin = socket.position();
    var forward = socket.forward();
    // 在这里交给自己的消息或特效系统
});
~~~

- `event.tick()` 是本次施法的实际刻，`event.cue().tick()` 是原动画刻。建议用实体 UUID、`cast`、`clip` 和 `cue.id()` 联合去重。
- `event.entityUUID()`、`event.stage()`、`event.sourceTick()`、`event.gameTime()`、`event.dimension()` 和 `event.revision()` 是本次事件的身份与时钟。阶段取起手时的排程。客户端按场次、维度和观察者隔离记录。
- `cue.action()` 是动作或信号名，`cue.socket()`、`cue.volume()` 和 `cue.payload()` 可为空。事件没有指定挂点时，`event.anchor()` 回退到脚底原点。原 Mod 中的表达式和标记按数据保存，请勿执行它们。
- 一次性爆点使用服务端提供的世界位置。跟随型特效在客户端渲染时调用 `mob.socket("right_claw_tip", partialTick)`。同帧多个挂点先取 `var pose = mob.pose(partialTick)`，再逐个调用 `pose.socket(name)`。挂点跟随模型动画，客户端装饰性渲染变换可能另需处理。
- `mob.poseAt(clip, authoredTick)` 可按原动画刻采样。用 `pose.region(name)` 取有效窗口内的判定区域。游戏内返回的坐标已经是世界格，不能再除以 16。
- 特效接收方自行处理网络分发、距离裁剪、补帧和资源解析。动画中断、实体死亡、卸载或技能切换时，主动停止跟随，不能假定一定能收到最后的清理事件。服务端独立结算命中，客户端特效无权提交伤害。

### 中断与外部实体

服务端还需订阅 `NeoForge.EVENT_BUS` 上的 `dev.entitystudio.StudioInterruptEvent`。调用 `mob.cancelCast()`、有效的 `mob.switchCast(clip, target)`、死亡和实体离开世界分别产生 `cancel`、`switch`、`death`、`removed / unload / dimension_change`。无效切换保留旧技能。正常结束走原时间轴的结束信号。事件提供 `entityUUID() / entity() / revision() / cast() / clip() / stage() / tick() / poseTick() / gameTime() / dimension() / reason()` 快照。用旧实例的键停止持续轨道，保留短寿命碎片的既定寿命。客户端跟踪丢失、退出或切换世界时也要清理本地记录。读档后重新建立观察场次。

原生实体（如 `aoa3:vinocorne`）由游戏适配层订阅其真实技能回调，不能强制转换为 `StudioMob`。将实体 ID、UUID、维度、单调施法编号、动作名、起手阶段、事件 ID、信号、实际刻、原刻、世界时间和可用的世界挂点传给同一播放器。判定区来自服务端。挂点未知时返回 `anchorStatus=unavailable` 并跳过依赖它的轨道。设计者显式指定固定世界锚点时才允许 `anchorStatus=fixed_world`，同时记录位置和方向来源。禁止默认落到脚底。外部实体需单独交付和验收。

## 文件索引

| 文件 | 内容 |
| --- | --- |
| `timeline.json` | 实体体型、攻击参数、挂点、区域、原时间轴、可选二阶段时间轴 |
| `signals.json` | 原时间轴上的 `fx`、`sound` 和 `marker` 信号索引。重定时后以对应阶段的事件表为准 |
| `rig.json` | 父骨骼、相对轴心、静止旋转、各动作的骨骼曲线 |
| `poses/*.jsonl` | 可选的逐刻挂点姿态。适用于离线设计和对照测试 |
| `examples.json` | 事件触发时的挂点姿态样本，涵盖默认与可用的二阶段 |
| `contacts.json` | 每个战斗排程从预警刻指向命中刻的区域，坐标为空间 `entity` 下的格，保持旧时间轴不变 |
| `hashes.json` | 其余成员的 SHA-256，用于检查文件是否齐全且匹配 |

## 坐标与时钟

- 游戏每秒 20 刻。1 格等于 16 模型像素。坐标原点是实体脚底中心，局部 +Y 朝上，+Z 朝前。欧拉角为度，旋转顺序为 `Rz · Ry · Rx`，向量按列变换。
- `modelPx` 是模型像素位置，`pos` 是格，`axes` 依次给出右、上、前方向，`forward` 与最后一轴相同。`velocity` 为相邻采样间的位置差除以刻数，单位为格每刻。离线包不包含实体本身的移动速度。
- 烘焙姿态用脚底 `[0,0,0]`、朝向 0 度和最大射程生成。世界朝向为 Minecraft 身体偏航角 θ 时，将局部格位置 `[x,y,z]` 变换为 `[x cosθ − z sinθ, y, x sinθ + z cosθ]`，再加脚底世界位置。方向向量只旋转。
- `$root` 为脚底，`$aim` 为锁定的地面目标点。实战中目标可能更近。预警和落点应使用实际的 `$aim`。普通挂点的偏移相对所属骨骼的轴心，位置继承父级缩放，方向会重新正交化。
- 每个轨道键为 `[刻, dx, dy, dz, rx, ry, rz]`，也可再带 `sx, sy, sz`。平移和旋转是相对静止姿态的增量，缩放默认为 1。动作的 `curve` 缺省为 `smoothstep`，插值权重为 `u²(3−2u)`，`linear` 使用 `u`。
- 重定时以命中刻为分界，分别线性映射前摇和恢复段。事件时间四舍五入到整数刻，姿态时间保留小数。每条烘焙记录给出 `tick` 和 `poseTick`。

## 判定约定

预警时按 `clip + stage` 查 `contacts.json.contacts[]`。使用 `warningTick` 显示即将命中的 `tick` 区域，`sourceTick` 用于回溯姿态。水晶螃蟹 `tidal_crush` 的 `dive` 在第 16 刻预告第 24 刻的扫掠，路径共 21 个点，半径 0.9375 格。将 `region.path` 连为等半径胶囊并集。世界变换只做一次，格不能再除以 16。无显式区域的 `region` 为 null，取本次锁点和圆形半径、垂直限制。样例锁点仅为最大射程。

实机预警与命中使用同一 `event.mob().impactRegion()`，在回调中复制 `region.path()` 和 `region.spec().radius()/16.0`。此时路径已是世界格。只依赖离线数据的预览也可从 `rig.json` 按命中原刻向前采样。为每次施法选一种排程，禁止另外遍历 `signals.json` 触发播放。

当前战斗动作按 `start → lock → warning → damage → knockback → end` 排序。同一刻可以附加多个表现信号，`damage` 在每次施法中只触发一次。默认攻击以目标脚底判断锁定圆和垂直距离。显式绑定的攻击区域用目标包围盒中心作点判定。两者仍需通过阵营、存活、视线和游戏伤害规则。技能额外击退只作用于本次成功受伤且仍存活的目标，游戏原有受击反馈单独生效。

区域定义的长宽高、半径和长度都是像素，`start`、`end` 为闭区间。开启 `useAttackRadius` 时按本次施法半径换算。扫掠体把最近 `history` 个原动画刻内的轨迹切成每刻 `samples` 段，连接为胶囊体并集，使用当前实体的变换。局部受击、弱点、发射方向和引导区域用于检查和扩展，不会自动改变游戏伤害、生成弹射物或播放特效。

## 移动施法记录

动态检查另用 `entitystudio.combat-trace-input/1` 传入单次施法的世界轨迹，不修改上面的 v1 包。用 `actor`、`dimension`、`cast`、`startGameTime` 对齐根姿态、玩家包围盒、挂点、服务端区域和结算。VFX 跟随点记录实际位置，脱离时把 `follow` 写为 `false`。Java 可直接调用随运行时导出的 `CombatRecorder`。完整接口见源码目录中的 `EntityStudio/TRACE.md`。
