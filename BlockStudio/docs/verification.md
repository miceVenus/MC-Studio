# BlockStudio 验证记录

## 0.5.0 · 混合移动、视线和输入回执

Windows 本机执行 `python -m unittest discover -s tests -v`。140 项中 139 项通过，1 项依赖 `BLOCKSTUDIO_TEST_SESSION` 的独立 NeoForge 放置测试未启用。新增 19 项测试包含负坐标、换乘条件、潜水换气、倒置支撑、航道宽度、轨道坡度和权限、气流碰撞、视线、像素反查、服务端偏差与断线清理。另行使用 GameBridge 测试了实际玩家输入。

| 场景 | 结果与边界 |
| --- | --- |
| [独立港口](../examples/journey_lab.py) | `python -m examples.journey_lab -o out/tide --shots 12`。41 步，第 7 步登船，第 23 步入水。渲染 12 张图，4 处关键视角提示缺少引导物。第 30 步像素 (384, 156) 可定位到世界坐标 (18, 7, 7) 的 `@arch`。使用合成配色 |
| 外部固定地图 | 离线验证 30 条水下路线、4 条倒置路线和 3 条显式气流轨迹。另在 416 × 224 × 416 的原图上指定单向登船与下潜连接，求得 169 步。第 59 到 68 步的样本中，下潜点中心始终在画面外。仅检查了指定点，其他引导物可另设样本 |
| [GameBridge 独立测试](../examples/journey_live.py) | 新建生存测试世界，放置自制小码头。步行和步行转潜水两份计划共记录 6 + 5 个检查点，含各自起点。客户端按键移动，逐点观察，两段均获服务端终点确认。用 `journey-check` 离线复核两份回执。实例已关闭 |

真实输入覆盖步行和入水游动。船、轨道、气流与倒置使用离线几何或受控接口测试，实际机制由目标 Mod 决定。渲染器忽略连片水体内部的重复顶面，并根据水下镜头距离模拟衰减。视线检查按碰撞箱和设定视距估算。外部地图、游戏资源与会话回执未打包。详细用法见 [混合寻路手册](journey.md)。

## 0.4.0 · 整图、机关状态与模板清点

Windows 本机运行 `python -m unittest discover -s tests -v`。121 项中 120 项通过，1 项需要独立游戏会话的 NeoForge 测试未启用。浏览器检查覆盖整图筛选、坐标定位、刷怪笼查询、状态矩阵和路线视图。仓库内可用 `python -m examples.audit_lab -o out/audit-lab` 生成不依赖客户端或 Mod 的独立样例。

| 场景 | 验收结果 |
| --- | --- |
| 整图连通分量 | 45 张随机地图逐组与逐格六邻域搜索核对数量、大小及包围盒。跨区块拱桥仅报告拱顶区域时能追到区外支撑，移除两端后得到 1 组共 36 格。材质分组能定位仍贴地但已脱离树干的根段 |
| 外部固定地图 | 直接向 PackedMap 传入三张已解码的地图。640 × 192 × 640、384 × 192 × 384、96 × 144 × 96 三图在各自规则下均无异常。检查 16 个补给桶的支撑和净空、214 个悬藤末端到允许支撑材质的链条。移除中心锚点后第三张图出现 1 组 77,596 格的悬空岛体 |
| 本机耗时 | 最大地图 78,643,200 格，整图连通、附着检查及生成 JSON、PNG、HTML 合计约 2.6 秒。单次观察，不包含外部存储解码和构造 PackedMap 的时间 |
| 多状态 | 独立样例的桥梁完整、断裂、玩家搭回分别通、断、通，备用路线持续可达。真实地图的稀疏图层模拟岩盖消失，共 982 格。下行线路由断开变为 360 步可达，再恢复底图后首个障碍在第 10 步、世界坐标 (16,94,5)。备用路线始终 53 步，两次运行报告摘要一致，底图校验值不变 |
| Jigsaw | AoA Plus 1.20d 的开宇神庙。跨命名空间找到 5 份模板、8 个拼图方块、4 个结构方块和 4 条候选连接。东南模板 (3,5,10) 有 1 个开宇刷怪笼，四类陷阱分别 184、97、67、57 格，共 405 格。读前读后源 JAR 摘要一致 |

外部样本和 Mod 未收入发行包。整图为只读诊断。状态检查以传入的变化和路线规则为准，未运行玩家事件或授权逻辑。神庙使用自定义生成类型 `aoaplus:legacy_structure`。模板计数与候选连接不保证实际生成数量和位置。详见[使用范围与参数](audit.md)。

## 0.3.1 · 静态模型遮挡

在两份本机湖岸样本的内存副本中去掉 6 条手写形状配置，保留原有发光设置、资源和相机。新版本自动纠正了 7 种状态、82 个方块的遮挡判断。两张 PNG 均与各自的手工修正版逐字节一致，像素反查差异为 0。外部样本及其资源未随包发布。

