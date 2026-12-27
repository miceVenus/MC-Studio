# WEB 建筑交换

[项目](../README.md) · [节点](scene.md) · [Agent API](API.md) · [复现脚本](../examples/web_handoff.py)

BlockStudio 负责模板、局部几何和标记。WorldStudio 选择维度、分配实例、判断选址。GameBridge 返回真实放置回执。VFXStudio 和关卡逻辑按稳定 UID 查找位置。此工具不执行刷怪、开战、生成战利品或播放特效。

## 快速验证

在 BlockStudio 根目录执行。首次使用先运行下方 Python 示例创建 `work/probe.json`，再执行这些命令。`web` 是可选配置。现有 `build`、`markers`、`split`、`join` 继续使用原格式。

```powershell
python -m blockstudio guide --topic web
python -m blockstudio --pretty guide --topic "web export"
python -m blockstudio guide --topic manual.web
python -m blockstudio web validate work/probe.json --worldstudio
python -m blockstudio web export work/probe.json --worldstudio -o out/export-a
python -m blockstudio web verify out/export-a --worldstudio
python -m blockstudio web project out/export-a --origin -20 64 -30 --uid '@boss'
python -m blockstudio web sample out/export-a '@track' 5
```

从零生成上述 `work/probe.json` 的 Python 示例

```python
from blockstudio import Scene, validate_web, web_export, project_web, web_sample

doc = Scene("lab:probe", (12, 8, 12), origin=(-10, 64, 5))
doc.box((4, 0, 4), (6, 0, 6), "minecraft:stone")
doc.marker("花心", "spawn", (5, 1, 5), uid="boss", role="boss", facing="south")
doc.marker("引导线", "path", (0, 0, 0), uid="track", purpose="guide",
           path=[(0, 0, 0), (3, 0, 0), (3, 0, 4)])
doc.marker("流光", "vfx", uid="glow", effect="lab:glow", pathUid="@track", range=1)
doc.marker("地基", "region", (4, 0, 4), to=(6, 0, 6), uid="base",
           purpose="foundation", role="bearing", maxDrop=0)
doc.marker("复拍", "camera", (5, 1, 9), uid="entry_view",
           eyeOffset=[0.5, 1.62, 0.5], target="@boss", fov=65)
doc.save("work/probe.json")
scene = doc.compile()
assert validate_web(scene)["valid"]
web_export(scene, "out/python-a")
target = project_web("out/python-a", (-20, 64, -30), instance_id="demo-a")
assert target["markers"]["花心"]["feet"] == [-14.5, 65, -24.5]
assert web_sample("out/python-a", "@track", 5)["point"] == [3, 0, 2]
```

`web validate` 和 `web export` 均接受 `--profile`、`--catalog`、`--strict`。资源配置应与普通构建保持一致。`verifiedStates=false` 表示仍有方块属性未获得注册表核验。`verified=true` 只表示交换包内的数据和依赖通过核对。

### 交给 WorldStudio

`web validate / export / verify` 的可选参数 `--worldstudio` 按首轮接收端规则检查。Python 对应 `worldstudio=True`，JSON 和 MCP 对应 `"worldstudio":true`。工具离线执行这些规则，实测接收端命令见本页末尾。

- 相机使用 `data.target` 指向另一个标记的 UID。直接给 `to` 或连续坐标仍可用于通用 WEB 预览。交给 WorldStudio 时请将目标格设为具名标记，绑定其 UID。
- 相机和特效的同组相对引用如 `./@guide` 在发布副本中展开为完整 UID，原始工程和编译对象保持不变。下游应使用本次交付中配套的所有文件，尤其是同一份标记摘要。`web verify --worldstudio` 只读，遇到旧包里的相对引用会提示重新导出。
- 每个入口的闭区间体积不超过 262,144 格，`maxStep` 取 0–64。接收方每条路径最多读取 100,000 个采样点，发布时按实际几何核对。接收方也会解析自定义标记中的非空 `data.pathUid`，请用完整路径 UID 或改用其他业务字段名。
- 缺少该选项时，通用 WEB 保留原始载荷，部分接收差异列为警告。旧接口 `build`、`markers` 和 `split` 沿用原规则。

## 交换文件与版本

