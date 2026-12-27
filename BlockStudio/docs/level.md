# 固定地图、分层编辑与路线回归

可以保留自己的 Python 地图生成器。只想检查地图时，直接交给 `routes`。想把局部建筑做成能反复开关和调参的组件时，用 `Level` 引用底图和普通 `Scene`。两种入口可以使用同一份路线清单。

## 五分钟验证一轮改版

在源码根目录运行。示例只依赖本仓库与 Python 标准库，创建一个独立测试场。

```powershell
python -m examples.level_lab -o out/lab
python -m blockstudio level inspect out/lab/level.json --at 0 64 8 --world
python -m blockstudio routes out/lab/level.json --before out/lab/before.json -o out/compare --enforce
python -m blockstudio level edit out/lab/level.json out/lab/remove.json --dry-run
```

- 先看 `out/lab/current/index.html`。主路从 54 步变为 16 步，北侧备用通道保持 10 步。两次输入是独立的工程版本。
- 点“3D 预览”打开整个测试场。右侧可以沿 Y 轴查看剖面。也能直接打开 `current/preview.html`。
- 试改关闭桥梁层会让主路多走 38 步。`--dry-run` 不改源文件，也不写历史。加 `--enforce` 可以在路线失败时拒绝保存。
- `out/lab/structure/resources` 展示同一选区怎样回到原生结构管线。`examples/level_lab.py` 给出了建模、贴地、分层、调参、路线比较、3D 预览和结构导出的完整过程。

所有导出目录都应使用新路径。`routes` 和 `level build` 在临时目录完成文件写入及检查后再发布。

## 直接检查现成地图

```powershell
python -m blockstudio routes room.json --from start --to gate --to storage --max-steps 80 -o out/a
python -m blockstudio routes room.json --from start --to gate --to storage --max-steps 80 --max-increase 4 --baseline out/a --enforce -o out/b
python -m blockstudio routes source.nbt suite.json -o out/native
python -m blockstudio routes map.nbt suite.json --markers points.json -o out/fixed
```

`--from` 和 `--to` 接受标记路径或精确 UID。在 PowerShell 中请给以 `@` 开头的名称加引号。只给 `--from` 时按名称顺序检查其余标记。只有部分标记是有效脚底点，例如宝箱本身会阻挡玩家。为可交互目标配置 `reach`，或专门设置一个脚底标记。

`open_map` 可读取 `blockstudio.scene/1`、`blockstudio.level/1`、普通 Minecraft Java 结构 NBT 和两种固定地图 NBT。普通结构也可先走 `import` 处理旧版本。输入文件不会执行生成脚本。外部 `--markers` 专供固定地图使用。

```python
from blockstudio import audit_routes, open_map, route_summary

scene = open_map("map.nbt", markers="points.json")
suite = {
    "format": "blockstudio.routes/1",
    "space": "world",
    "engine": "tiles",
    "movement": "walk",
    "from": "@entry",
    "routes": [
        {"id": "access", "title": "入口 → 通道", "to": "@passage",
         "policy": {"max_steps": 50, "max_increase": 4}},
        {"id": "supply", "to": "@chest", "reach": 1}
    ]
}
first = audit_routes(scene, suite, output="out/first")
edited = open_map("revised.nbt", markers="revised-points.json")
second = audit_routes(edited, suite, baseline=first, output="out/second")
print(route_summary(second, limit=4))
```

每个检查都有独立的稳定 `id`。清单顶层提供默认规则，单项可以重写。`entity`、`policy` 按键合并，`tiles` 整体替换。每次接受 1 至 256 项。输入坐标依次为 X、Y、Z，代表脚底格。区域用含两端的 `[x0,y0,z0,x1,y1,z1]`。坐标默认为局部值，`space=world` 使用世界坐标，输出路径一律为世界坐标。起终点的 X 和 Z 是整数，Y 可以是 0.5 等实际支撑高度。

## 行走、接近目标与预算

