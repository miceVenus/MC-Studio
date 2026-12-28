# 关卡实走验收 · BlockStudio 0.6.0

[混合寻路](journey.md) · [API](API.md) · [验证记录](verification.md)

## 先规划，再实走

`journey` 生成路线。`journey-run` 继续支持能跳跃、能换乘的路线跟随。用 `playtest` 给一段步行路线指定验收条件，默认只预检。其他移动方式请拆出步行段，分段验证。

在准备好的专用 GameBridge 会话中放好对应地图、玩家和需要的怪物。玩家应站在起点，存活、未飞行、未乘坐，且未持有任何按键。建议路线写明 `dimension`。实走会改变玩家位置、相机、朝向和可能的战斗状态。它不会创建存档、摆放建筑、传送或重置世界。

```json
{
  "id": "manor:bridge",
  "mode": "forward_only",
  "auto_jump": false,
  "max_jumps": 0,
  "max_stuck_ticks": 20,
  "failure_capture": {"screenshot": true, "history_seconds": 5}
}
```

把以上配置保存为 `case.json`，命令中的地图、路线和实例名称按本地工程填写。

```sh
python -m blockstudio journey map.json route.json -o out/route
python -m blockstudio playtest out/route/gamebridge.json case.json --name lab --scene map.json
python -m blockstudio playtest out/route/gamebridge.json case.json --name lab --scene map.json --execute -o out/walk-01 --enforce
python -m blockstudio playtest-check out/walk-01/plan.json out/walk-01 --scene map.json
python -m blockstudio playtest-compare out/walk-01 out/walk-02 --max-extra-ticks 8 --enforce
```

- `--offset X Y Z` 是从路线世界脚底位置到实机位置的整数平移。预检与执行使用同一平移。门区、地标和报告中的 `world` 使用原图世界坐标。轨迹中的 `feet` 和 `server_feet` 是实机连续坐标。
- 预检读取当前会话和玩家状态，检查起点、维度与场景版本。它无法确认整个存档已按图放置。只有显式传入 `--execute` 才会按键。CLI 执行需要新的输出目录，结束时释放按键，并尝试恢复暂停和自动跳跃设置。
- 传入 `--scene` 可导出附近的方块、组件、生成节点和可交互的 3D 轨迹。支持场景、分层关卡、结构 NBT 和固定地图，可配合 `--markers` 使用。大范围路线只在终点或失败位置附近生成 3D 预览，俯视轨迹保留全程。
- 一次运行对应一个场景版本。旧的 `plan.json` 与旧地图一起复核。修改地图后重新生成计划，向新一轮 `playtest` 传 `--baseline out/walk-01`，可同时使用 `--max-extra-ticks 8`。

## 移动与验收条件

默认 `clock=realtime`，从开始移动到停止时保持服务器连续运行，按服务端 tick 计时。采样间隔是下限，桥通信和渲染延迟会使间隔变长。可用 `clock=stepped` 做受控分步测试，此时客户端在服务端暂停期间仍可能移动，追逐与逃生请使用实时模式。报告的 `elapsed_ms` 包含桥通信与现场准备时间。失败记录的 `history` 按模拟秒截取，`recent_inputs` 按实际秒截取。

| mode | 行为 |
| --- | --- |
| `forward_only` | 起点按首尾方向对准一次，持续按 W，禁止转向、疾跑和跳跃。适合直坡 |
| `walk` | 允许按路径转向，禁止疾跑和跳跃 |
| `normal` | 允许遇到较高台阶时按跳跃键，记录输入与实际事件 |
| `sprint` | 按住前进和疾跑键，必须观测到实际疾跑 |
| `explore` | 依次穿过指定房间或出口，可要求进入前已看见引导物 |
| `sight` | 从实际玩家位置、朝向和原场景碰撞几何核对地标 |
| `chase` | 追兵需要保持目标、通过指定区域并在终点跟上玩家 |
| `escape` | 起点必须有追兵，抵达出口时仍需存活且满足脱离距离 |

每个测试要求 `id` 和 `mode`，可显式指定 `format` 为 `blockstudio.playtest/1`。同一个验收目标应保持稳定 ID。默认采样间隔 `interval=2`，可设 1 至 4。模拟预算 `max_ticks=1200`，向下一节点连续 `max_stuck_ticks=20` 个模拟 tick 无明显进展即停止，偏离目标超过 `max_drift=3` 格停止。默认水平、垂直容差 `tolerance=0.68`。短距离采样跨越中间节点时检查线段，首尾都要有客户端和服务端位置确认。

可选上限包括 `max_jump_inputs`、`max_jumps`、`max_wall_hits`、`max_head_hits`、`max_damage` 和 `max_detour`。路程比为采样折线长度除以计划长度，伤害按相邻采样的生命值下降累计。碰撞按连续接触的起点计数，采样之间的瞬时事件可能遗漏。上升采样 `ascents`、离地时间和跳跃按键数量各自独立。步行验收不会把站在地面上的垂直碰撞计为顶头。

## 房间、视线和战斗

```json
{
  "id": "manor:hall",
  "mode": "explore",
  "gates": [
    {"id": "room", "box": [4, 127, 5, 8, 130, 10]},
    {"id": "door", "box": [9, 127, 5, 11, 130, 8], "cue": "lamp"}
  ],
  "landmarks": [{"id": "lamp", "at": [10, 130, 6], "start": 0, "end": 8}],
  "max_detour": 1.3
}
```