每次发布使用一个新目录。先在临时目录写入和回读，检查成功后整目录交付。旧目录或手工创建的同名文件会被保留。发布后复制**整个目录**，依赖路径从引用它的文件所在目录解析。所有摘要均为小写 SHA-256。

| 文件 | 作用 |
| --- | --- |
| `bundle.json` | `web-structure/1` 入口。`id` 是结构资源 ID，`revision` 使用已编译工程修订，含子工程版本。`dependencies[]` 逐项给出 `id / revision / path / sha256` |
| `manifest.json`、`resources/` | 原生 `blockstudio.build/1` 及对应 Mod 文件。清单仍校验 `files` |
| `markers.json` | `blockstudio.markers/1`。有标记时与资源目录中的标记文件逐字节相同。内部 `sha256` 对标记表做规范化摘要 |
| `structure.nbt` | 整块模板，与 `resources/data/<ns>/structure/<key>.nbt` 字节相同 |
| `layout.json` | `blockstudio.chunks/1`，一套标记表和多片 NBT。每片使用独立文件摘要。`marker_sha256` 区分标记修订 |
| `geometry.json` | `web-geometry/1`。局部连续路径、曲面、地基承重列、入口净空 |
| `references.json` | `web-marker-index/1`。按 UID 关联显示路径、语义、脚底、相机、路径和失效引用 |

`web verify` 核验格式、依赖文件、工程修订、标记摘要、原点、路径弧长和曲面法线，再从磁盘重组分片，与整块模板逐字节核对。不要把整块 NBT 和其分片重复放置。`--height` 默认 16，水平方向按原工程世界区块边界切片，负坐标使用向下取整。`minecraft:air` 表示清空该格。未写入格保持原有地形。标记只出现在整套清单的共享表中。

## 标记、引用和失效

跨工程的键是 `(structureId, uid)`。组和节点都应显式命名 UID。例如组 `court` 下的标记 `uid="center"` 导出为 `court/@center`。显示路径可以用中文。使用 `patch` 的 `set.name` 改名会保留原标识。手工改 JSON 时保留 `uid`。区分两个放置副本时，由调用方另传 `instanceId`。不要用显示路径、坐标或区块 ID 代替标记 ID。

| kind | 最低数据 | 语义与核验 |
| --- | --- | --- |
| `spawn` | `at`、`data.role` 或 `data.entity` | 脚底格，可选 `facing`。站立中心为 `at + [0.5,0,0.5]` |
| `region / trigger` | `at`、`to`、`data.purpose` | 两端所在格均包含。默认盒。`shape=cylinder / sphere` 另给正 `radius` |
| `path` | `at`、`path`、`data.purpose` | 至少两个不同的有序格，可给 `closed` 和 `pointOffset` |
| `camera` | `at`、`data.eyeOffset`、`data.fov`、目标 | `eyeOffset` 是从格子最小角到眼睛的三维格偏移。用 `to` 指向一格中心，或给 `data.target` 传标记 UID 或结构内连续点。检查眼睛是否落入碰撞体 |
| `loot` | `at`、`data.purpose`、唯一 `data.lootId` | 检查容器和箱盖上方一格。上方未写入会给警告。Mod 容器须给与实物一致的 `data.container`。不写入战利品 |
| `socket` | `at`、`facing`、`data.connection` | 建筑连接面，不参与实体骨骼绑定 |
| `vfx` | `at` 或 `data.pathUid`、`data.effect`、非负 `data.range` | 命名空间效果 ID 和以格计的范围。仅引用路径时从路径起点派生兼容旧读取器的 `at`。引用缺失拒绝发布 |

Python 的 `marker(..., uid="...", role="...")` 里 `uid` 标识操作节点，`role` 等附加字段写入 `data`。旧工程自定义 `kind` 和其 `data` 继续透传。若自定义载荷本身有名为 `uid` 的字段，在原始节点的 `data` 中填写。相对引用 `./@guide` 查同一个 UID 前缀下的路径，导出索引记录完整 UID。跨组引用使用完整 UID。位置与朝向随设计组变换。自定义 `data` 是原始载荷，几何坐标用 `at / to / path` 建模。

```powershell
python -m blockstudio web validate work/edited.json --previous out/export-a --limit 8
python -m blockstudio web export work/edited.json --previous out/export-a -o out/export-b
```

