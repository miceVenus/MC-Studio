# 跨维度实验

以下命令在 game 目录运行。使用隔离的 Minecraft Java 1.21.1 / NeoForge 21.1.268 集成客户端。已有共享环境可跳过 setup。启动器仅向这次创建的 GB_ 实例装入桥和显式传入的本地测试 JAR。

~~~powershell
python GameBridge setup
python GameBridge check GameBridge/examples/expedition.yaml
python BattleStudio demo GameBridge/examples/expedition.yaml
~~~

最后一条自动构建桥、开一个新存档、运行 [三维度实验](examples/expedition.yaml)、生成报告并关服。示例使用种子 771。脚本在下界测试场喂牛、跳跃、用副手举盾，观察真实客户端状态，再到末地巡检、返回下界、重启进程，检查同一 UUID 的牛仍只有一头。测试血条和诊断音是显式注入的独立刺激，喂牛的效果由小麦数量和存档字段 InLove 判定。

## 用命令逐步调试

长流程可使用 [Tick 加速与事件停止](TICKS.md)。YAML 的 `accelerate` 默认用原版 sprint，`step` 可指定倍率或目标 TPS。涉及真实按键、客户端演出和性能测量时保留常速。

~~~powershell
python GameBridge build
python GameBridge --name travel start --audio virtual
python GameBridge --name travel dimension list
python GameBridge --name travel dimension enter minecraft:the_nether
python GameBridge --name travel teleport 0 82 -18
python GameBridge --name travel step 100
python GameBridge --name travel screenshot
python GameBridge --name travel entities
python GameBridge --name travel observe
python GameBridge --name travel experiment GameBridge/examples/expedition.yaml
python GameBridge --name travel stop
~~~

受管终端若会回收后台进程，可在一个终端用 start --hold，另一终端发命令。在已有实验场上使用 run 或 experiment。脚本的 reload 会保存、退出进程并重新打开该实例，旧的 Bridge 对象和原先的 hold 会话随之失效。需继续用 Python 控制时，按实例名重新创建 Bridge。扩展地形实例不支持重开。

- 维度从当前服务器查询。找不到时返回错误。传送门或游戏机制改变观察者维度后，后续操作也跟随玩家。每个维度分别记忆实验场原点。
- teleport、dimension.pos、survey.pos 和 input.worldPos 用绝对世界坐标。显式传送默认把实验场锚定到目的方块中心，传 anchor=false 可保留旧原点。可用 status.origin、blockOrigin、observerWorld 检查。靠近世界高度边缘时，场地原点会限制在可容纳场地的高度。
- spawn、move、block、camera、input.pos 保持原有相对坐标。实体位置以脚底为基准，方块使用整数格。entity 同时返回 pos 与 worldPos。
- 直接传送不会寻找安全落点。维度未知时先用 spectator 巡检。普通实验默认 survival，切换到 survival 后角色会受环境影响。
- **arena 和 reset 会改写场地并清掉受控角色与附近实体。** 已有副本请去掉这些动作。进入维度本身不会重建副本。脚本会移动玩家、更换手中物品并真实改变游戏状态，结束后不会回滚世界。

## 给已有 Boss 写脚本

下面是供接入者替换资源 ID 的模板。实际世界要已加载目标模组。顶层 dimension 与首步 teleport 会合并为一次跨维度传送。targets 也可省略，直接使用桥内的已有角色名。

~~~yaml
dimension: example:garden
mode: survival
audio: virtual
targets:
  boss: {type: example:flower_king, range: 6}
steps:
  - teleport: [0, 82, -18]
  - until: {op: entity, args: {type: example:flower_king, range: 6}, field: count, value: 1, timeout: 80}
  - bind: boss
  - mark: before
  - equip: minecraft:apple
  - interact: boss
  - wait: 40
  - assert:
      actors.boss.uuid: $marks.before.uuid
      boss_bar: visible
      music: example:music.bloom
  - screenshot: awakening
~~~

