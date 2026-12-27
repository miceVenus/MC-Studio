# 独立导出与动画混合

多模型导出、宿主控制逐帧姿态、只更新资源和条件换模见[共享运行时指南](SHARED.md)。以下为单模型命令。

给现有状态机叠加呼吸、步态、尾链、视线和脚底高度修正，参见[程序化动作与动态导入](PROCEDURAL.md)。嵌入式项目只需合并生成的 `src/main`，不要复制 `verify`。

在 game 目录运行。目标为 Minecraft Java 1.21.1、NeoForge 21.1.268、JDK 21。第一次构建缺离线依赖时可显式加 --online。所有模式都向**新的空路径**导出。不会修改目标 Mod 工程。可加 --source EntityStudio/inbox/creature.json 指定 EntityStudio 格式源文件，实体短名须与文件内 id 一致。

生成的 Java 运行时代码使用 MIT，合并时保留 `src/main/resources/META-INF/LICENSE-EntityStudio.txt`。模型、贴图与动画各自的许可保持不变。发布独立 Mod 前，在 `neoforge.mods.toml` 中填写适用于整个 Mod 的许可说明。

~~~powershell
python EntityStudio export-runtime crystal_crab --namespace reefhost --package dev.lab.embedded --mode embedded --motion EntityStudio/examples/crab_motion.json --build
python EntityStudio export-runtime crystal_crab --namespace reefcrab --package dev.lab.standalone --mode standalone --build
python EntityStudio export-runtime crystal_crab --namespace reefcow --package dev.lab.replace --mode replace --target minecraft:cow --motion EntityStudio/examples/crab_motion.json --build
~~~

默认目录为 out/runtime/命名空间/实体短名/模式，重复导出时用 --out 指定新目录。manifest.json 记录源修订、渲染器全名和生成文件的 SHA-256。每个工程都有 Gradle Wrapper。游戏运行时无需 Python、GameBridge 或 EntityStudio 模组。

| 模式 | 放进项目的内容 | 由谁控制实体 |
| --- | --- | --- |
| embedded | 合并 src/main，在客户端注册渲染器 | 宿主负责实体注册、AI、状态同步、伤害、掉落及刷新 |
| replace | 合并 src/main，客户端自动注册到 --target | 目标必须是已注册的非玩家 LivingEntity。保留服务端实体和 AI，替换原渲染器及附加渲染层 |
| standalone | 独立工程或 build/libs 的成品 JAR | 自带注册、StudioMob、行为、属性、刷新、掉落及服务端战斗时间轴 |

前两种模式的 verify 目录仅用作编译测试宿主。不要复制 verify 或把 verificationJar 当作业务 Mod 发布。--namespace 填宿主的 modId。替换第三方实体时需自行声明相应依赖并确保客户端已加载目标。若其他模组也替换同一渲染器，需核查注册顺序。替换不会改变原有碰撞箱和攻击范围。

通过 GameBridge 的 MCP 也可以使用 entity_export_runtime，传 id、namespace、package、mode 和可选的 target、motion。它只导出本地工程，构建请走 CLI。entity_preview 可接收同一份 motion 对象，以及 camera 或 fixed。

## 接入已有 Java 实体

以第一条命令为例，在宿主的客户端 Mod 事件总线订阅者中调用一次。按实际工程替换 MyEntities.CRAB。

~~~java
import dev.lab.embedded.entities.crystal_crab_rig.client.StudioRenderer;

@SubscribeEvent
public static void register(EntityRenderersEvent.RegisterRenderers event) {
    StudioRenderer.bind(event, MyEntities.CRAB.get());
}
~~~

在客户端收到实体同步信息时可以调用下面的 API。自动模式默认根据移动、停止、挥手、受击和恢复尝试触发 move、stop、attack、hurt、recover。普通挥手的时长可能短于 Boss 攻击。自定义 Boss 建议在同步处理器里关闭自动模式，由宿主在正确的时刻触发 attack、phase 和 recover。

~~~java
var motion = StudioRenderer.motion(entity);
motion.automatic(false);
motion.fire("attack", entity.tickCount);
~~~

fire 在当前状态没有对应边时返回 false。也可用 play(clip, tick) 单独播放动作，随后用 resume(tick) 返回状态机。客户端运动控制器不会替服务端结算伤害。骨骼、材质、基础和发光贴图、动作以及事件定义在导出包内。默认材质的发光区域随贴图导出。受随从状态控制的自定义发光条件仍由宿主绘制层处理。

## 同一份状态机做预览与导出

~~~powershell
python EntityStudio preview crystal_crab --motion EntityStudio/examples/crab_motion.json --camera entity --out EntityStudio/out/crab-review
~~~

打开生成的 index.html，点「混合」并拖动时间轴。参考 [动作配置](examples/crab_motion.json)，第 22 刻在行走中叠加双钳攻击，第 35 刻受击中断，第 46 刻在恢复途中切到晶簇伸展阶段。输入文档包含 initial、states、transitions 和 preview，Python SDK 可直接调用 entitystudio.motion.compile_graph 与 bake。

- states 中每个状态按顺序评估多个图层。mode 为 add 时相对静止姿态叠加，为 override 时按 weight 覆盖。mask 列出骨骼名，subtree 包含后代。clock 为 global 时延续全局时间，为 state 时切换后从 0 开始。speed 调节速度。
- offset 为局部 XYZ 位移和 XYZ 旋转，单位分别为模型像素和度。scale 是三轴缩放，look 是头部 yaw 与 pitch 的系数。预览用配置中的角度，运行时取自渲染输入。
- transitions 先匹配具体来源，再匹配星号。fade 以刻计，切换时捕获当前混合姿态。preview.events 仅驱动预览，游戏由实际触发器驱动。离线混合轨每刻采样，刻间线性插值。Java 按渲染时刻实时求姿。混合预览中的标记不会写回原有攻击事件。
- --camera entity 默认仅以模型范围构图。--camera range 同时考虑攻击距离和半径。--camera fixed 锁定第一帧，也可以在页面转到合适角度后选「固定当前机位」。用 --fixed camera.json 可读入 EntityStudio.state().camera 保存的 focus、yaw、pitch、zoom、dist。角度为弧度，关注点以模型像素计。

## 复现原版替换测试

运行上述三条导出命令后，可启动纯净测试客户端加载生成物。第一头是保留 AI 的原版牛，另一头是独立注册的水晶螃蟹。[验收脚本](examples/runtime_check.yaml) 核对实体类型、AI 开关、生命值和实际渲染回调。此脚本显式重建测试场。

~~~powershell
python BattleStudio demo EntityStudio/examples/runtime_check.yaml --mod EntityStudio/out/runtime/reefcrab/crystal_crab/standalone/build/libs/reefcrab-0.1.0.jar --mod EntityStudio/out/runtime/reefcow/crystal_crab/replace/build/libs/reefcow-0.1.0.jar
~~~