`--previous` 接收同一结构的上一份交付目录或原生标记文件。`renamed` 保留旧路径与新路径。`invalidated` 返回删除、隐藏或类型变化后需要下游处理的键。要比较具名曲线或曲面，请提供完整旧目录。仍被本工程引用的已删除路径会使本次发布失败。`web validate --out report.json` 可保留完整问题表。

## 局部坐标、路径与曲面

模板最小角是结构原点。+X 向东、+Y 向上、+Z 向南。`at / to / path` 是局部整数格，`world / world_to / world_path` 只描述源工程。实际投影的每一项都由目标原点加局部值计算。相同模板可反复投影。当前接收方只处理平移，显式要求放置阶段旋转或镜像会返回错误。旋转、镜像应在设计阶段用组变换完成。

`web project` 返回 `status=planned`，不会写游戏存档。`--space arena` 得到场地相对格，`--space world` 得到世界格。`--uid` 过滤一个标记。若要全部路径采样、三角网、地基与分片坐标，使用 `-o <交付目录>/plan.json` 将完整结果放在 `bundle.json` 旁边。终端按 `--limit` 限制明细。`markers[name].data` 保留原始载荷。使用派生的 `eye / look / feet` 字段读取实际点。

`geometry.json` 使用 `space=structure`、`units=block`。以下数据都从最小角开始计量。

- 标记路径采用已经变换的 `path` 加 `data.pointOffset`，默认 `[0,0,0]`。脚底路线可显式给 `[0.5,0,0.5]`。具有显式 `uid` 的 `curve` 节点沿原生成器采样，格心补偿已经应用。对接方直接加目标原点。
- `points` 和 `arcLength` 一一对应。去掉连续重复点，闭合路径末尾再记一次起点。累计长度包括闭合段，`sampling.maxSegmentLength` 给出采样相邻点的最大距离。开放路线在两端截断，闭合路线按总长循环。`polyline`、`sample_path` 可独立使用。
- 具有显式 `uid` 的 `surface` 输出贝塞尔面、`vertices`、三角形索引 `triangles`、面积加权的单位法线 `normals` 和 UV 参数范围。`--resolution 8` 表示每轴分 8 段。镜像时翻转绕序。退化三角形拒绝发布。
- 几何来自生成节点和组姿态。匿名曲线、单格覆写、体素雕刻或后续选区搬移不会反推新的控制点。需要几何与建筑一起移动时，应操作拥有生成器和标记的同一组。路径散布可使用显式 `path` 标记。

```powershell
python -m blockstudio web sample out/export-a '@track' 5 --origin -20 64 -30
python -m blockstudio web project out/export-a --origin -20 64 -30 --instance-id demo-a -o out/export-a/plan.json
```

## 回读 WorldStudio 放置记录

收到 `web-placement/1` 时提供文件及其相对依赖，直接使用 `web placement`。无需填写原点。多实例记录给出 `--instance-id`。可选 `--dimension` 和 `--seed` 用于检查是否拿对了目标世界。下例使用 WorldStudio 首轮样件。

```powershell
$w = "../WEB-Studio-Handoff/WorldStudio/fixtures/garden"
python -m blockstudio web placement "$w/north.placement.json" --uid '@boss_center'
python -m blockstudio web placement "$w/north.placement.json" --uid '@arc_reference' --distance 5
python -m blockstudio web placement "$w/overlap.placement.json" --instance-id core-b --uid '@boss_center'
python -m blockstudio web placement "$w/lab-north.placement.json" --uid '@boss_center' --dimension minecraft:overworld --seed 771
```

第一条从北移规划得到 `[0,82,-54]`。第二条沿路径得到世界点 `[-77,56,-92]`。第三条从第二个实例得到 `[10,82,-14]`。最后一条校验历史实机回执和当时同场的来源文件。同样的坐标在不同维度可能有不同状态。

