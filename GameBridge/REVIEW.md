# 地图增量复拍与关卡实走

以下命令在 MC Studio 根目录执行。已安装统一命令行时，`python GameBridge` 可以换成 `mcstudio bridge`。先重建 GameBridge 测试 JAR 并启动新会话。已有客户端不会热加载新协议。

## WorldStudio 交接

### 离线核对

```powershell
python GameBridge check-review handoff.zip --check rise.lamp --watch 15 146 310 --watch 16 142 310
```

接受交接 ZIP、含 `review.json` 和 `layout/` 的目录或 `review.json` 路径。输入为 `world-review/1`，布局为 `blockstudio.chunks/1`。校验设计版本字段、实际布局内容摘要、分片 SHA-256、数量、坐标及选定机位。ZIP 只读取复查清单、布局和 NBT，不执行包内脚本。离线结果保留 `gameVerified=false`。方块注册表解析、NBT 落点和当前世界状态由游戏服务器核对。

### 实机写入和恢复

1. 选择独立测试实例名，在新建的 `minimal --extended` 世界准备与设计基线一致的地图和模组。仅有差量包无法生成整张原图。为目标维度及依赖分别传入可信的 `--mod`。确认当前种子、玩家模式和会话 ID。重开存档、分支存档、旧协议或未确认的会话会被拒绝。
2. 进入目标维度前选一个远离改动的安全脚底点作为 `--entry`。已在目标维度并且实验场与改动不重叠时可省略。玩家需下车并释放输入。保持约定游戏模式，工具将冻结世界，切换机位时保留实验场原点。
3. 使用新的输出目录执行。下面的命令假定已在专用会话中准备好地图并核对了 `status`，将会话 ID、种子和机位替换为本轮的值。

```powershell
python GameBridge --name estate status
$session = Read-Host '确认隔离实例后，输入 status 中的 session'
python GameBridge --name estate world-review handoff.zip --out GameBridge/out/lamp-01 --session $session --seed 771 --entry 0.5 129 495.5 --check rise.lamp --watch 15 146 310 --watch 16 142 310
```

- 支持重复传入 `--check` 选择多个 `sight` 或 `camera`。默认执行所有 `first_person` 机位。区域标记不当作机位。每批最多 64 个机位，共用一次写入与回滚。只有同一轮内三张图配对成功且逐格读回通过，机位才会列入 `verified`。
- `--watch` 声明必须保留原状的世界格。示例两格位于外接框内、实际写入集之外。它们只参与读回和画面检查。若有独立的模组版本要求，可传 `--versions mods.json`，文件为模组 ID 到版本字符串的 JSON 对象。每次记录实际版本，并核查实例 JAR 与启动时哈希。
- 生产者的 `base` 和 `revision` 标识两版设计，`layout.revision` 是布局文件 SHA-256。不得平移复拍布局。写入以 `loaded` 为限，最多 64 个分片、2,048 格含观察点，单次桥接请求小于 1 MiB。超出范围请按空间分批。
- 服务端先检查所有分片的实际落点与目标状态，再在同一个服务端任务中核对所有 `before`，通过后才开始写。缺区块、状态冲突、方块实体、模板实体、额外落点和可选调色板都会阻止写入。缺省属性按游戏注册表中的默认值补齐。发生运行时写入异常，工具用本次回执恢复已处理位置。
- `first_person` 使用真实玩家，按当前眼高将世界眼位换算为脚底，调用 `teleport anchor=false` 和 `camera mode=first`。眼位误差上限 0.05 格，朝向和设定视场角误差上限 0.5°。三次实际世界投影视场角的差异不得超过 0.1°。默认 FOV 是 70°。显式选择的 `free` 机位按自由相机记录，距离玩家超过 32 格时需要当前玩家已经是旁观者。
- 普通 `photo.terrain` 仍检查附近区块、可见区段数量和渲染队列。复拍另等服务端光照任务完成，逐点比较改动格、观察格及其相邻面的客户端方块状态、天光和方块光。匹配后重建涉及的区段并上传网格，再等 8 个稳定帧。每个机位的改动范围都必须在客户端加载和渲染范围内，最多 64 个渲染区段。超时报告缺失区块、光照差异或网格状态。复拍只证明这些位置的同步情况，无法验证第三方着色器的最终视觉效果，也不自动判定地标可见。

