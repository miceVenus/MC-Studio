# 整图完整性、多状态路线和多片结构清点

[操作手册](API.md) · [关卡与寻路](level.md) · [Mod 资源](bridge.md) · [实测记录](verification.md)

## 最短工作流

在仓库根目录运行。示例独立生成压缩地图、可开关的断桥层、两条路线和含两个模板的小型数据包。无需 Minecraft、Mod 或游戏存档。每个 `-o` 指向一个新目录，保留之前的证据。

```powershell
python -m examples.audit_lab -o out/lab04
python -m blockstudio integrity out/lab04/map.json out/lab04/integrity.json --limit 4
python -m blockstudio states out/lab04/map.json out/lab04/states.json --enforce
python -m blockstudio structure demo:gate out/lab04/pack --kind spawner
python -m blockstudio guide --topic manual.audit
```

运行样例后打开 `out/lab04/integrity/index.html`、`states/index.html`、`structure/index.html`。第一份报告故意留下四个问题，后两份可作为成功基准。安装 wheel 后可以直接用三个命令。示例脚本在源码包内。

`integrity` 和 `states` 接受场景 JSON、分层关卡、普通结构 NBT 与紧凑地图。可传 `--profile`、`--catalog`、`--strict`，紧凑地图可另传 `--markers`。规则文件用 `-` 从标准输入读取。默认返回一页，`--offset 0 --limit 16` 控制页码范围，单页最多 256 条。`--full` 返回完整报告，`-o` 始终保存完整报告。默认退出码表示命令是否执行成功，检查结论看 `passed` 或 `inventory_complete`。加 `--enforce` 后检查未通过返回 2，仍然写出报告。

## 整图检查

```python
from blockstudio import PackedMap, audit_integrity, audit_supports, open_map, render_issues

view = open_map("out/lab04/map.json")
# 外部生成器也可直接提供一字节调色板索引，Y 连续
# view = PackedMap([sx, sy, sz], palette, buffer, origin=[x0, y0, z0], id="demo:world")
report = audit_integrity(view, {"anchors": [[-4, 71, -1]]}, output="out/check-01")
print(report["counts"], report["issues"][:2])
```

支持 `PackedMap`、`LevelView`、编译后的场景。整图沿竖列识别连续区段，通过 X、Z 邻列之间的重叠合并六面连通组。只保留扫描边界上的组和有界样本。地形和对象层按最终覆盖顺序读取，显式空气会切断连接。不要求写回底图，也无需把每格实例化为 Python 方块对象。输入索引为 `(z * sx + x) * sy + y`，索引使用局部坐标。自定义存储格式由外部生成器解码。

```json
{
  "format": "blockstudio.integrity/1",
  "space": "world",
  "ground_y": 0,
  "anchors": [[0,81,0]],
  "ignore": ["minecraft:water","minecraft:lava","aoa3:tar","minecraft:lily_pad","minecraft:fern"],
  "rules": [
    {"id":"vines","match":["minecraft:cave_vines"],"direction":"up","through":["minecraft:cave_vines_plant"],"accept":["alexscaves:pewen_log","alexscaves:pewen_wood","alexscaves:limestone"]},
    {"id":"gravity","match":["minecraft:sand","minecraft:gravel","minecraft:*_concrete_powder"],"deny":["minecraft:short_grass"]},
    {"id":"cache","match":["minecraft:barrel"],"clearance":1}
  ],
  "samples": 4,
  "limit": 256
}
```

- 默认用世界坐标，`space: "local"` 切换输入。输出固定为世界坐标。默认地面为地图底层。组内任一格高度不大于 `ground_y`、碰到明确锚点、或本身匹配 `anchor_blocks` 即有支撑。`ground_y: null` 取消底层支撑。锚点必须在范围内且属于选中材质，空锚点会报坐标错误。锚点只支撑自己的连通组。
- `include` 默认全选，`ignore` 默认排除原版水与熔岩。自定义列表会替换默认列表，三类空气始终排除。匹配器接受带命名空间的 ID、通配符及属性子集，例如 `minecraft:wall_torch[facing=east]`。不会自动猜测 Mod 流体和植物规则。
- 缺省执行一次全图连通扫描。设置 `groups` 后，每组独立扫描并继承顶层的 `include/ignore/ground_y/anchors/anchor_blocks`，组内同名项覆盖。可使用 `{"groups":[{"id":"all"},{"id":"roots","include":["demo:root","demo:trunk"],"ground_y":null,"anchor_blocks":["demo:trunk"]}]}` 查找已经脱离树干、却仍触碰地面的根段。各组可重复覆盖同一格，计数按组独立。空数组只跑附着规则。
- `rules` 中每项用 `match` 匹配待检方块，独立于连通分组。沿 `direction`（默认 down，另有 up、north、east、south、west）追过连续的 `through`，首个终点须通过 `accept` 白名单且不在 `deny` 中。省略 `accept` 时要求非空气且未被顶层 ignore 忽略。`clearance` 另要求本格正上方 0–256 格为空。地图外没有已知支撑或可用净空。可单独调用 `audit_supports(view, rules, output=...)`。这些是声明式检查，不执行方块更新、重力模拟和 Mod 逻辑。
- `region: [x0,y0,z0,x1,y1,z1]` 按双端包含的盒子筛选异常。支撑追踪保留整张图，区域内只要有一个异常样本就返回该组的完整包围盒与格数。`groups[].unanchored` 是全图数量，`reported` 是命中区域的数量。不要先裁剪地图。
- 诊断报告写入 `integrity.json`。每条记录包含 `world`、`bounds`、`blocks`、`samples` 和可用的图层、组、节点等来源，附着异常还给出 `neighbor`。默认每组最多 4 个样本，可设置 1–16。规则文件中的 `limit` 限制明细留存量（1–10000），不影响总数。超出部分计入 `truncated`，可配合区域重查。默认不修改地图。
- `issues.png` 用高度底图和代表点表示异常，红色为悬浮组、黄色为支撑缺失、蓝色为净空不足。共用 XZ 的样本可能重叠。打开同目录的离线 HTML 可搜索方块、世界坐标和生成节点，点击选中最近样本。`render_issues(report, output=None, scale=None)` 可根据已留存明细另绘坐标图，返回 PNG 字节。

