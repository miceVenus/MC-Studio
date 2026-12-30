# Agent 操作手册

[入口](../README.md) · [场景语言](scene.md) · [固定地图与路线回归](level.md) · [完整性、状态和结构清点](audit.md) · [空间分析](analysis.md) · [资源与游戏](bridge.md) · [WEB 交换](web.md)

## 查询 API

```powershell
python -m blockstudio --pretty guide
python -m blockstudio --pretty guide --topic manual
python -m blockstudio --pretty guide --topic manual.scene.1
python -m blockstudio --pretty guide --topic commands
python -m blockstudio --pretty guide --topic "catalog scan"
python -m blockstudio --pretty guide --topic nodes
python -m blockstudio --pretty guide --topic loft
python -m blockstudio --pretty guide --topic analysis
python -m blockstudio --pretty guide --topic web
python -m blockstudio --pretty guide --topic manual.web
python -m blockstudio --pretty guide --topic python
python -m blockstudio --pretty guide --topic Project.patch_pixels
python -m blockstudio --pretty guide --topic mcp
```

`commands` 根据实际参数解析器返回每条命令的位置参数、选项、类型、数量、是否可重复、默认值和枚举。`python` 列出签名和说明。遇到 Python 名称和命令同名时用 `python.render` 等主题。`nodes` 与编译器共享字段定义。CLI 的 `--pretty` 放在子命令前。

## 一次完整的图像定位与修改

[examples/agent_loop.py](../examples/agent_loop.py) 可直接执行。以下例子生成同一份小型校准数据，比较不同高度的读数。所有命令都从源码根目录运行。初次使用请选择空的工作目录。下文以 PowerShell 为例。

```powershell
python -c "from examples.agent_loop import fixture; fixture().save('work/loop.json')"
python -m blockstudio validate work/loop.json
python -m blockstudio render work/loop.json --views calibration --width 960 --height 640 -o out/v1
$img = "out/v1/calibration.png"
$location = python -m blockstudio pick $img --project 3 2 3 | ConvertFrom-Json
$x = $location.pixel[0]
$y = $location.pixel[1]
python -m blockstudio pick $img $x $y --radius 2
python -m blockstudio node work/loop.json 'sample/@bar'
$change = '{"set":{"params.level":6}}'
$change | python -m blockstudio patch-pixel work/loop.json $img $x $y - --dry-run
$change | python -m blockstudio patch-pixel work/loop.json $img $x $y - --note "Raise sample"
python -m blockstudio render work/loop.json --camera out/v1/calibration.camera.json -o out/v2
python -m blockstudio compare $img out/v2/hero.png -o out/compare
python -m blockstudio build work/loop.json --review -o out/loop
```

这里用已知体素找到可见像素，便于自动化验证。实际工作时直接使用观察到的原图像素。`pick --project -32 66 23 --world` 可用世界坐标反查。若该方块被完全遮挡，结果为 `visible=false`。`pick` 命中背景时返回 `hit=false`。两者都不能用于像素修改。

- 原点在原始 PNG 左上角，x 向右、y 向下，整数从零开始。网页图库会换算缩放比例。手工读取适配后的图片时，先去掉留白，再按图像宽高比例换回原图坐标。
- `pick frame.png 21 30 58 70` 可一次查多点。`--rect x0 y0 x1 y1 --limit 12` 汇总可见方块、像素数、组件和代表点。`--radius` 查六个轴向，范围 0 到 8。`--cube --radius 1` 返回周围 26 格，立方体半径上限 3。
- 命中记录中的 `pos`、`world`、`id`、`state`、`properties`、`resolved`、`normal`、`component.uid`、`node.uid`、`generated_by.uid` 和 `neighbors` 都可直接消费。`resolved` 包含可用的默认属性。表面法线取自可见面，非轴向模型也会返回三维向量。
- `node scene.json UID` 会给出原始表达式、求值结果、参数、所属组件、父级坐标系和可编辑字段。大批量 `stamp` 等数据可用 `--offset` 和 `--limit` 分页。
- PNG 摘要、场景 ID、根文档与引用版本、命中状态和节点都会校验。旧图可继续查询，修改会触发 `stale_image`。新渲染请使用新目录，否则会替换该目录中同名的图和索引。

### 决定修改粒度