运行 `python -m unittest discover -s tests -v`，105 项通过，跳过 1 项需要独立游戏会话的实机测试。`tests/test_occlusion.py` 自建小型资源 JAR，覆盖交叉模型、薄块、镂空框、透明贴图、状态旋转、资源包覆盖和实际渲染后的像素反查。

## 0.3.0 · 固定地图与路线回归

在 Windows、Python 3.14.5、Chrome、JDK 21 与独立 NeoForge GameTest 环境中运行完整测试。103 项通过，无跳过。新增 15 项分层和固定地图测试、12 项路径和交互报告测试。浏览器检查覆盖不可达、零步、自定义走廊、立体模式、Y 剖面和键盘定位。GameTest 检查原有的结构放置、读取、局部更新和反向同步。路径结果来自离线模型。

```powershell
python -m unittest discover -s tests -p "test_routes.py" -v
python -m unittest discover -s tests -p "test_level.py" -v
python -m examples.level_lab -o out/lab
python -m blockstudio routes out/lab/level.json --baseline out/lab/reference -o out/lab-recheck --enforce
```

| 检查 | 结果 |
| --- | --- |
| 两份独立测试场工程 | 启用跨渠层后主通道 54 → 16 步。北侧备用通道仍为 10 步。关闭该层时报告首处断路和预算超限 |
| 多层地形 | 承重区贴地，桥跨和悬挑不参与填挖。覆盖受保护通道、另一层已挖掉的支撑面、水面和超出预算的地基 |
| 大地图 | 256³ 固定底图上稀疏叠加 9 格。关闭改动层后，全部体素与底图一致。另测 256 项调色板与大于 8 MiB 的字节数组 |
| 本机外部生成器样本 | 288 × 160 × 288，141 项调色板。保留格式导出后逐体素、逐状态和外部点表语义一致。原文件不在发行包中 |
| 外部参考报告 | 按原生成器的接近顺序，在同一活动范围比较 38 个目标的纯步行和允许跳跃距离。76 项一致，另有 7 条限定走廊可达。改按最近可达位置时 23 项距离有变化，两套规则不能直接混用 |
| 临时封路回放 | 当前入口至地下通道为 38 步。原图上临时禁止通过桥头的 3 个脚底格后为 218 步。此对照为同图模拟，未取得历史地图，也未在游戏中驱动玩家实走 |

完整测试日志位于本机 `out/level-verification/full-tests.log`。本机输出目录 `out/level-0.3/` 有可离线打开的报告。发行包的独立演示只采用仓库自己的测试数据。移动模型与导出边界见 [关卡手册](level.md)。

## 0.2.0 · WEB 建筑交换

在 Windows、Python 3.14.5、Chrome WebGL2、JDK 21、Minecraft Java 1.21.1 和 NeoForge 21.1.268 环境中完成 76 项测试，含 27 项 WEB 专项测试和一次独立 GameTest，未跳过用例。完整回归的本机日志在 `out/verification/web-tests.log`。源码包中不含本机游戏安装、游戏缓存或实机存档。

```powershell
python -m unittest discover -s tests -p "test_web*.py" -v
python -m blockstudio guide --topic manual.web
```

| 范围 | 验证结果 |
| --- | --- |
| 可复现性 | 同一工程无缓存、冷缓存、热缓存导出字节相同。重复制作首轮交接样件，54 份依赖的摘要一致 |
| 祭坛 | 两次独立测试，每次在两个原点由两名玩家同时触发。共 28 项断言通过，每次触发仅出现一个守卫 |
| 稳定标记和局部几何 | 32 个标记。向北平移 30 格核对 230 处坐标。改名、删除、缺失引用、越界和旧摘要均有回归用例 |
| 分块 | 负坐标样件跨 8 片，原生模板字节相同。显式空气、未写入格、方向、方块实体标签与跨区块路径均受检查 |
| 只读地形 | 12 份网格与 WorldStudio 逐格对照，局部 NBT 对照 4,096 格。阻挡、悬空、桥洞和粗采样分开验证 |
| 接收端 | 17 份文档共 107 个依赖通过公共读取器。跨语言核对 150 处弧长采样。WorldStudio 将入口墙和承重缺口分别定位到正确坐标，粗采样与缺样保留未知 |
| 放置文件回读 | 独立读取 WorldStudio 的 14 份 `web-placement/1` 并与其投影对照。15 个实例、480 条标记记录一致。其中 13 个规划实例、2 个具备历史实机证据的实例 |
| 真实放置 | 独立主世界，种子 771。GameBridge 放置 5 个实例，WorldStudio 采样。295 个写入格方块 ID 一致，三组重置前后 294,912 格方块 ID 一致 |

[WEB 手册](web.md) 给出离线复核与重新采集方式。离线复核使用交接目录中的证据，不会启动游戏。真实放置未测试 AoA 目标维度。WorldStudio 识别到主世界两个测试位置均有地形冲突。原点有五处出生净空占用，北移处有两处支撑缺口和六列入口占用。方块 ID 一致不保证实体、所有状态和任意自定义 NBT 在实机中保持不变。测试箱子的自定义 `probe` 字段未被原版箱子回存。机制信息使用独立 JSON。合成地基测试只检查所声明的规则，最终选址由 WorldStudio 决定。

