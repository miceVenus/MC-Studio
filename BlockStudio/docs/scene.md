# 场景、组件和生成参数

[关卡与分层示例](level.md) 中的 `Scene.bezier` 和 `Scene.petal` 分别写出标准 `curve` 和三轨 `loft` 节点。两个方法也可以通过 `Group` 在局部坐标系中调用。

[Agent 操作](API.md) · [空间分析](analysis.md) · [资源配置](bridge.md)

## 最小文档

```json
{
  "format":"blockstudio.scene/1",
  "id":"demo:part",
  "size":[32,16,24],
  "origin":[-96,64,18],
  "seed":17,
  "params":{"reach":18},
  "materials":{"wall":"minecraft:stone_bricks"},
  "nodes":[
    {"op":"group","name":"外层","uid":"frame","at":[2,1,4],"nodes":[
      {"op":"line","uid":"edge","from":[0,0,0],"to":[{"$param":"reach"},0,0],"block":"$wall"},
      {"op":"marker","name":"检查点","kind":"npc","at":[0,1,0],"facing":"east"}
    ]}
  ],
  "checks":[{"kind":"expect","at":[2,1,4],"block":"minecraft:stone_bricks"}]
}
```

必填 `format`、`id`、`size`、`nodes`。资源 ID 使用小写 `namespace:path`。组名和 `uid` 支持中文、数字、下划线、点和连字符，最长 100 字符。场景名可用 `title`。已有模板还可能包含 `entities`、`nbt_metadata`、`data_version`。`marker_records` 用于保存分块重组后的独立标记来源。

### 坐标与三种写入结果

- X 向东、Y 向上、Z 向南。几何区间两端均包含。`size` 每轴 1 到 1024，内部存储是稀疏字典。局部坐标 `[0,0,0]` 的世界位置是 `origin`。CLI 查询局部用 `pos`，世界用 `world`。
- 默认 `space="local"`。指定 `"space":"world"` 后顶层几何使用世界坐标，父组以下仍按局部框架解释。普通 `checks`、渲染相机和裁剪框使用场景局部坐标。分析输入可单独指定 `space`。
- `minecraft:air` 明确清空。`omit` 从写入集合移除，放置时保留原地形。其余方块写入实际状态。`mode` 默认 `replace`，`keep` 保留含空气的已有记录，`if_air` 可写空缺或显式空气，`error` 在已有记录处报错。
- 后写优先。`origin` 不存进 Minecraft 结构 NBT。世界放置需要保留场景、标记文件或分块清单。`Compiled.grid[(x,y,z)]` 的 `Cell` 有 `state`、`group`、`nbt`、`node`、`generated`。`scene.world(p)` 和 `scene.local(p)` 做平移转换。
- 跨工程引用前固定组与标记的 `uid`。例如 `s.marker("守卫", "spawn", (3,1,3), uid="guardian", role="boss")` 的根级标记 ID 是 `@guardian`。只给 `vfx` 的 `data.pathUid` 时，编译器用该路径起点补 `at`。详见 [WEB 交换](web.md)。

## 可重复编辑的层级

JSON 与 Python 共用一套节点。`Scene` 继承 `Group`，几何方法返回所在组，`group` 返回新建的子组，`prefab` 返回预制件定义。可用 `append("操作名", **字段)` 写入任意节点。`guide --topic nodes` 返回全部必填与可选字段。

```python
from blockstudio import Project, Scene

s = Scene("demo:array", (48, 24, 48), params={"reach":18})
s.prefab("gauge").line((0,0,0), ({"$expr":"reach-1"},0,0), "minecraft:stone", uid="edge")
s.instance("gauge", "row", (2,2,2), count=4, step=(0,0,4))
p = Project(s.data)
p.patch({"target":"$scene", "set":{"params.reach":24}})
p.patch({"target":"row[1]/@edge", "set":{"block":"minecraft:gold_block"}})
assert sum(c.state.id=="minecraft:gold_block" for c in p.scene.grid.values()) == 24
assert len(p.scene.grid) == 96
```

