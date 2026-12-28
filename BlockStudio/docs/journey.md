# 混合寻路、玩家引导与 GameBridge

`journey` 对一条完整路线求解。搜索状态会区分脚下坐标、移动模式、剩余氧气、航向、直行距离与指定行程的阶段。输出包含一条最低成本路径、换乘动作、拒绝原因、玩家视角和可以交给 GameBridge 的被动计划。普通步行多目标距离回归仍可用 [routes](level.md)。

## 运行独立港口示例

从源码目录运行。Python 3.11 以上即可进行离线寻路。第一人称渲染需要本地 Chrome、Edge 或 Chromium，可设置 `BLOCKSTUDIO_BROWSER`。示例只使用合成几何和自定义颜色。

```powershell
python -m examples.journey_lab -o out/tide --shots 12
python -m blockstudio journey out/tide/harbour.json out/tide/route.json --offset 21 --limit 4
python -m blockstudio guide --topic journey
python -m blockstudio guide --topic manual.journey
```

无浏览器时给示例传 `--shots 0`。从 `out/tide/review/index.html` 看第 7 步登船、第 23 步下潜。横轴为节点序号，纵轴为世界高度，橙色区间显示缺少可见引导物的路段。例中总共 41 步，有些转角没有看到地标，必需地标和最长盲段仍满足本例设定的标准。

| 文件 | 内容 |
| --- | --- |
| `harbour.json`、`route.json` | 可以重复使用的地图和请求 |
| `review/journey.json` | 完整诊断，包括 `nodes`、`legs`、`examples`、`guidance` |
| `review/gamebridge.json` | 找到路线才生成。世界脚底坐标、朝向和换乘标记。没有控制指令 |
| `review/views/guidance.json` | 可见比例、遮挡源、转角与盲段 |
| `review/views/step_NNNNN.*` | 原图、`.camera.json` 与 `.bspick`。使用原图像素和左上角原点查询 |

```python
from blockstudio import pick

h = pick("out/tide/review/views/step_00030.png", 384, 156)
print(h["world"], h["node"]["uid"])  # (18, 7, 7) @arch
```

## 请求格式

下面是港口的简化请求。可将它保存到 `out/tide/short.json`，执行 `python -m blockstudio journey out/tide/harbour.json out/tide/short.json -o out/short --enforce`。输出目录需要未被占用，检查失败时仍会保存报告。

```json
{
  "format": "blockstudio.journey/1",
  "id": "crossing",
  "space": "world",
  "from": [18, 12, 38],
  "to": [18, 3, 3],
  "start_mode": "walk",
  "goal_mode": "dive",
  "itinerary": ["walk", "boat", "dive"],
  "modes": {
    "walk": {"engine": "tiles"},
    "boat": {"surface_y": 12, "turn_steps": 2},
    "dive": {"type": "swim", "surface_y": 12, "max_depth": 10, "air": 40}
  },
  "flags": ["ticket", "suit"],
  "transfers": [
    {"id": "pier", "from": "walk", "to": "boat", "at": [18,12,32],
     "exit": [18,12,30], "action": "board", "requires": ["ticket"]},
    {"id": "bell", "from": "boat", "to": "dive", "region": [18,12,15,18,12,15],
     "offset": [0,-2,-1], "action": "dive", "requires": ["suit"]}
  ],
  "guidance": {
    "every": 3, "shots": 0, "water_range": 18, "max_blind": 16,
    "landmarks": [
      {"id": "signal", "at": [18,15,16], "start": 0, "end": 20, "required": true},
      {"id": "gate", "at": [18,7,7], "start": 29, "end": 34, "required": true}
    ]
  }
}
```

支持场景 JSON、结构 NBT、固定体素地图、分层关卡和 Python 的 `PackedMap`。可通过 `--profile`、`--catalog`、`--strict`、`--assets` 指定验证和渲染资源。固定地图的外置标记可传 `--markers`。