`gates` 使用有序、含边界的连续世界坐标范围，按服务端脚底采样。门区要足够覆盖采样间距。配置 `cue` 时，进入前必须至少看见一次对应地标。地标沿用 `journey` 的 `at` 或 `points`、`group` 和节点区间。默认要求主要地标在区间内至少可见一次，`required=false` 可选。视锥采用 `fov=70`、`aspect=16/9`、`eye_height=1.62` 与 128 格范围，按实际客户端设置调整。遮挡记录包括阻挡方块和节点。判定依赖原图几何，动态门、粒子和临时建筑仍需查看实机画面。探索是沿已规划路线检查自然引导条件，不能据此断定首次游玩的玩家一定能自行找到出口。

```json
{"id":"hall:chase","mode":"chase","target":{"id":"guard"},"max_gap":10,"max_lag_ticks":20,"gates":[{"id":"door","box":[9,127,5,11,130,8]}]}
```

```json
{"id":"hall:escape_east","mode":"escape","target":{"id":"guard"},"max_gap":7,"escape_distance":10,"max_damage":4}
```

`target` 选游戏内已存在的受控实体 ID 或 `{"uuid":"…"}`。起点要求该实体存活、启用 AI、锁定观察者且距离在 `max_gap` 内。全程检查 UUID。追逐允许短暂掉队，默认 20 tick，终点必须恢复跟随。逃生允许脱离仇恨，但仍要看到同一只活着的追兵并满足终点间距。死亡、卸载、换怪不会被误判为成功逃脱。

## 证据、回归与接口

- `run.json` 保存计划摘要、验收规则、实测轨迹、输入、指标与会话绑定。判断时先看 `reached` 与 `outcome`。只有 `passed` 表示全部达标，`failed` 表示明确失败，`unverified` 表示完成路线但缺少所要求的证据。未观测到的数据使用 `null`。CLI 和 JSON request 可用 `--enforce` 使未通过或出现回归时返回错误。
- `failure.json` 包含坐标、节点、附近方块和操作记录，默认保留最近 5 个模拟秒。截图在清理按键后、恢复暂停前拍摄。摄影失败会留下 `photo_error`。关卡画面、实例标识和回执应留在本地。
- `index.html` 可拖动时间轴观察俯视路线、高度和按键。提供场景时打开 `preview.html` 可看 3D 轨迹，按 T 显隐。橙色虚线为计划，青色为本次实走，紫色为上次实走，粉色为追兵，红点标出未通过的位置。实走轨迹是叠加标注，可以穿透墙体显示。若可视化失败，原始回执和现场仍保留，原因写入 `review-errors.json`。
- 基准需要相同的关卡 ID、路线 ID、端点、维度和验收规则，允许地图版本或中间路径变化。丢失验收通过状态、无法抵达、已知跳跃或碰撞次数增加以及超出指定耗时增量会触发回归。缺失数据不计算差值。游戏模拟 tick、输入的客户端 tick 与实际耗时不应混用。
- GameBridge 适配读取 `observe.player.autoJump` 或 `settings.autoJump`，可用时暂时设置并恢复。实际跳跃取 `player.jumpCount` 累计计数之差，碰撞取 `horizontalCollision` 和 `headCollision`，或联合 `verticalCollision` 与 `verticalCollisionBelow` 判断顶头。这些扩展字段需要对应的桥端支持。旧版桥仍可实走、截图、测量距离与停滞。严格零跳跃需要观测到自动跳跃关闭及实际跳跃计数。
- Python 导出 `playtest(bridge, plan, spec, scene=..., execute=True, output=...)`、`playtest_suite(entries, ...)`、`check_playtest(plan, receipt, scene=...)`、`compare_playtests(before, after, max_extra_ticks=...)`。传入 `baseline` 后，本次实走回执中的 `regression` 会列出相对基准的退化原因，单次 `passed` 仍只表示本轮规则是否满足。MCP 提供只读的 `check_playtest`、`compare_playtests`。复核检查回执内部一致性，传场景还会重算视线。它不认证回执的来源。

## 多起点与示例

```json
{"cases":[
  {"name":"east","plan":"east/gamebridge.json","case":"escape-east.json","scene":"map.json"},
  {"name":"west","plan":"west/gamebridge.json","case":"escape-west.json","scene":"map.json"}
]}
```

`playtest-suite suite.json` 先预检所有起点。各项路径相对清单所在目录，每项使用独立、已就位的实例，避免上一轮的位置、仇恨或伤害影响下一轮。`--execute -o out/escape --enforce` 依次执行并保存 `suite.json` 与各自的证据。Python 的 entries 每项以 `bridge` 对象替代 `name`，用 `spec` 替代 `case`。

安装并配置好本地 GameBridge 后，可在 BlockStudio 目录运行以下可选集成示例。每次创建并关闭独立的平坦生存实例。第二次故意让静态规划忽略一面红墙，用来验证卡住取证。

```sh
python -m examples.playtest_live --execute -o out/stairs
python -m examples.playtest_live --execute --blocked --baseline out/stairs/ascent -o out/wall
```