### 结果与失败续跑

`results.json` 保存会话绑定、各轮写入与恢复凭据、三次逐格读回、冲突坐标及机位证据。图片路径相对于结果目录。每张图记录眼位、玩家脚底、姿态、游戏模式、朝向、实际及设定 FOV、分辨率、时间、天气、粒子、网格重建帧和截图帧。场景动画可能继续播放，不要求 PNG 逐字节相同。

- `ok` 代表整批验收结果。写入后的 `restored` 表示回滚后逐格复核成功。未开始写入的失败可查 `attempts[].noWrite`。如有 `pending`，保留会话和结果目录，不要调用实验场的 `reset`。
- 在同一会话中用原参数和原输出目录追加 `--resume`。先核对并恢复未完成的任务，再重跑尚未通过的机位，保留先前结果。已通过机位如果缺图或图片摘要发生变化，也会重新复拍。若其他布局占用会话，工具会拒绝覆盖。低层接口也可用 `layout action=status` 查活动身份，并将回执交给 `reset_layout`。
- 回滚凭据依赖仍存活的同一服务端进程。退出或崩溃后应丢弃隔离实例并重建基线。工具保留最终玩家位置、相机和冻结状态。计划刻、加载的新区块及其他模组副作用不在方块恢复范围内。

### Python 与 MCP

```python
from gamebridge.client import Bridge

bridge = Bridge("estate")
result = bridge.review_world(
    "handoff.zip", "GameBridge/out/lamp-02",
    session=confirmed_session, seed=771, entry=[0.5, 129, 495.5],
    checks=["rise.lamp"], watch=[[15, 146, 310], [16, 142, 310]],
)
```

- 用 `Bridge.check_blocks(cells, dimension=..., seed=...)` 批量读世界格。每项包含 `at` 与可选的预期 `state`。无需活动布局，恢复完成后也可使用。传 `Bridge.place_layout(..., changes=changes, dimension=..., seed=...)` 开启写入保护。普通布局接口保留原有行为。
- MCP 的 `lab_world_review` 从 `GameBridge/inbox/<input>/review.json` 和同目录 `layout/` 读取，必填 `input`、`session`、十进制字符串 `seed`。可传 `checks`、`watch`、`entry`、`versions`。续跑时将上次返回的 `run` 作为 `resume` 并保留原参数。输出位于 `GameBridge/out/<run>`。
- 也可组合 `lab_command` 的 `layout action=check`、`lab_place_layout` 的 `changes`、`lab_photo` 的 `terrain.review` 和 `lab_reset_layout`。其中 `terrain.review` 包含 `session`、`dimension`、字符串 `seed` 和带预期状态的 `cells`。等待地形不能同时锁定精确渲染帧。

## BlockStudio 实走

启动真实生存玩家，站在路线起点。用 BlockStudio 的 `playtest` 处理路线、规则和报告。直线坡道推荐 `mode=forward_only`、`auto_jump=false`、`max_jumps=0`。GameBridge 提供以下观测量。

| 字段 | 含义 |
| --- | --- |
| `autoJump` | `settings` 可读写布尔值，返回实际设置 |
| `jumpCount` | 当前会话本地玩家真实地面起跳事件累计数，包含自动起跳。下落、台阶抬升和单纯按键不计入 |
| `horizontalCollision` | 当前运动更新发生了水平碰撞 |
| `headCollision` | 发生垂直碰撞且碰撞方向不在脚下，站地不会被记成顶头 |

上述四个字段在 `observe.player`、`probe` 和输入结果的 `before`、`after` 中均可读取。对比同一玩家同一会话的起止跳跃计数。碰撞布尔值反映当前采样，采样间隔过大可能错过短暂接触。自行编写控制器时请在 `finally` 中清除按键，并恢复原来的自动跳跃设置。