## 0.1.0 · 历史验证记录

在 Windows、Python 3.14.5、Chrome WebGL2、JDK 21、Minecraft Java 1.21.1 和 NeoForge 21.1.268 下验证。下列 `out/` 路径是本地检查记录。源码包和 Python 轮子不带本机资源、游戏截图、外部结构或运行缓存。

### 复现方式

```powershell
python -m unittest discover -s tests -v
python -m examples.agent_loop --review
python -m blockstudio --pretty guide --topic manual
```

运行所有测试需要 Chrome、Chromium 或 Edge，以及独立的临时 GameTest 会话。无游戏环境时 `test_bridge` 会跳过。下列示例中的 `$jdk21` 指向本地 JDK 21。每次使用一个新的空目录，运行后关闭会话。

```powershell
$session = ".local/test-001"
python -m blockstudio live start $session --jdk $jdk21
$env:BLOCKSTUDIO_TEST_SESSION = $session
try {
    python -m unittest discover -s tests -v
} finally {
    python -m blockstudio live stop $session
    Remove-Item Env:BLOCKSTUDIO_TEST_SESSION
}
```

### 实测结果

| 领域 | 本机结果 | 可查记录 |
| --- | --- | --- |
| 自动化 | 49 项通过，含真实浏览器、MCP 标准输入输出和 GameTest，无跳过 | `out/verification/tests.log` |
| 静态与实机资源 | 原版与两份 AoA JAR 合计 2,387 个运行时方块 ID，有中文名 2,377 个，默认状态带贴图 2,363 个，其中 134 个使用静态适配器 | `out/verification/aoa-coverage.json` |
| 另一组 Mod | 1,458 个运行时 ID，1,437 个默认状态带贴图，230 个缺中文名 | `out/verification/tide-coverage.json` |
| 旧 NBT | 两份 JAR 中的 34 份指定旧模板走原版本和 DataFixer 升级两条路线，各 34 份通过严格校验和往返，拆出 660 个组件 | `out/aoa-source/index.json`、`out/aoa-upgraded/index.json` |
| 分块 | 上述两条路线合计 68 次拆分重组，规范化 NBT 全部相同 | `out/verification/gardencia-chunks.json` |
| 稀疏体积 | 256³、负原点、123 个实际方块、8 个显式空气、1 个方块实体、1 个普通实体，拆成 13 片后 NBT 一致 | `out/verification/sparse/report.json` |
| 像素编辑 | 960 × 640 图像的 (333,375) 指到局部 (3,2,3)、世界 (-32,66,23)、`sample/@bar`。参数从 3 改到 6 共影响 21 格和 1 个标记，复用 3 个节点，另一组件保持原样，旧图拒写 | `out/tool-example/report.json` |
| 固定机位 | 44,350 个可见像素发生变化，截图和相机记录随构建保存 | `out/tool-example/comparison/compare.html` |
| 实机增量 | 独立开发客户端只写了改变的 21 格，最终 138 条全部匹配，实际发光与碰撞对照无差异，回读方块 ID 集合一致 | `out/tool-example/real/report.json` |
| 真实加载 | 4 种旋转各放置 138 个方块。种子 771 在区块 (-443,-319) 生成 1 个预设片段 | `out/verification/tool-worldgen/result.json` |

旧模板的 DataVersion 分布为 2230 共 20 份、2586 共 14 份。两份 JAR 有重名资源，共 17 个资源 ID、34 份输入文件、20 种规范化内容。测试保留各来源，检查原始版本及迁移后的 3955。不能据此推断任意旧 Mod 的重命名、私有 NBT 都有迁移规则。

### 交付边界

- 资源统计只覆盖列出的本地组合和每个 ID 的默认状态。AoA 组合有 7 个按不可见处理的方块、17 个仍需特殊适配的模型，含 14 个原版头部模型及 `aoa3:air_gap`、`aoa3:banner_extension`、`aoa3:killzone`。
- 离线渲染采用 WebGL2 与本机可读取的材质，模拟透明、环境遮蔽、日照阴影和自发光。游戏自定义渲染、资源包着色、流体、连接状态和动态碰撞需实机核对。只有带可见性索引的离线原图支持像素反查。
- 几何缓存复用纯生成操作和子工程。覆盖顺序、修饰器及检查会重新执行。局部渲染按组件或裁剪范围输出。大尺寸工程仍受内存、贴图数量、可见面和生成预算限制。
- 游戏回读按范围导出当前方块和方块实体。普通实体、动作事件和未记录的原始参数不能从世界中恢复。`live` 面向隔离沙盒，`verify` 面向目标版本的一次构建验证。
- 外部模型按静态网格体素化。复杂材质、蒙皮动画、压缩扩展和非封闭网格的内部判断存在限制。楼梯与半砖是近似拟合。

资源配置、迁移、分块和实机操作见 [bridge.md](bridge.md)。场景约定见 [scene.md](scene.md)。