| 字段 | 默认与含义 |
| --- | --- |
| `engine` | `collision` 使用碰撞形状、落脚面与移动过程中的实体包围盒。`tiles` 使用单列占用，适合复现离散地图生成器 |
| `movement` | `walk` 为纯步行。较高台阶需在高侧有方向正确的下半楼梯，上下均检查。`jump` 允许按实体步高越过整格高差并检查净空 |
| `entity` | 默认宽深 0.6、高 1.8、步高与落差各 1。`support=full` 检查所有覆盖列的落脚面。Boss 使用 `collision`，例如 `{"width":2.5,"height":3.8,"support":"full"}` |
| `tiles` | 用 `passable` 追加能穿过的方块 ID，用 `unsupported` 追加不能站在上面的方块 ID。水等流体不提供地面。单列模型宽深至多 1，步高和落差至多 1 |
| `bounds` | 只允许脚底落在指定走廊内。给每条备用通道独立设置，避免另一条捷径掩盖断路 |
| `snap` | 在目标高度上下寻找可站立平面，默认 0.001 格，可设 0 至 2。会同时作用于起点和候选终点 |
| `reach` | 在目标同一高度附近允许的水平曼哈顿半径，范围 0 至 16，默认 0。仅衡量接近目标，交互视线可另用 `analyze` 的 `sight` 检查 |
| `approach` | `shortest` 选最少步数。`ordered` 先按 ΔX 再按 ΔZ 从小到大选首个可达位置，适合复现按固定顺序选点的生成器 |
| `limit` | 每次搜索上限默认 100000，最高 1000000。共用相同起点和行走条件的路线复用广度优先搜索。达到上限时返回 `budget`，可达性仍待确认 |

`collision` 使用目录中的静态形状。没有权威形状的状态列入 `approximate_collisions`。`--strict` 检查注册属性，无法保证运行期动态方块形状。两种引擎均按四向相邻格计步，没有对角捷径、连跳、飞行、传送、玩家 AI 或真实耗时模拟。`jump` 按步高和包围盒检查，未模拟完整抛物线。

| `policy` 字段 | 行为 |
| --- | --- |
| `max_steps`、`min_steps` | 最长与最短步数，既可以避免绕路，也可以发现意外跳关 |
| `max_ratio` | 步数与水平曼哈顿下限的最大倍数。起终点同列时下限为零，倍数记为 `null`，请用步数预算 |
| `max_increase`、`max_growth_pct` | 相对基准最多增加的步数和百分比。未提供基准时列入 `pending_comparisons`，`--enforce` 要求补齐基准。基准为 0 步而当前增长时，增长百分比上限视为超出 |
| `warn_ratio`、`warn_extra` | 默认同时达到 2 倍与额外 16 步时提示绕行。上下同列则只看额外步数。这只是复查建议，刻意设计的螺旋楼梯也可能触发 |

`passed` 表示可达且通过指定预算。`ok` 表示命令执行成功。自动化构建使用 `routes --enforce`，不满足预算时返回结构化错误和退出码 2，若指定了输出目录仍可查看报告。`level edit --enforce` 先比较改前与改后，失败时不会写入源文件。常规 `Scene.route` 会把结果加入 `checks` 并发出诊断，保留继续编辑的能力。原有 `analyze` 中的 `path` 也接受绝对阈值，原来的移动规则仍然有效。

## 比较两版与模拟封路

- `--baseline out/a` 或 `--baseline out/a/routes.json` 读取上次保存的完整报告。命令行摘要不含完整路径，不能当作基准。基准校验覆盖报告内容，并检查地图 ID、路线 ID、端点绑定、活动范围、实体和移动规则。绑定同一标记 UID 的位置发生移动时出现 `anchors_moved`。可以重新设定预算和搜索上限。基准中未参与本次检查的项目列入 `omitted`。
- `--before old.json` 使用当前清单重算旧工程。旧固定地图可以另给 `--before-markers`。使用独立版本时应保留同一个地图 ID 和路线 UID。静态资源配置也应保持一致。
- `--before-closed X0 Y0 Z0 X1 Y1 Z1` 在对照侧禁止脚底经过区域。不提供 `--before` 时会在同一张地图上运行两次。`--closed` 在当前侧封路。两种限制都可以重复指定，坐标遵循清单的 `space`。这只是一项临时通行条件，报告保留封闭范围和输入版本。没有修改任何方块，也不能据此推断历史地图的几何细节。
- 两种基准入口不能混用。Python 参数为 `before`、`before_closed`、`closed` 和 `baseline`。后两个封路参数的格式均为多个六元数组。单次检查可以只传 `closed`。