| `patch-pixel --target` | 适用情形 | 输入 JSON 示例 |
| --- | --- | --- |
| `component`，默认 | 改这个组件的参数或位置 | `{"set":{"params.level":6}}` |
| `node` | 修改最后写入该格的生成或修饰操作 | `{"set":{"block":"minecraft:iron_block"}}` |
| `generated_by` | 穿过涂装、选区变换或单格修正，回到原始生成器 | `{"set":{"to.1":4}}` |
| `voxel` | 只替换当前一格，适合导入的整片 `stamp` | `{"block":"minecraft:gold_block"}` |

修改字段应与 `node` 返回的操作类型匹配。顶层无组方块使用 `node` 或 `voxel`。`voxel` 还接受 `{"block":"minecraft:air"}` 和 `{"omit":true}`。修正以 `retouch` 节点保存，坐标和方块朝向按组件局部坐标系计算，能跟随刚性移动、旋转和镜像。若组件隐藏或原生成器离开这一格，会跳过修正并报告 `retouch_dormant`。改变曲面参数时不会自动寻找新的曲面对应点。

同 ID 的方块实体默认沿用原 NBT。更换实体类型或删除此格时，提供新 `nbt` 或显式设置 `discard_nbt:true`。导入来源和共享预制件保持原样。重复调整同一格会复用修正节点。可对修正 UID 执行 `{"set":{"enabled":false}}` 恢复下方生成结果。

### 多点事务

`patch-pixels scene.json edits.json --dry-run` 可在同一项目版本的至多 32 张图上解析 1 到 256 个点。以下为输入形状，坐标请使用实际命中值，路径相对当前工作目录。

```json
[
  {"image":"out/v1/calibration.png","x":333,"y":375,"target":"voxel","change":{"block":"minecraft:gold_block"}},
  {"image":"out/v1/calibration.png","x":334,"y":375,"target":"voxel","change":{"block":"minecraft:gold_block"}}
]
```

相同落点与相同修改会合并。相同目标收到不同修改时返回 `pixel_conflict` 和两个输入序号。请把同一组件的多字段改动合并成一个 `set`。任一点越界、命中背景、版本不符或整批编译失败，源文档都保持原样。去掉 `--dry-run` 后只写一版历史。

## 渲染与复核

| 选项 | 行为 |
| --- | --- |
| `--views hero top front right back left iso walk cut night clay` | 全景、正交俯视、四向立面、等距、第一人称、剖面、夜景和灰模。省略视图时默认生成这 11 张 |
| `--views 名称` | 使用场景相机或标记完整路径。`build --review` 还会加入前 10 台命名相机 |
| `--eye X Y Z --target X Y Z --fov 68` | 自定义透视，局部浮点坐标。`--ortho-height 24` 使用正交投影 |
| `--clip X0 Y0 Z0 X1 Y1 Z1` | 按局部闭区间裁剪。`--layer Y` 保留该层及其下方，`--group PATH` 单独渲染组件树 |
| `--gray --night --grid --through` | 灰模、夜间、地面网格、拾取穿过半透明层。透明孔洞由纹理透明度决定 |
| `--width W --height H` | 默认 1280 × 896。单边 128 到 4096。每次最多 32 个视角，总计最多 8000 万像素 |
| `--camera frame.camera.json` | 复用原图记录的机位、投影、尺寸和显示条件。显式机位一次渲染一张，默认文件名 `hero.png` |

`compare` 要求同样的尺寸、世界原点和相机条件。输出 `changes.png`、`comparison.json` 和带拖动滑块的 `compare.html`。可见差异区分新增、消失、表面、材质和来源。光线或资源包单独变化可能改变 `same_png`，但不计入几何差异。所有体素、方块实体和标记的变更应另用 `diff` 核对。

`preview.html` 使用本地 WebGL2。拖动环绕、右键平移、滚轮缩放。单击检查，Alt 加单击穿过玻璃。数字 1 至 4 切换视角，WASD、Q/E 漫游，N 昼夜、M 标记、G 网格、C 灰模、方括号调剖面、K 导出相机、R 恢复。漫游相机可自由穿行，碰撞可达性请用 `analyze`。无头模式会寻找浏览器，亦可设置环境变量 `BLOCKSTUDIO_BROWSER` 指向本机可执行文件。