## 多状态路线

```json
{
  "format":"blockstudio.states/1",
  "space":"world",
  "engine":"tiles",
  "states":[
    {"id":"intact"},
    {"id":"broken","layers":{"collapse":true}},
    {"id":"player","layers":{"collapse":true},"compare_to":"broken",
     "patches":[{"at":[0,63,-9],"if_block":"minecraft:air","block":"minecraft:stone"}]}
  ],
  "routes":[
    {"id":"bridge","from":[-24,64,-9],"to":[24,64,-9],"bounds":[-28,62,-12,28,67,-6],
     "expect":{"*":"open","broken":"closed"},"permission":"需要独立检查门权限"},
    {"id":"backup","from":[-24,64,10],"to":[24,64,10],"bounds":[-28,62,9,28,67,13]}
  ]
}
```

调用 `audit_states(view, spec, output=...)`。状态数 1–64，每项都从同一份未修改的地图开始。可在分层地图上通过 `layers` 按 UID 临时启停已有层，再按 `patches` 覆盖指定坐标，显式空气真正删除地板。重复坐标或越界会报错。可选的 `if_block` 与叠层后的完整状态比较，条件不符计入 `skipped`。同材质的玩家重放不能只靠方块 ID 区分，需要上游提供编辑记录并据此构造补丁。没有隐式状态继承。`compare_to` 只用于比较，默认对比第一项，也可指定已运行的状态或 null。

路线、引擎、实体、步高、搜索预算和走廊设置沿用 [routes](level.md)。每条路线可按状态设置 `expect` 和 `permission`，单值适用于所有状态，字典须列全或提供 `*` 默认值。权限只作文字说明。通行结果不会授予逻辑门或跨维权限。

| 期望 | 通过条件 |
| --- | --- |
| open（默认） | 路线可达且通过适用的路径预算 |
| closed | 端点有效，搜索确认 disconnected。搜索超限和无效端点均不能证明断路 |
| record | 只记录实际结果，不据此判定失败 |

`states.json` 保存全量路线，`states[].routes[].change.first_break` 给出复走旧路时首处失效的步号、世界坐标、支撑或障碍。`result` 区分 open、closed、invalid 和 inconclusive。打开 `index.html` 点选状态可查看该状态的路径、旧路线和剖面。

## 多片结构只读解析

```powershell
python -m blockstudio structure demo:gate out/lab04/pack --section connections
python -m blockstudio structure aoaplus:precasia/kaiyu_temple $jar --kind spawner -o out/kaiyu
```

Python 入口为 `inspect_structure([jar, pack], "namespace:path", spec, output=...)`。也可传单个路径。命令第一个位置参数可写结构 ID 或 JAR 内的 `data/<namespace>/worldgen/structure/<path>.json`。依次列出 JAR、ZIP 或数据包目录，后者优先。命名空间按每个引用独立解析。工具只读配置、模板池和 NBT，不执行 Java。

- 支持 single、legacy single、list、empty 元素，跟踪 fallback 池、旧版 structures 目录、跨包覆盖、重复引用与循环。权重和处理器声明保留在池中。按原始模板去重统计。多调色板模板默认使用第 0 套，可通过 `--rules` 的 `palette_index` 指定。不会修改模板或迁移版本。
- 内置 jigsaw、structure_block、spawner，默认匹配常见容器与 ID 含 `_trap_` 的陷阱。自定义规则形如 `{"match":{"trap":["demo:spikes","demo:*_trap_*"],"altar":["demo:altar"]}}`，同名分类替换默认模式。按方块匹配的陷阱仅是清点候选。
- `--section` 可选 blocks、templates、pools、connections、unresolved。默认 blocks，可用 `--kind` 筛选。输出 `structure.json` 保留来源、条目路径、摘要、模板局部坐标、刷怪实体、接口朝向与候选连接。HTML 显示前 20000 条交互记录，完整清单见 JSON。
- 连接按接口池与 target/name 建立候选关系，不做朝向适配、旋转预拼、权重抽取、地形投影、处理器或自定义生成模拟。`simulated` 始终为 false。未知结构类型会在 `unresolved` 中标明，仍可从有效 start_pool 清点。缺失模板、池、目标和不支持的元素会使 `inventory_complete` 为 false。仅自定义结构类型提示不阻止清点通过。

## Agent 接口

```json
[
  {"command":"integrity","args":["out/lab04/map.json","-"],"stdin":{"region":[-16,65,-20,-8,74,-12]}},
  {"command":"states","args":["out/lab04/map.json","out/lab04/states.json"],"options":{"enforce":true}},
  {"command":"structure","args":["demo:gate","out/lab04/pack"],"options":{"kind":"spawner"}}
]
```

通过 Python `request` 或 CLI `python -m blockstudio request batch.json` 顺序运行。MCP 暴露 `audit_integrity`、`audit_states` 和 `inspect_structure`。传 `file`、可选 `request`、`limit`、`offset` 与 `tag`。多状态查询必须提供 request。结构清点的 file 为首个包，另传 `structure` 与可选 `overlays`、`section`、`kind`。所有文件位于 MCP 工作区，提供 tag 时将离线报告发布到 `out/levels/<tag>`。