`routes.json` 记录全路径、实际落脚点、水平下限、额外步数、转弯、累计爬升和下降、起终点净高差以及折线三维长度。`steps` 是边数，起点为第 0 步。`change.delta` 为当前减去对照。`change.state` 可为 `same`、`rerouted`、`shorter`、`longer`、`lost`、`restored`、`unreachable` 或 `inconclusive`。报告还标出公共前后缀、分路与汇合点、两侧独有的格数和旧路首次走不通的位置。障碍能定位到状态、组件与节点时一并返回。`shortcut` 表示相距较近却需要长途绕行的两处坐标，`verified=false` 表示仍需检查拟建连接的净空、地形和玩法约束。

在 `index.html` 中可切换俯视、立体、路线可见性和 Y 剖面。拖动平移、滚轮缩放、双击复位。悬停高度图或用左右键逐步定位。点击关键位置可查看世界坐标，点击“复查”轮换失败与警告。地址栏 `#route=access` 直接定位某一项。底图来自当前版的局部高度与材质分类，大范围采用采样，间距会显示在图中。对照侧显示原路线。完整路径仍按每步保存。

## 分层源文件与编辑

`Level` 接受一份 `blockstudio.level/1` 文档，或用 Python 构造。已有的脚本仍可直接返回 `Scene`，也可以输出普通结构 NBT 或场景 JSON。

```python
from blockstudio import Level, Scene

level = Level("demo:route", (64, 24, 64), origin=(-32, 56, -32))
land = Scene("demo:land", (64, 24, 64))
land.box((0, 0, 0), (63, 3, 63), "minecraft:stone")
level.layer("ground", "terrain", land)

column = Scene("demo:column", (3, 12, 3), params={"height": 8})
column.box((0, 0, 0), (2, {"$expr": "height-1"}, 2), "minecraft:stone_bricks")
level.layer("post", "structure", column, (14, 8, 20),
            params={"height": 9}, fit={"method": "median", "max_shift": 6})

logic = Scene("demo:logic", (64, 24, 64))
logic.marker("start", "spawn", (5, 4, 18), uid="a", role="entry")
logic.marker("end", "point", (25, 4, 18), uid="b")
level.layer("logic", "mechanism", logic)
level.route("visit", "logic/@a", "logic/@b", policy={"max_steps": 30})
level.save("out/site.json")
view = level.compile()
print(view.inspect((-18, 60, -12), world=True))
view.build("out/site-v1", preview=True)
```

- `layers` 从前往后叠加。启用的 `terrain` 必须排在其他层之前。`structure` 和 `decoration` 可以调序，`mechanism` 只保存逻辑标记。`base` 保留给只读固定底图。`uid` 在本关卡中唯一。节点和标记带层前缀，例如 `post/@pillar`。默认使用局部坐标，`space="world"` 使本层的 `at` 和 `fit.protect` 改为世界坐标。`at` 放置子场景的局部零点。子场景内部的世界坐标会先还原为局部值。
- `layer` 的第三个参数可以是 `Scene`、场景字典或工程内相对路径。JSON 中二选一使用 `scene` 或 `file`。子场景中的 `reference` 仍相对其自身文件。`params` 只覆盖已经声明的参数。可把上次检查返回的层级 `revision` 固定在该层。源文件或子引用变化时会报 `stale_revision`。旧版 NBT 可单独读入检查，多层合并前请先迁移到当前游戏版本。
- 省略的格子保留下层内容。明确写空气会挖开下层。`mode=replace` 默认覆盖，`keep` 保留已有实体方块，`error` 在冲突位置报错。`level inspect` 列出覆盖统计和少量样例，`--at` 追溯此处被覆盖的所有层及最终节点。
- `Level.edit(uid, enabled=False)` 可以禁用一层，`Level.order([...])` 调整完整顺序。`Level.compile()` 产生独立快照。`LevelView.audit()` 检查内嵌路线，`LevelView.build()` 自动检查并写入离线报告。分层项目导出时以整图判断路径，`--region` 仅限制三维选区。
- `level edit` 接受 `{"layers":[{"uid":"post","at":[14,8,24],"params":{"height":6}}]}` 或 `{"order":["ground","post","logic"]}`，也能一起提交。`fit`、`params` 等字段整体替换，`null` 删除覆盖。命令先编译前后版本，再写入历史。用 `--expect` 加 `level inspect` 中源文件 `revision` 的前 8 位或更多位防止覆盖并发修改。`snapshot`、`history`、`undo`、`redo`、`restore` 管理关卡文档本身。子文件要单独保存或固定版本。
- 使用内嵌路线时，保留独立的逻辑层可以在关闭建筑后继续定位目标。如果移除了目标 UID，工具会给出 `unknown_marker` 和受影响的路线 ID。先修改测试清单或保留逻辑锚点。

