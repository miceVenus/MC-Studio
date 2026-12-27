# 空间、实体和逻辑标记

[Agent 操作](API.md) · [场景语言](scene.md) · [整图路线回归](level.md) · [游戏验证](bridge.md)

单次 `path` 检查可以指定 `max_steps`、`min_steps`、`max_ratio`、`warn_extra` 和 `warn_ratio`。`reachable` 单独报告目标是否可达，`pass` 同时考虑绝对预算。比较两版、按路线设定走廊、检查楼梯方向、生成可交互的高程图和检测额外绕行时，用 [routes](level.md)。

## 从同一层生成两张净空图

[examples/analysis.json](../examples/analysis.json) 包含所有空间检查和两种实体的尺寸。配合 [agent_loop](../examples/agent_loop.py) 的输出使用，把路径替换为本次的 `scene.json`。

```powershell
python -m blockstudio analyze out/tool-check/scene.json examples/analysis.json -o out/diagnostics
python -m blockstudio markers out/tool-check/scene.json -o out/diagnostics/markers.json
```

`ok` 说明请求是否执行成功。`passed` 表示所有空间检查是否通过。例子中故意加入了宽实体和无遮挡区域，预期有失败项。`checks[].pass`、`reason`、`hit`、`samples` 和 `world` 便于定位。`limit` 默认 16，范围 1 到 256。`approximate_collisions` 列出缺少精确模型的部分状态，`approximate_count` 是总数。

`maps` 每项输出净空和光照两张 PNG，按世界层号命名。同层第二种实体的文件名带 `_2`，并且只显示适合该实体的路径。上北右东。净空图以绿色表示可站立、红色表示受阻、深蓝表示无支撑、黄色表示路径，完整颜色和光照直方图写入 `analysis.json`。地图可指定 `region:[x0,z0,x1,z1]`、`scale`（1 到 32）、`sky`、`entity`。单幅上限 262,144 格、单边 4096 像素。

### 坐标和实体

`space` 可设为 `local` 或 `world`。点位也可填标记完整路径。行走坐标是脚所在格，水平位置按 X/Z 加 0.5 后的中心计算，Y 表示脚底高度。半砖可用带小数的 Y。`entity` 在整个请求、单项检查和单张图中都能指定。默认宽 0.6、高 1.8，深度跟随宽度。`step/drop` 默认 1。`support` 为 `center` 或 `full`。`fluids` 决定流体内能否通行。

| `kind` | 输入 | 检查意义 |
| --- | --- | --- |
| `path` | `from, to`，可设 `route, snap, limit` | 带实体包围盒的寻路。默认给步数和抽样途经点，`route:true` 返回完整路线 |
| `clearance` | `at`、可选 `stand` | 身体碰撞、头顶净空和可选支撑 |
| `width` | `at, axis, minimum` | 沿 x 或 z 计算连续可站立中心点数量。`maximum` 限定各侧搜索 |
| `sight` | `from, to`，可选 `target_group` | 默认起点视高 1.62，终点高度 0.5。`exact:true` 使用实际射线端点。`glass:true` 允许穿过玻璃与流体 |
| `cover` | `at`，可设 `height, range, glass` | 向上检查首个遮挡面 |
| `light / dark` | 前者 `at`，后者 `from, to` | `threshold` 为 0 到 15，`sky:true` 将露天格计为满亮度。`dark` 默认只取可站立区域，`floors:false` 放宽 |
| `floating` | `group, max_parts, ground_y, anchors` 均可选 | 六面连通分量与地面或锚点。单独允许多个岛时同时设 `max_parts` |
| `fluid_leaks` | 可设 `block, group, unknown` | 检查水、熔岩、气泡柱侧面及下方开口。`report` 区分未写入与明确空气，`open` 把未知也算开口，`ignore` 略过未知 |
| `overlap` | 可设 `group, allow` | 跨组覆盖。`allow` 为允许的前后组件对数组 |
| `empty / filled` | `from, to`，`filled` 加 `block` | 空间是否无实体方块，或是否全部匹配给定 ID 或完整状态 |

离线计算考虑可获得的方块碰撞箱，普通图形回退有近似。寻路按格搜索，光照使用离散衰减和直射天空近似。`fluid_leaks` 是开口检查。游戏 AI 寻路、流体演算、邻格更新和动态光照以 `live audit` 或 `live read` 为准。

场景自身的 `checks` 是构建时断言，可用 `expect/clear/path/sky/support/connected`。任意断言失败就停止本次构建。此处的 `path` 使用简化双格净空。需要自定义实体请使用 `analyze`。

## 独立逻辑标记

```python
from blockstudio import Scene, export_markers

s = Scene("demo:markers", (32,16,32), origin=(-64,40,16))
g = s.group("zone", (4,0,4))
g.marker("start","boss_spawn",(6,1,6),facing="north",phase=1)
g.marker("arena","volume",(0,0,0),to=(18,8,18),trigger="entry")
g.marker("route","patrol",(1,1,1),path=[(1,1,1),(6,1,1),(6,1,6)])
data = export_markers(s.compile())
assert data["markers"]["zone/start"]["world"] == (-54,41,26)
assert data["markers"]["zone/route"]["world_path"][-1] == (-54,41,26)
```

`kind` 由 Mod 约定，可表示出生点、宝箱、NPC、备用点、区域或路径。`data` 保存任意额外 JSON。`at, to, path` 对应 `world, world_to, world_path`。旋转或镜像后可按两个端点逐轴求区域最小值和最大值。`group`、`uid` 与资源 ID 保留归属。标记不写成可见方块，预览按 M 显示。

`markers --group ... --offset ... --limit ... -o file.json` 写全部匹配项，标准输出按页返回。`build` 对包含标记的结构也会写出 `resources/data/<namespace>/blockstudio/markers/<path>.json`。Java 运行时若另选位置或旋转放置，需将局部点按实际结构的变换和锚点换算。导出的世界坐标针对工程设定的 `origin`。