- 必填 `id`、`from`、`to`、`start_mode`、`goal_mode`、`modes`。默认使用世界坐标，`space: local` 使用地图局部坐标。坐标按 XYZ 排列。点位可引用标记路径或 `@uid`。报告统一用世界坐标。
- 导航点的 X、Z 是脚底中心所在方块，Y 是站立面或身体底面，倒置时为接触的顶棚方块。碰撞行走支持半砖高度。可指定 `dimension` 资源名供实机核对。显式 `bounds` 为含端点的六数数组，约束搜索锚点，碰撞仍查完整地图。
- 默认以相同成本计每次移动。模式与换乘各自可指定正整数 `cost`，最小化总成本。`steps` 是边数，包含换乘。省略 `itinerary` 由搜索选择路线，提供列表则必须按指定顺序完成各阶段。只通过 `transfers` 切换模式。
- `flags` 是本次检查固定具备的能力。模式、换乘和轨迹可用 `requires` 声明全部所需标记。门票和装备的获得或消耗需分情景验证。每条换乘是单向边，反向需要另写。起点选 `at` 或 `region`，终点选绝对 `exit` 或相对 `offset`，默认原地。可指定 `action` 和中间点 `via`。默认校验两端的模式条件，允许传送等不连续机制。需要检查中间通道时用 `via`，逐段按来源身体的包围盒保守检测，普通步行无需另写换乘。
- `limit` 是搜索展开上限，默认 200000，最大 2000000。超出时返回 `reason=budget`，表示尚未判定。其余失败区分 `invalid_start`、`invalid_goal`、`disconnected`。查看 `rejected` 和 `examples` 排查曾拒绝的候选边，不能仅凭出现次数判定唯一原因。CLI 的 `--offset` 和 `--limit` 用于节点分页，`--full` 输出完整结果，`--enforce` 在不可达或引导硬检查失败时返回失败状态。

## 移动模型和扩展

每个模式以自定义 ID 命名。`type` 省略时取 ID。通用 `body` 使用 [实体尺寸](analysis.md)，默认宽和深 0.6、高 1.8，`eye_height` 默认取身高的 90% 且最多 1.62。碰撞资料缺失时会标出 `approximate_collisions`。单位均为格。

| type | 规则 |
| --- | --- |
| walk | 复用地面检查。默认 `engine=collision`。单列整数脚点可用 `tiles` 和 `tiles.passable`、`tiles.unsupported`。支持 `movement=walk` 或 `jump` |
| swim | 上下和四向共六邻，身体占用的体素都必须是 `water` 列表中的方块，默认水和气泡柱。浅水姿态可调低身高。指定 `surface_y` 表示水面以上第一格的 Y。可限制 `max_depth`。正数 `air` 以移动步数计，默认 0 表示不限制。头顶到达指定水面或头部进入 `refill`（默认气泡柱）回满 |
| boat | 默认宽深 1.4、高 2，按方块中心保守取整，通常要三格宽航道。水面下整个船体覆盖区需满足 `draft` 格水深，默认 1。正数 `turn_steps` 限制转向前最少直行格数并禁止直接掉头。可锁定 `surface_y` |
| inverted | 检查顶棚下表面、下方净空与四向连续性。可用 `support` 列表限制材质，`body.support=full` 要求整个覆盖区都有支撑 |
| rail | 读取原版轨道的 `shape`，只连接朝向和高度相接的两端，支持弯道和坡道。`rails` 可列出 Mod 方块模式。提供显式 `tracks` 时该模式只按指定轨迹走，默认双向 |
| airflow | 按指定 `tracks` 飞行，默认单向。稀疏控制点逐格插值，检查相邻节点间扫过的包围盒，能发现斜向穿角 |
| custom | 由可信 Python 代码注册规则。JSON 只引用规则名 |