- `planned` 只表示规划。`placed` 表示这份历史记录具有完整的分片、标记、场次、存档和采样证据。后续重置不改变历史记录。是否可通行或适合战斗请另外查 WorldStudio 的同版选址报告。
- `terrain` 区分有网格 `sampled`、未采全 `incomplete` 和未提供 `absent`。读到网格不代表每个坐标都有样本。
- Python 可用 `from blockstudio import read_placement`，再调用 `read_placement(file, instance_id="core-b")`。返回的标记、路径、曲面、地基及分片已在世界空间。用 `sample_path` 查询其中的路径时无需再加原点。
- `-o` 报告可放在放置文件所在目录或其上级目录。源记录缺依赖、摘要失配、未选择实例、伪造状态、缺分片及跨场次混用都会返回结构化错误。首轮按 WorldStudio 的单结构多实例、零旋转和无镜像格式核对。

## 地基、入口和只读地形

`kind=region` 且 `data.purpose=foundation` 的区间只声明实际参与检查的列。每个 XZ 在该区间内至少有一个实心写入格，底面取最小非空气 Y 值。多块区域可组成任意占地轮廓。同一列只声明一种角色。

| 字段 | 解释 |
| --- | --- |
| `foundation.columns[].x / z / bottom` | 结构内列位置和底面 Y，直接支撑格在 `bottom - 1` |
| `role / maxDrop / markerUid` | `bearing` 检查允许悬空深度，默认为零。`bridge` 和 `overhang` 从承重检查排除。`markerUid` 回指所属地基标记 |
| `entrances[].at / to / maxStep` | 用 `data.purpose=entrance` 和非负整数 `data.maxStep` 定义入口净空盒及允许的踏步落差。两端均包含 |

`TerrainGrid` 独立保存 WorldStudio 的 `studio-grid/1`。导入不会生成任何场景节点，不写入 NBT 或分片。`source=reference` 为合成样件，`vanilla-1.21.1-base` 为基础生成器样本，`external` 为外部采样。可传单个文件或含 `grid.json` 的目录。若有同目录 `source.json` 会自动校验 `web-grid-source/1`、依赖、摘要与采样参数。其他命名用 `--provenance` 显式指定。

```powershell
python -m blockstudio web grid samples/grid.json --dimension minecraft:overworld --seed 771 --at -49 -64 -49 --column -49 -49
python -m blockstudio web grid samples/grid.json --map out/reference.png --layer 64
python -m blockstudio web grid samples/grid.json --detail samples/detail.nbt --detail-origin -49 -64 -49
python -m blockstudio web site out/export-a samples/grid.json --origin -20 64 -30 --dimension minecraft:overworld --seed 771 --map out/conflicts.png
```

- 种子推荐有符号 64 位十进制字符串，如 `"9007199254740993"`。维度或指定种子不匹配会拒绝合并。`x=x0+(i%size)*step`、`z=z0+(i//size)*step`，X 先变化。`minY` 包含，`maxY` 排除。每列按 [含末端 Y, 方块索引] 交替存储。
- `grid.column(x,z,expand=True)` 返回每个 Y 的方块 ID。`probe` 区分采样间隙、越界和真实空气。`--map` 绘制北向上 XZ 图，粗采样空隙采用深色间隔，步长超过 4 时图上压缩间隔。响应中的 `sampleStep / samplePitchPx / sampleSizePx` 给出实际步长和像素间距。
- `web site` 是离线预检。`status=conflict` 表示发现堵门、悬空或落差，`unknown` 表示需要补采，`clear` 表示当前声明的规则未发现冲突。粗采样不会得到可通行结论。只有不完整采样的来源说明时，`web grid` 返回 `grid_incomplete`，也可用 `web site <目录> -` 明确检查缺样情况。
- `--detail` 对照局部模板的已写入格，包含显式空气。可用 `--detail-sha256` 核对样本摘要。`studio-grid/1` 没有完整方块状态。楼梯朝向、含水属性、箱子 NBT 或精确碰撞仍需实机或额外的带状态样本。

## MCP 工具

本地 MCP 工作区支持以下调用。输入路径限于工作区，`export_web` 的输出固定在 `out/<namespace>/<path>/web/<tag>`，已存在的标签不会被覆盖。可用 `scene_guide` 查询 `manual.web` 和 `mcp`。