## Python、版本和批处理

```python
from blockstudio import Project, Scene, export_template, request

s = Scene("demo:sample", (20, 16, 20), origin=(-64, 42, 30), seed=8)
g = s.group("frame", params={"height": 3})
g.box((1, 0, 1), (3, {"$expr": "height - 1"}, 3), "minecraft:stone", uid="wall")
p = Project(s.data)
op = {"target": "frame", "set": {"params.height": 5}}
plan = p.patch(op, dry_run=True)
edit = p.patch(op, expect=plan["before"])
assert edit["delta"]["changed"] == 18
assert p.node("frame/@wall")["resolved"]["to"][1] == 4
assert p.scene.inspect((1, 4, 1))["world"] == (-63, 46, 31)
blob = export_template(p.scene)
status = request({"command":"validate", "args":["-"], "stdin":p.source})
assert status["ok"]
```

`Project(path)` 自动保存并记录历史。`Project(dict)` 只在内存工作。长驻进程会复用未改变的纯几何和子工程，再按原顺序处理覆盖、布尔、材质与检查。`incremental` 返回命中和重新生成的操作数。每次重启 CLI 都有独立缓存。`Project.patch_pixel(image,x,y,change,target="voxel")` 和 `Project.patch_pixels(edits)` 与 CLI 采用相同格式。

- `edit scene.json ops.json` 追加节点。`patch scene.json changes.json` 修改已有源对象。一次 `patch` 的选择器都针对修改前的树。`--expect` 接受至少 8 位的版本前缀。`revision` 指源文件，`project_revision` 也计入引用文件。
- `snapshot scene.json --note ...`、`history scene.json`、`undo scene.json`、`redo scene.json`、`restore scene.json REV` 使用同级 `.blockstudio/<文件名>/`。`diff scene.json --rev REV` 与某次历史比较，`diff a.json b.json` 比较两个场景。快照保存当前 JSON，外部依赖和资源另行版本化。
- `inspect scene.json --at X Y Z` 查单格。`--region ... --cells --offset 0 --limit 16` 查询已放置记录并返回 `next_offset`。`--layer Y` 按上北右东给出最多 160 × 160 的字符平面图。`--components` 查六面相连的实体集合。`--world` 将查询输入解释为世界坐标。
- `python -m blockstudio request examples/commands.json` 演示 JSON 批处理，首次运行请使用尚无 `out/commands/source.json` 的目录。任务按顺序独立执行，失败项带 `index` 和 `error`。这类请求可以产生多版历史。需要全有或全无的修改时用一次 `patch` 或 `patch-pixels`。
- `request` 允许 `{"argv":["inspect","work/loop.json","--at",3,2,3]}` 或 `{"command":"inspect","args":["work/loop.json"],"options":{"at":[3,2,3]}}`。选项用 Python 风格的下划线名称，可重复参数给数组。读 `-` 时用 `stdin` 提供结构化值。批次上限 256。不能嵌套 `request` 或启动流式 MCP。单个 Python 调用失败会抛出 `StudioError` 等异常，CLI 将其转换为 JSON，进程通常返回 2。

## 固定地图和整图回归

当输入来自已有 Python 生成器时，先选择 `open_map` 与 `audit_routes`。`route_summary` 只返回当前页诊断。局部建筑叠加可使用 `Level`，编译后通过 `LevelView.inspect`、`crop`、`build` 与 `audit` 追溯和导出。`guide --topic level` 给出最小内嵌文档，`guide --topic route_policy` 列出阈值。参见 [精确的移动规则、文件结构和 MCP 示例](level.md)。

## 混合移动和视觉引导

完整格式和示例见 [玩家路线](journey.md) 和 `guide --topic manual.journey`。离线调用 `audit_journey(scene, spec, rules=..., assets=..., output=...)`。对相同地图版本可单独调用 `audit_guidance(scene, report, spec, output=...)`。报告按 `nodes[i].world` 记录方块坐标，`bridge_plan(report)` 给出实机所需的连续位置。可显式调用 `follow_route(bridge, plan, execute=True, output=...)` 记录玩家输入与到达情况，用 `verify_run(plan, receipt)` 复核。