- `group` 支持 `at`、`mirror`（`none/x/z`）、`rotate`（90 的整数倍）、`repeat`、`enabled`、`params`、`replace`。先镜像，再沿 Y 轴顺时针旋转，最后平移。重复步长在父框架中解释。方块的常见朝向属性随变换更新。自定义 NBT 的方向字段需核对。
- `{"repeat":{"count":4,"step":[0,0,4]}}` 可创建 `row[0]` 到 `row[3]`。单个实例的改变放入 `elements` 或 `overrides`。预制件通过 `instance` 共用。`reference` 引用相对路径 JSON，单独实例通过 `patches` 保存修改。引用边界默认为根文档所在目录，禁止循环，嵌套深度最多 24。子工程按其局部原点拼装，可用 `revision` 固定源摘要。参与拼装的 DataVersion 必须一致。
- `{"$param":"reach"}` 取当前参数。`{"$expr":"round(reach*0.75)"}` 在受限算术解释器下求值。支持加、减、乘、除、整除、取余、`pi`、`min/max/abs/round/floor/ceil/sqrt/sin/cos/rad/int`。角度转弧度用 `rad`。重复体可用 `index/count/angle`。同一层的参数值从父级作用域取值。整数体素坐标使用整数结果。
- 示例中组的显示路径为 `外层`，稳定 ID 为 `frame`，操作 ID 为 `frame/@edge`。数组实例有下标。`$scene` 修改根。未声明 `uid` 的匿名操作会退回节点序号，插入或重排前建议设置 `uid`。`set.name` 会为原来只有名称的组保留旧标识。
- `patch` 支持 `{"target":"frame","move":[2,0,0]}`、`{"target":"frame","copy":"copyA","move":[0,0,6]}`、`{"target":"frame","set":{"enabled":false}}`、`{"target":"frame","set":{"replace":{"minecraft:stone":"minecraft:basalt"}}}`。`append` 可给根或普通组追加节点数组。点路径可定位数组，例如 `to.1`。精确 ID 优先，组路径也支持通配符。批量参数调整优先改共同父级。
- `s.select(a,b).transform(pivot=a, offset=(1,0,0), rotate=90)` 先读选区再写回。`.copy("new",offset)`、`.paint(match,block,chance=80)` 支持复制和局部涂装。`transform` 可通过 `match/group/markers` 限定，`vacate` 选 `omit/air`，冲突默认报错。区域中有普通实体时需要先处理实体。

## 几何与地形

| 节点 | 核心参数与约定 |
| --- | --- |
| `block` | `at, block`，可带 `nbt`。属性写作 `minecraft:oak_stairs[facing=east,half=bottom]` |
| `box / cylinder / ellipsoid` | `from, to, block, hollow`。圆柱轴 `axis` 为 x、y 或 z。空心曲体按扫描行生成 |
| `line / omit` | `from, to`。线还需要 `block`。Python 中 `clear` 写显式空气 |
| `stamp` | `palette` 加 `blocks`，每行 `[x,y,z,调色板索引,可选方块实体NBT]`。适用于外部模型和 NBT。单格覆盖用 `retouch` |
| `curve` | `points, block, kind, radius`。`catmull/bezier/polyline`。半径可用单值或每个控制点一个值，范围 0 到 48 |
| `surface` | `grid` 是矩形控制网格，张量积贝塞尔曲面，`radius` 可加厚 |
| `loft` | 2 到 16 条贝塞尔控制线，每条 2 到 16 个点。`thickness` 沿法线的总厚度，支持每条线各自的沿程变化 |
| `sweep` | `points` 路径与 `profile` 二维闭合截面。`kind, up, twist, scale, hollow` 控制取样、初始方向、扭转、沿程缩放和空心 |
| `terrain` | `from, to, block`。`top/soil/depth` 设表层，`scale/octaves/seed/island` 设噪声。`heights[z][x]` 可传绝对 Y 值 |
| `boolean` | `operation` 选 `union/intersection/difference/xor`。`left/right` 接节点数组或预制件名称。左侧可用 `current`。`prefer` 控制交集归属，`material` 统一材质，`cut` 选 `omit/air` |