| 工具 | 主要参数 |
| --- | --- |
| `validate_web` | 场景 `id`，可选 `previous / limit / offset / strict` |
| `export_web` | 场景 `id` 和新 `tag`，可选 `previous / height / resolution / strict` |
| `verify_web` | `bundle` 目录或入口文件 |
| `project_marker` | `bundle / uid / origin`，可选 `space / dimension / instance_id` |
| `placement_marker` | `placement / uid`，可选 `instance_id / dimension / seed`，给 `distance` 时查询路径 |
| `sample_web_path` | `bundle / uid / distance`，可选 `origin` |
| `inspect_grid` | `grid / at`，可选 `seed / dimension` |
| `screen_site` | `bundle / grid / origin / dimension`，可选 `seed / instance_id / limit` |

## JSON、复现与交付边界

CLI 参数可用 `request` 的 `argv` 或 `command / args / options` 输入。单条 Python 请求抛出 `StudioError`，批处理逐项返回 `ok` 和错误。发布失败不会改写旧目录。诊断通过 `file / at / expected / actual / hint` 定位错误，标记错误还会给 UID 和坐标。

```json
[
  {"command":"web validate","args":["work/probe.json"]},
  {"command":"web export","args":["work/probe.json"],"options":{"out":"out/exchange"}},
  {"command":"web sample","args":["out/exchange","@track",5]},
  {"command":"web project","args":["out/exchange"],"options":{"uid":"@boss","origin":[-20,64,-30]}}
]
```

只读复查首轮交付，无需其他 Studio 代码

```powershell
$d = "../WEB-Studio-Handoff/BlockStudio"
python -m examples.web_handoff --verify "$d/fixtures"
python -m examples.web_roundtrip "$d/fixtures" --verify "$d/readback"
python -m examples.web_receivers "$d"
python -m blockstudio web verify "$d/fixtures/core" --worldstudio
python -m blockstudio web site "$d/fixtures/core" "$d/fixtures/terrain/obstructed.json" --dimension aoa3:gardencia --origin -80 56 -64 --seed 771
python -m blockstudio web grid "$d/readback/north/placed" --detail "$d/fixtures/core/structure.nbt" --detail-origin -80 56 -94
```

[接收端复核](../examples/web_receivers.py) 默认为离线核验。提供 WorldStudio 成对的放置和投影文件后，可用 `python -B -m examples.web_receivers "$d" --placements "$w"` 独立复算所有实例。提供可信的同级 GameBridge、WorldStudio、studio_common 与 Node.js 后，使用 `python -B -m examples.web_receivers "$d" --run-readers` 调用各自的实际读取器。两份原点投影、路径采样、分片放置、单独的入口与承重缺陷、粗采样和缺样均有对照。仅在新交接目录首次留证时追加 `--record`。独立主世界的地形冲突也会写入报告，`status=placed` 单独表示放置已核实，`verdict` 才是场地检查结果。

重新制作小样需要可信的同级 BattleStudio 工程。`examples.web_handoff` 在临时目录运行原始祭坛脚本并比对原件，不改写上游。`--cross-check` 还需要同级 WorldStudio 和 Node.js，对照其 `validateGrid / pos / blockAt`。没有实机证据时不生成成功回执。

```powershell
python -B -m examples.web_handoff -o out/handoff --cross-check
```

以下操作只用于显式选择的独立测试。需要同级 GameBridge 的已构建 JAR、本机已安装的 1.21.1 / NeoForge 21.1.268、JDK 21 以及项目要求的运行环境。`--jdk` 和 `--runtime` 可指定安装目录。`web_altar` 还需要 EntityStudio 运行时和 BattleStudio 的 Python 依赖。`web_roundtrip` 只加载 GameBridge，需要 `layout`、`grid` 和 WorldStudio 的采样接口。两个脚本都会使用新的私有工作目录，退出时停止新建实例。

```powershell
python -B -m examples.web_altar -o out/altar --run-game --evidence .local/test-altar
python -B -m examples.web_roundtrip out/handoff -o out/readback --evidence .local/test-layout
```

首轮场地使用独立主世界，合成地基和目标花园维度分别记录。`examples/web_handoff.py` 中的结构仅用于验证坐标、弧长和文件一致性。`web:probe_flow` 等是无运行时副作用的测试 ID。箱子未填充战利品。实机可能舍弃未注册 NBT 字段，业务标记应保留在独立 JSON 中。