## 贴地与地形融合

整座组件采用一个整数垂直偏移，拱顶、栏杆和内部净高保持相对位置。模型自带 `region` 标记时，可用 `purpose="foundation"` 并给每列声明 `role="bearing"`、`"bridge"` 或 `"overhang"`。只有承重区参与测高。未声明区域时采用各实心列的最低方块。桥洞、屋檐、挑台请显式声明，避免推断出错误的地基。自动处理只作用于先前的地形层和底图。

```python
deck = Scene("demo:span", (9, 4, 3))
deck.box((0, 0, 0), (8, 0, 2), "minecraft:oak_planks")
for i, (lo, hi, role) in enumerate(((0, 0, "bearing"), (1, 7, "bridge"), (8, 8, "bearing"))):
    deck.marker(f"zone{i}", "region", (lo, 0, 0), to=(hi, 0, 2),
                purpose="foundation", role=role, uid=f"zone{i}")
level.layer("bridge", "structure", deck, (24, 6, 20), fit={
    "method": "median", "search": 12, "max_shift": 6,
    "max_cut": 2, "max_fill": 3, "blend": 2,
    "ground": ["minecraft:stone", "minecraft:dirt", "minecraft:grass_block"],
    "fill": "minecraft:cobblestone", "surface": "minecraft:grass_block",
    "protect": [[25, 0, 20, 31, 3, 22]]
})
```

`method` 取 `median`、`highest`、`lowest` 或 `fixed`，分别选择各列所需偏移的下中位数、最大值、最小值或零。`search` 围绕预计地面上下寻找最高的安全地面，默认 16 格。`max_shift` 默认等于搜索范围，`max_fill` 和 `max_cut` 分别默认 8 和 4。`blend` 默认 0，设为 1 至 32 后按水平四邻域逐圈减弱填挖量。优先使用显式 `fill` 作为内部填料和 `surface` 作为表层，省略时继承采样材质。`ground` 可以限定允许改造的方块 ID。建议对自定义地图明确指定可用的地层方块。

水、常见薄方块、缺少地面、地面为方块实体、越界、穿透保护区、承重面被别层挖掉等情况会拒绝危险的承重处理。外围过渡遇到冲突会跳过该列并报告数字。地表采样只能看到当前搜索带内的最高非空气方块。工具无法凭任意 Mod 方块 ID 识别所有洞穴、建筑和机关。把不得改动的通道加入 `protect`，并为关键通道设置独立的 `bounds` 路线。检查 `layers[].fit` 的实际位移、填挖量、跳过原因和世界坐标样本。地基属于组件层，关闭该层一并撤掉。

## 固定地图格式与交接

```python
from blockstudio import Level, PackedMap

# 生成器已经持有连续的单字节缓冲区时，可以直接传入。
size = (32, 12, 32)
buf = bytes([1] + [0] * 11) * (32 * 32)
base = PackedMap(size, ["minecraft:air", "minecraft:stone"], buf,
                 id="demo:base", origin=(-16, 60, -16))
base.save("out/floor.nbt")
level = Level("demo:world", base={"file":"floor.nbt"})
level.save("out/world.json")
v = Level.read("out/world.json").compile()
v.build("out/selection", region=[-8,60,-8,8,66,8], world=True, preview=True)
v.build("out/volume", packed=True)
```