- targets 通过 type、uuid、tag、name、range 筛选已加载实体。默认从观察者附近 32 格中查找，count 为匹配总数，limit 只限制明细。必须唯一命中，交互还要通过客户端瞄准及实际距离检查。临时绑定不写计分板标签。bind 把 UUID 固定到名字，重新 bind 可改选。attach 要求目标在实验场原点 32 格内。
- entity 可用 persistent: true 或键列表读 NeoForge 持久数据。saved: [Health, InLove] 读取非玩家实体存档的指定顶层 NBT 字段。两类数据分别限制 256 KiB。可查 UUID、生命、AI 开关、寻路、目标、挥手、受击与使用物品状态。client.tracked 是客户端是否跟踪，recentDraw 与 lastDraw 是最近实际绘制、渲染器、模型类和姿势。私有施法阶段、骨骼矩阵等需由模组额外暴露。
- assert 可检查 last、client、server、actors、marks、hp、dimension、boss_bar 与 music。路径用点分隔，数组从 0 开始。支持 eq、ne、gt、ge、lt、le、contains 及 $marks.引用。until 对只读查询按游戏刻轮询。资源名含小数点时可用 field 数组，如 [soundCounts, 'gamebridge:probe']。找不到字段或超时会失败。
- wait 按服务端 tick 推进，客户端在冻结时仍可能处理输入和渲染。跳跃、举盾、蓄力使用客户端 tick。需要同步对照时用 step.continuous 和 inputs，详见 箭矢样例（相邻仓库 `BattleStudio/scenarios/arrow_dodge.yaml`）。at 从 0 开始，是服务端投递时间。实际执行时刻查 client.input。按键在游戏 KeyMapping 内投递，不接管系统鼠标键盘。
- input keys 查询键名，press 按住，release 松开，hold 加 ticks 定时释放，click 加 button=left 或 right，crosshair 读取准星，clear 清理桥按下的键。aim / interact / attack 接受实体名或 {pos: [0, -1, 2]}。实际右击遵循游戏的主副手优先级。equip 可写 {type: minecraft:shield, hand: off}。control 可切换 mode、give、ride、dismount、fly 和查看 state。
- [批量巡检](examples/end_survey.yaml) 每批最多 256 个机位。支持 yaw、pitch、fov、hud、wait 和 frames。terrain 默认等半径 2 个区块、至少 1 个可见渲染区段、编译队列空闲并连续 8 帧稳定。可分别设 radius、minSections、stableFrames。纯虚空可设 minSections 为 0。frame.lumaStdDev 是图片灰度标准差，接近 0 时建议复查浓雾或遮挡。巡检结束后恢复模式，保留最后位置。

## 客户端观测

observe reset 开始事件记录，observe events 支持 after、event 和 limit，observe stop 停止。快照包括 BossBar、音效位置和音量、粒子、界面、提示、视角、FPS、TPS、MSPT 和已加载实体数。粒子位置有采样上限，检查 skippedParticlePositions 与 dropped。TPS 包含冻结期间的服务器更新。相机角偏移来自视口事件，无法覆盖其后额外的矩阵震动。

默认静音。start --audio virtual 仅给测试进程指定 OpenAL 空输出，保留混音流程，不动系统音量。music.requested、selected、managerTrack 分别表示请求、选曲、音乐管理器的跟踪对象。music.playing 要求音源回调及活动状态，changedAtGameTime 记录切换。缺音频资源时，不能用选曲成功代替真实播放。soundRequests、soundActive 与 soundCounts 分别统计请求、引擎激活和音源回调。gamebridge:probe 为短诊断噪声。

重开时对识别到的原版备份确认选择先备份再进入，已知实验性世界确认可自动继续。遇到已知错误界面或无法确认的弹窗会记录原因，其他卡住情况由启动超时报阶段。用 startup 查看记录。--manual-screens --visible 可自行处理。不会自动绕过数据包或资源加载失败。

## 给 Agent 接入

Python 可调用 Bridge.experiment(plan, out)、wait_until、record_inputs 和 replay_inputs。record_inputs 是上下文管理器，保存成功的 input 和 step，复用前核对种子、维度、原点和模组哈希。不会恢复世界快照。MCP 提供 lab_experiment、lab_until 和 lab_command，需要重启的计划请用 CLI。结果目录含脚本、逐步结果、图片、分段 JSONL 和 hashes.json，可用 BattleStudio（相邻仓库 `BattleStudio/DUNGEON.md`） 离线审阅和复跑。