```python
from blockstudio import Group, Project, Scene

s = Scene("demo:geometry", (72,32,72), seed=17, params={"reach":18})
ring = s.radial("sheets", 7, (36,10,36))
rails = [
    [(2,0,z), (9,2,z*2), ({"$expr":"reach"},4,z)]
    for z in (-2,0,2)
]
ring.loft(rails, "minecraft:calcite", thickness=[1,[2,5,1],1],
          bend=[0,2,0], twist=18, uid="shell")
p = Project(s.data)
assert len(p.scene.groups) == 7
p.patch({"target":"$scene","set":{"params.reach":24}})

t = Scene("demo:csg", (24,18,24)).box((2,2,2),(21,11,21),"minecraft:stone")
t.carve(Group().cylinder((7,0,7),(16,13,16),"minecraft:stone",axis="y"))
assert t.compile().grid[12,6,12].state.air
```

`thickness=[1,[2,5,1],1]` 让两侧恒定一格，中间从两格增厚后变薄。`bend` 在路径中部达到最大偏移，`twist` 以度表示总扭角，`steps=[纵向采样数,横向采样数]` 可手动指定采样密度。放射阵列按 `start + index*sweep/count` 排列。非直角的剩余角度会在体素化前作用于曲线、曲面、扫掠、线段、单格或标记的控制点。已经离散化的复杂方块组合适合直角旋转。

`Group.parametric(fn,block,steps=(64,64))` 采样 `fn(u,v)`。`Group.volume(a,b,fn)` 调用 `fn(x,y,z)`，返回状态或 `None`。两者会把结果烘焙为普通 `stamp`，若要修改任意 Python 函数需保留脚本。JSON 参数编辑建议使用声明式节点。

## 空间材质与风化

```python
from blockstudio import Scene

s = Scene("demo:material", (24,14,16), seed=51)
mix = s.material("mix", [["minecraft:stone_bricks",8],["minecraft:andesite",2]], scale=4)
s.box((3,1,5),(20,8,7),mix)
s.line((4,0,4),(19,0,4),"minecraft:water")
s.dress((3,1,5),(20,8,7),[
    {"near":{"block":"minecraft:water","distance":3,"falloff":True},
     "block":"minecraft:mossy_stone_bricks","chance":0.9},
    {"corner":True,"chance":0.25,"block":"minecraft:cracked_stone_bricks"},
    {"gradient":{"axis":"y","from":1,"to":6},"noise":{"scale":3},
     "block":"minecraft:deepslate_bricks"}
])
s.scatter((3,1,5),(20,8,7),"minecraft:moss_carpet",faces=["up"],sky=True,spacing=3,chance=0.5)
s.weather((3,1,5),(20,8,7),{"minecraft:stone_bricks":"minecraft:cracked_stone_bricks"},
          intensity=0.35, wetness=0.5, erosion=0.02)
assert s.compile().grid == s.compile().grid
```

- `materials` 接固定状态、`[[状态,权重],...]` 或 `{"choices":[...],"scale":4,"detail":0.14,"seed":8}`。引用名称以 `$` 开头。随机值由种子和位置决定。`scale` 控制相邻方块的相关范围。
- `dress` 在冻结的输入上按规则顺序匹配，第一条命中生效。`match` 限定原 ID。`exposure` 选 `surface/outside/buried/sheltered/any`。`faces`、`sky`、`corner` 限制面、向天开口和水平转角。`near` 使用指定半径内的体素中心距离，`gradient` 支持起止概率，`noise` 支持 `scale/detail`。
- `scatter` 共用上述遮罩，另支持 `spacing`、`length` 或 `[最短,最长]`、`direction`、`align`。`weather` 用 ID 到新状态的映射，控制 `intensity/wetness/scale/erosion`。`protect` 可列出标记路径或成对边界。散布和风化概率范围 0 到 1，简单 `paint.chance` 使用 0 到 100。
- 资源包优先级与手动预览映射见[资源配置](bridge.md)。对实际会自行生长、失去支撑或遇水变化的方块请做实机回读。

## 预算与分块

每轴上限 1024 不代表能写满全部体积。单个普通实体图元和地形的预算为 4,194,304 格，空心方盒按壳层计，曲面另有取样预算。展开操作最多 250,000，分组深度上限 32。大量工程建议通过 `reference` 装配，按组或局部盒子渲染，使用 `split` 后从磁盘校验。可见性索引保留整份稀疏网格的邻格信息。