1. `blockstudio.volume/1` 的 NBT 根字段为 `Format`、`Id`、`Origin`、`Size`、`Palette` 和 `Voxels`。`Origin` 和 `Size` 是 XYZ 的 `int_array`，原点是最小世界角。`Palette` 是含 1 至 256 项的方块状态字符串列表，`Voxels` 是无符号索引对应的 `byte_array`。局部坐标的下标为 `(z * size_x + x) * size_y + y`。每轴最多 1024 格，解压后总 NBT 限制 128 MiB。大图读取保留连续字节缓冲，不为每个格子创建 Python 对象。
2. 兼容 `black-crown/1`。此格式没有 `Id`、`Origin`，水平范围居中，Y 从 0 开始，索引 0 专供空气。固定地图外置点表支持 `{"points":{"start":[0,64,0]},"chests":{"box":[3,64,0]}}`，值是世界坐标，对应 UID 为 `@start` 和 `@box`。也可传标准 `blockstudio.markers/1`。实际游戏读取器可能固定尺寸和资源路径。
3. `Level("demo:world", base={"file":"map.nbt","markers":"plan.json"})` 复用固定地图尺寸和原点。`base.revision` 可以固定底图及随附点表的内容版本。也可直接传入内存中的 `PackedMap`，要持久化关卡文档时改用相对路径。底图保留合并后的结果，不能恢复生成器中已经消失的对象层级。
4. `level build level.json --packed -o out/packed` 生成 `map.nbt`、`markers.json`、`level.json`，并重新读取 NBT 与标记验证内容。加入 `--keep-format` 保留底图的固定地图格式。原生成器的点表和未解释字段作为 `source-plan.json` 单独保存，语义不变。新增机制在 `markers.json`，没有改写原生成器特有的逻辑或触发脚本。普通固定地图默认输出 `blockstudio.volume/1`。遇到未定义格，必须明确 `--fill-air` 才会转为空气。方块实体 NBT 与独立实体不能用这种字节格式无损表示，工具会拒绝并提示改用原生选区。
5. `level build level.json --region X0 Y0 Z0 X1 Y1 Z1 --world --preview -o out/part` 生成 `scene.json` 和可选 `preview.html`。提供 `--profile` 或重复 `--assets` 使用本地游戏资源。单次选区允许 1,048,576 格，稀疏工程按实际写入数量计算。只保留完全包含在选区内的标记，并重新计算局部坐标。`markers.json` 仍保留全图标记。扁平选区按来源层分组，精确的生成节点请回到 `level inspect --at ... --world` 查询。
6. `python -m blockstudio build out/part/scene.json -o out/native` 生成原生结构 NBT。原有的渲染、像素反查、碰撞、净空、视线、悬浮和分块检查继续对选区工作。选区外的遮挡物和支撑不会参与该局部检查。

## JSON、MCP 和建模入口

```json
[
  {"command":"level inspect","args":["out/lab/level.json"],"options":{"world":true,"at":[0,64,8]}},
  {"command":"level edit","args":["out/lab/level.json","-"],"options":{"dry_run":true},"stdin":{"layers":[{"uid":"crossing","enabled":false}]}},
  {"command":"routes","args":["out/lab/level.json"],"options":{"before":"out/lab/before.json","limit":2}}
]
```

`request` 中 `--from` 对应 `start`，可重复的 `--to` 对应 `targets` 数组。`closed` 与 `before_closed` 传入六元数组的列表。清单可从 `args` 的第二个参数 `"-"` 与 `stdin` 对象传入。默认返回有界摘要，`--full` 仅展开当前页的路径。完整报告写到 `-o` 目录。

MCP 提供 `inspect_level`、`edit_level`、`build_level` 和 `audit_routes`。参数 `file` 限制在工作区内。写入已有层文档必须给 `expect`。导出使用单段 `tag`，保存到 `out/levels/<tag>`。`audit_routes` 用 `request` 传入路线清单，缺省使用工程内的 `routes`。可通过 `guide --topic mcp` 获取完整输入模式。

`Scene.bezier(points, block, radius=[...])` 对实体贝塞尔曲线进行变径处理，`Scene.sweep` 传入二维截面，`Scene.petal(left, spine, right, block, edge=1, ridge=[1,3,1])` 让三条同向控制线决定轮廓和厚度。它们序列化为已有的 `curve`、`sweep`、`loft` 节点。使用 `prefab`、`instance` 和 `params` 参数化重复组件，用 `dress` 和 `weather` 添加渐变、苔藓或破损。具体可查 `guide --topic manual.scene` 和 `guide --topic Scene.petal`。