CLI 提供 `journey`、`journey-run`、`journey-check`。MCP 提供 `audit_journey` 和 `verify_journey_run`。实机执行仅在 Python 或 CLI 中开放。

需要按键约束、失败截图和改版回归时，使用 [关卡实走验收](playtest.md) 和 `guide --topic manual.playtest`。Python 提供 `playtest`、`playtest_suite`、`check_playtest` 和 `compare_playtests`。CLI 使用相应的连字符命令 `playtest`、`playtest-suite`、`playtest-check` 和 `playtest-compare`。MCP 可在工作区内离线调用 `check_playtest` 与 `compare_playtests`。

## 掩体试验场

用 `guide --topic arena` 查案例参数，`guide --topic manual.arena` 查[放置与回读协议](arena.md)。`arena sample / export / verify / compare / timing` 分别对应 Python 和 MCP 的 `sample_arena`、`export_arena`、`verify_arena`、`compare_arena`、`check_arena_timing`。五项操作均在离线环境执行。Python 还可用 `Arena(source)` 复用已编译样件。

## WEB 结构交换

参见 [WEB 交换手册](web.md)。`web validate` 和 `web export` 共用资源配置。`web verify` 可离线核验全套依赖，`web project` 与 `web sample` 支持精确查询。`web placement`、Python `read_placement` 和 MCP `placement_marker` 可直接读取 WorldStudio 的规划或回执。`web grid` 和 `web site` 不修改结构或地形。对接 WorldStudio 时为 `web validate / export / verify` 加 `--worldstudio`，或通过 Python 的 `worldstudio=True` 启用接收端检查。

## MCP

```powershell
python -m blockstudio mcp --root work
```

根目录需要存在。客户端以本地标准输入输出连接，发送逐行 JSON-RPC。可在启动时传入 `--profile`。`write_scene` 会把 `demo:sample` 映射到 `work/scenes/demo/sample.json`，输出位于 `work/out/demo/sample/`。覆盖已有工程需要读到的 `expect`。路径受工作区约束。服务无任意脚本及 Java 进程执行工具。

**先看造型，再烘焙贴图。** 两次调用 `render_scene` 即可保留同一视角下的两个版本。

```json
{"id":"demo:sample","views":["hero"],"tag":"shape"}
```

```json
{"id":"demo:sample","views":["hero"],"tag":"baked","bake_textures":true}
```

`render_scene`、`build_scene`、`build_level` 的预览和 `audit_journey` 的路线截图默认用色块。即使 MCP 启动时指定了 `--profile`，也只在本次调用传入 `bake_textures=true` 时加载资源包。烘焙把可解析的模型与贴图用于本次 HTML 或截图，保留原场景和 NBT。再次省略参数即可回到造型预览。

生成预览时，`texture_mode` 表示 `shape` 或 `bake`，`texture_hint` 说明当前阶段。烘焙缺失的方块保留色块，`fallback_examples` 最多列出三种状态。构建结果见 `render`，路线截图见 `guidance`。多选区路线按选区汇总，避免重复计算状态。

独立 MCP 优先用启动时的 `--profile`。未指定时，统一和独立 MCP 依次查找环境变量 `BLOCKSTUDIO_PROFILE` 指向的文件、工作区的 `.local/profile.json`、BlockStudio 源码目录的 `.local/profile.json`，使用首个配置。工作区配置只能引用工作区内的文件。外部 JAR 可通过环境变量指定的[资源配置](bridge.md)接入。后两种本地配置和环境变量仅供预览，正式校验仍需明确指定注册表。

CLI 的 `render` 和 `build` 通过 `--assets` 或包含资源的 `--profile` 直接烘焙。Python API 用 `assets=[client_jar, mod_jar, pack]` 传入资源，后面的资源优先。省略资源即为色块预览。

推荐按 `scene_guide`、`search_blocks`、`write_scene`、`validate_scene`、`render_scene`、`pick_pixel`、`describe_node`、`patch_pixels`、`read_camera`、`render_scene`、`compare_views`、`build_scene` 调用。两次渲染使用不同的 `tag`，第二次将 `read_camera` 的 `camera` 字段传回。`render_scene` 返回首图和所有路径。`read_scene` 默认摘要化大型嵌套数据，`full=true` 展开当前页。`tools/list` 和 `guide --topic mcp` 都给出逐工具输入模式。