`tracks` 的每项指定唯一 `id`、模式 ID `mode`、至少两个点的 `path`、可选 `bidirectional` 和 `requires`。同一模式共用格点的轨迹可换线。需要隔离的线用不同模式 ID。轨迹可表达开发者给定的气流和特殊载具路径。上述检查不推演船只惯性、轨道动力、真实耗氧时间或 Mod 施力。

```python
from blockstudio import MovementRule, audit_journey, open_map

scene = open_map("out/tide/harbour.json")
spec = {
    "id": "wind", "start_mode": "airflow", "goal_mode": "airflow",
    "from": [18, 13, 32], "to": [18, 13, 26],
    "modes": {"airflow": {}},
    "tracks": [{"id": "gust", "mode": "airflow",
                "path": [[18, 13, 32], [18, 16, 29], [18, 13, 26]]}]
}
print(audit_journey(scene, spec)["steps"])

# 自定义传送踏板。回调接收局部整数脚点。本例仅允许两个已知净空的踏板。
pads = {(18, 12, 38), (18, 12, 32)}
rule = MovementRule(lambda scene, p: p in pads,
                    lambda scene, p: sorted(pads - {p}))
spec = {"id": "pads", "space": "local", "from": [18,12,38], "to": [18,12,32],
        "start_mode": "pad", "goal_mode": "pad",
        "modes": {"pad": {"type": "custom", "rule": "paired"}}}
print(audit_journey(scene, spec, rules={"paired": rule})["nodes"])
```

## 玩家视角检查

`reachable` 只管是否找到路径。`passed` 还要求所有必需地标在各自区段内至少可见一次，并且没有超过阈值的盲段。可以对同一份 `journey.json` 重新指定引导物，无需重新搜索。

```python
from blockstudio import audit_guidance, open_map
from blockstudio.common import load

scene = open_map("out/tide/harbour.json")
g = audit_guidance(scene, "out/tide/review/journey.json",
                   {**load("out/tide/route.json")["guidance"], "shots": 0})
print(g["blind_spans"], g["warnings"])
```

- 按到达方向观察，起点使用前进方向。每 `every` 步取样一次，默认 4，同时覆盖首尾、转角及其下一步、换乘和地标区间边界。倒置镜头翻转上下方向。水平与垂直视场由宽高和垂直 `fov` 共同决定，默认 768 × 432、70°。
- `landmarks` 中每项需要 `id` 和 `at` 或 `points`。采样面向方块中心，可使用入口空格作为目标。最多 64 点。`start`、`end` 是含端点的节点序号。独立调用时 `space` 默认 world，嵌套时继承路线。可用 `group` 允许射线先接触目标组件或子组件。透明玻璃和水不会阻断视线。遮挡按碰撞几何近似，未模拟粒子、真实雾效、材质明暗或玩家注意力。
- `visible_samples` 统计同时位于视野、视距内并有通视的采样点。报告区分 `offscreen`、`range`、`occluded`。检查 `blocker.world`、`state` 和 `node` 可回到挡路的组件。默认 `max_range` 为 64，潜水可设更短的 `water_range`。`max_blind` 默认 12，按取样时没有可见引导物的跨度估算。精确检查每步时将 `every` 设为 1。
- `required=true` 的地标在区间内完全不可见时检查失败。竞争物用 `role=competitor` 并给出估算尺寸 `size`，按距离、方向和可见占比对比。竞争物更显眼或关键位置缺少提示会产生复查建议。
- 有输出目录时 `shots` 默认 6，范围 0 到 32。优先选择端点、换乘和地标边界，再选警告和转弯。视图只展开附近方块，`radius` 取 4 到 32，默认 24。远处的地标可能超出渲染范围，射线仍查询原图。相机文件以本批裁剪体积为原点，`frame.crop`、`eye`、像素反查的 `world` 使用世界坐标。大地图建议让视距与裁剪半径接近。

## GameBridge 实机核验

需要验证整段只按 W、统计碰撞或比较两版通行体验时，把这里生成的 `gamebridge.json` 交给 [playtest](playtest.md)。下文的 `journey-run` 面向混合路线，遇到高差可主动按跳跃键。

`gamebridge.json` 的格式为 `blockstudio.gamebridge-route/1`。每个节点包含 `index`、整数方块或站立面 `world`、连续位置 `feet`、`mode`、`kind`、`action` 及换乘信息。X、Z 加 0.5，倒置锚点 Y 减去身高。从第二节点给出进入时参考角度 `aim`。仅执行时需要独立安装 GameBridge Python 包，需可导入 `gamebridge.client.Bridge`。安装 BlockStudio 或生成路线均不会自动启动游戏。

```powershell
python -m blockstudio journey-run plan.json --name lab --offset 0 0 0
python -m blockstudio journey-run plan.json --name lab --offset 0 0 0 --execute --photo 1 -o out/lab-run.json
python -m blockstudio journey-check plan.json out/lab-run.json
```

1. 先在独立测试会话中准备路线对应的真实地图、载具和玩家。合成港口主要用于离线检查。`--offset` 是从路线**世界坐标**到实机世界坐标的整数平移。工具不会自动叠加地图原点或 `blockOrigin`。建议路线指定维度。预检只读取状态，`ready` 反映起点、乘坐和玩家状态，不校验全部地图方块。
2. 明确传入 `--execute` 并给出新的回执路径才会发送输入。切换到第一人称，按短脉冲移动，观察实际玩家再调整。可重复 `--photo` 记录指定节点的实机截图路径。默认每点最多 16 次尝试、整条 1000 次脉冲、到达半径 0.68 格，可用 `--attempts`、`--max-inputs`、`--tolerance` 调整。结束时清理按键，原先冻结的会话恢复冻结。执行会改变玩家位置和朝向。
3. `board` 要求准星命中相应载具，换乘后核对乘坐状态。轨道和气流需要游戏内机制本身推动。特殊机制可传 `follow_route(bridge, plan, controls={"launch": handler}, execute=True, output=...)`，回调 `handler(bridge, node, actual, target)` 接收动作、实测玩家状态和目标坐标，每次做一次有界操作。按动作名优先、其次按移动类型匹配。规划器的 `MovementRule` 与实机输入处理器分开注册。
4. 回执 `blockstudio.gamebridge-run/1` 保存会话绑定、输入脉冲、客户端有序检查点、服务端位置和失败节点。核对逐点距离、乘坐状态、计划摘要及服务端终点。核验能发现错配和内容改动，不证明来源真伪，也不证明每个 Mod 事件确实触发。失败时从 `failure.index`、`feet`、`target` 检查卡点。实机记录可能包含会话 ID 和本机路径，请保留在本地。

已具备本地 GameBridge 实验环境时，可显式运行 `python -m examples.journey_live --execute -o out/live-lab`。脚本申请新建平坦生存测试世界，放置自制码头，分段验证步行和入水，关闭该实例。它依赖 GameBridge 的启动器、测试场和出生规则。常规 `journey-run` 不负责启动、重置、放置或传送。

## Agent 接口

Python 提供 `audit_journey`、`MovementRule`、`audit_guidance`、`bridge_plan`、`follow_route` 和 `verify_run`。常规 CLI 命令也可通过 `request` 调用。示例直接传入 JSON 请求体。

```python
from blockstudio import request
from blockstudio.common import load

r = request({"command":"journey", "args":["out/tide/harbour.json","-"],
             "stdin":load("out/tide/route.json"), "options":{"offset":22,"limit":3}})
print(r["nodes"])
```

MCP 工具 `audit_journey` 接收工作区内 `file`、`request` 及可选的 `markers`、`strict`、`limit`、`offset`、`tag`。指定新 `tag` 才在工作区输出文件。`verify_journey_run` 接收计划和回执的相对路径 `plan` 与 `receipt`。MCP 接口不提供操控游戏或加载 Python 回调的能力。
