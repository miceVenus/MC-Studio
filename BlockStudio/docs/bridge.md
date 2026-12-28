# Mod 资源、原生 NBT 和 NeoForge 验证

[Agent 操作](API.md) · [场景](scene.md) · [验证记录](verification.md)

## 在编译 Mod 之前使用自定义方块

把下面的声明保存为 `custom.json`。属性值和默认值使用字符串，`color` 提供预览占位色。

```json
{
  "eclipse_orrery:orrery_pedestal": {
    "properties": {"lit": ["false", "true"]},
    "default": {"lit": "false"},
    "color": "#A467C1"
  }
}
```

场景可直接使用 `eclipse_orrery:orrery_pedestal[lit=true]`。在独立安装环境执行以下命令。

```sh
python -m blockstudio validate platform.json --strict --catalog custom.json
python -m blockstudio build platform.json --strict --catalog custom.json -o out
```

离线构建会校验属性并把真实 ID 与状态写入 NBT。导入游戏时仍需由宿主 Mod 注册该方块，贴图、碰撞和交互需用真实资源和游戏验证。

## 本地资源配置

`catalog scan` 将本地 Minecraft 客户端 JAR、Mod、资源包及注册信息整理成 `profile.json`、`catalog.json` 和 `coverage.json`。所有命令从当前项目根目录运行。下列 `$...` 变量指向本机已有输入，需要换成实际位置。`--mods` 是含 JAR 的目录，`--assets` 可重复传入资源根目录、ZIP 或 JAR。每次扫描选用新的输出目录。

```powershell
python -m blockstudio catalog scan --minecraft $clientJar --mods $mods --language $assetIndex --assets $pack -o .local/static
python -m blockstudio catalog scan --minecraft $clientJar --mods $trustedMods --language $assetIndex --assets $pack --live --jdk $jdk21 -o .local/runtime
$profile = ".local/runtime/profile.json"
python -m blockstudio catalog stats --profile $profile
python -m blockstudio catalog search "砖" --limit 8 --profile $profile
python -m blockstudio catalog get 'minecraft:stone_stairs[facing=north,half=bottom]' --faces --profile $profile
python -m blockstudio catalog audit --profile $profile --namespace minecraft -o out/coverage.json
```

1. **静态读取**。无输入注册表时，从 `assets/<namespace>/blockstates` 推断候选 ID。加载模型父链、变体与 multipart、纹理引用、UV、面旋转和语言文件。`--language` 接本地启动器的 `assets/indexes/<版本>.json` 或语言 JSON。语言包、Mod 的翻译覆盖顺序取决于传入的资源。未提供中文时保留其他可用名称或 ID。
2. **运行时注册表**。`--live` 启动专用 NeoForge 进程，真正加载 `--mods` 下的代码及依赖。仅使用可信且与目标版本兼容的 Mod。输出另有 `registry.json`。也可单独执行 `catalog live --mods ... --jdk ... -o live.json`，之后使用 `catalog scan --input live.json ...` 静态重建资源。`--discover` 可额外保留运行时没有注册的静态候选。
3. **正式校验**。`--strict` 要求所有用到的方块可验证属性。`catalog get` 提供默认状态、属性、翻译、发光及碰撞信息，配合资源配置可查模型面和贴图。碰撞箱在注册快照中用十六分之一格表示，支持小数。`live read` 返回实际世界的方块局部坐标，单位为格。
4. **覆盖与例外**。`coverage.json` 按默认状态列出缺失项。`textured` 含有贴图的静态适配模型，`adapters` 为其中的子集。`requires_adapter` 是仍需适配的特殊模型。动画纹理使用静态帧，加权变体采用固定选择。方块实体渲染器、自定义 Java 着色、邻格相关模型与碰撞、生态群系着色可能有偏差。碰撞快照来自受控的无邻格环境，关键点用实机复核。

**预览遮挡判断**。从 0.3.1 起，预览按方块状态检查最终模型和资源包覆盖后的贴图。只有六个边界都具备完整、朝外、不透明的面，才会把该模型视为能完全遮挡邻格的方块。交叉植物、按钮、镂空贴图会保留邻格表面。多个小面拼合或贴图透明度无法确认时也会保留邻面，可能多绘制少量内部面。已有的 `appearance.boxes` 和非实心标记仍然有效。此判断只影响预览、离线渲染和像素反查，不修改碰撞数据或 NBT。旧版 HTML 已内嵌模型和渲染逻辑，需重新生成。

手写配置可使用下面的格式。文件路径相对 `profile.json`，资源顺序由低到高，命令行追加的 `--assets` 优先级更高。文件夹根目录下应直接有 `assets/`。配置引用本地文件，迁移机器时要同步资源或修正路径。

```json
{"catalog":"catalog.json","assets":["../client.jar","../mods/example.jar","../packs/override.zip"]}
```

已有 `reports/blocks.json`、ID 列表或属性快照可用 `catalog make --input ... --assets ... --labels ... -o ...` 合并。`--labels` 支持以制表符分隔的 ID 与名称。`catalog search` 还可按 `--namespace`、`--prop`、`--color`、`--offset` 检索。

复杂模型可在场景顶层用 `appearance` 覆盖预览。下面是该字段的值，方盒单位 0 到 16，透明度按百分比，发光等级 0 到 15。自定义贴图需要相应资源层。映射只影响预览，最终 NBT 和空间分析仍使用真实方块状态。

```json
{
  "demo:custom": {
    "boxes":[[0,0,0,16,8,16]],
    "texture":"minecraft:block/stone",
    "textures":{"up":"minecraft:block/gold_block"},
    "opacity":100,
    "glow":0,
    "color":"#9a9788"
  }
}
```

## 旧结构导入、拆解和迁移

```powershell
python -m blockstudio library $modA $modB --match '*gardencia/*' --limit 5
python -m blockstudio library $modA $modB --match '*gardencia/*' --split component -o out/imports
python -m blockstudio library $modA $modB --match '*gardencia/*' --split component --upgrade --jdk $jdk21 --mods $trustedMods --profile $profile --strict -o out/upgraded
python -m blockstudio import $oldNbt --id demo:legacy --split material -o work/legacy.json
python -m blockstudio migrate $oldNbt --jdk $jdk21 --mods $trustedMods -o out/current.nbt
```

- `import` 和 `migrate` 可读独立文件或 `file.jar!data/ns/structure/name.nbt`。`library` 接多个 JAR、模板目录或 NBT，识别 `structure` 和旧版 `structures`。无 `-o` 时只做索引。有输出目录时导出可编辑 JSON、重导 NBT 和 `index.json`，对每份重新导入核验。同名资源按来源分开，便于比较覆盖。
- `--split none` 保留一个稀疏 `stamp`。`component` 按同 ID 且六面相邻的岛拆组，`island` 忽略材质划分连通岛，`material` 按材质，`layer` 按 Y 划分。`library` 默认 `component`，`import` 默认 `none`。
- 旧模板默认保留原 DataVersion 和类型化 NBT。接受本工具可读的结构格式且版本为 1 到 3955。缺版本须明确 `--assume-version`，多套调色板用 `--palette-index` 选一套。较新版本不能向下猜测。单份解压 NBT 上限 128 MiB。
- `migrate` 或 `library --upgrade` 使用游戏自带 DataFixer 真正升级。不会凭空补回缺失的 Mod 或猜测自定义 ID 改名。跨版本组装、写入现代状态和实机放置前应先迁移。保存原始文件，另用 `--profile ... --strict` 校验目标整合包。
- `blockstudio.typed("byte", 1)` 对应 `{"$type":"byte","value":1}`，支持带类型的数值、数组、列表及空列表。导出按稳定的调色板与坐标顺序规范化。文件原有压缩时间、调色板排列等编码细节可能改变。

## 生成 Mod 资源、分块和导入模型

```powershell
python -m blockstudio build work/loop.json --profile $profile --strict --review -o out/verified
python -m blockstudio split work/loop.json --height 16 --profile $profile --strict -o out/parts
python -m blockstudio join out/parts --compare work/loop.json --profile $profile --strict -o out/combined.nbt
python -m blockstudio join out/parts/layout.json --compare work/loop.json --profile $profile --strict -o out/combined.json
python -m blockstudio voxelize examples/mesh/beacon.obj --id demo:mesh --palette examples/mesh/blocks.json --resolution 32 --solid --partial -o out/mesh.json
```

`build` 写出 `resources/data/<namespace>/structure/<path>.nbt`、机制标记和构建清单。按需把 `resources/data` 中的目标资源交给 Mod。`manifest.json` 保留版本、内容摘要、组件统计、依赖与材质诊断。`build` 再次写入前按清单校验所有输出，手改的同名文件会产生 `output_conflict`。资源包、脚本、预览和 `.bspick` 无需放入 Mod。

场景可加入 `"worldgen":{"biomes":"#minecraft:is_overworld","spacing":28,"separation":7}`，生成一片式 Jigsaw 的 `structure`、`structure_set` 和 `template_pool` 三份数据。支持群系标签或 ID 数组、`salt`、`terrain_adaptation`、`height`、`heightmap` 和 `step`。间距以区块为单位且 `spacing > separation`。有限尺寸的单片预设超限会拒绝，分块交付需由 Mod 按清单调度放置。

`split` 对齐真实世界 X/Z 的 16 格边界，负坐标按向下取整，`--height` 可选 Y 分层。`layout.json` 为每片记录 `id, chunk, offset, world, size, path, sha256` 等。固定位置用 `world`，另选原点时加 `offset`。未写入区块无需放置。拆分后从磁盘重读，校验几何、状态、显式空气、原点、范围、方块实体、普通实体、版本、扩展元数据及标记摘要。`join` 不带 `-o` 也能检查。重组 JSON 是扁平几何与标记，保留原工程用于继续参数编辑。

`voxelize` 接受静态 OBJ/MTL、glTF 2.0 和 GLB。`--resolution` 设最长边格数，也可选 `--voxel-size`。`--up z` 可切换向上轴。默认外壳，`--solid` 用于封闭网格。`--block` 可重复指定，或用调色板数组列出 `state` 与可选 `color/material`。`--partial` 通过 2×2×2 子体素拟合可用的楼梯和半砖。贴图路径相对模型文件，PNG 有内置解码，JPEG 等可选安装 Pillow。模型导入不执行骨骼、动画、着色程序或外部网络请求。

## 真实游戏验证

源码的 `bridge/` 是独立的 NeoForge 21.1.268 Gradle 项目。需要 JDK 21，可通过 `--jdk`、`JDK21_HOME` 或 `JAVA_HOME` 指定。安装轮子后请额外传 `--bridge <源码位置>/bridge`。命令默认将 Gradle 构建设为离线模式，初次准备 Wrapper 和依赖时可能需要网络，未缓存的依赖可用 `--online` 解析。`--gradle-home` 可设置缓存位置。共用同一份 Gradle 工程时顺序执行各个调试会话和构建。

```powershell
python -m blockstudio verify out/verified --jdk $jdk21
```

`verify` 读取构建清单，在独立 GameTest 环境中依次试放四个朝向，写出 `verification/*.json`。带世界生成的构建默认还跑一次真实的生成检查。可用 `--no-worldgen` 只查放置。涉及 Mod 的结构加 `--mods $trustedMods`。验证世界生成会受目标群系、数据包、种子和游戏机制影响。

### 局部推送和回读

下面的命令对应 [Agent 手册](API.md) 中修改后的 `work/loop.json`。`fixture()` 生成修改前的版本。默认启动无界面的 GameTest 沙盒。每次指定新的、空的会话目录。使用 `--client-index` 时启动带独立本地世界的开发客户端，额外支持相机和截图。索引对应的资源对象也要已在本机。

```powershell
python -c "from examples.agent_loop import fixture; fixture().save('work/base.json')"
$session = ".local/isolated-test"
python -m blockstudio live start $session --jdk $jdk21 --client-index $assetIndex
python -m blockstudio live status $session
python -m blockstudio live push $session work/base.json --strict
python -m blockstudio live camera $session --eye -23 73.6 34 --target -29 67.6 23 --time 6000
python -m blockstudio live screenshot $session --delay 100 -o out/before.png
python -m blockstudio live push $session work/loop.json --base work/base.json --region 2 1 2 4 7 3 --strict
python -m blockstudio live advance $session 20
python -m blockstudio live audit $session work/loop.json --strict -o out/audit.json
python -m blockstudio live read $session --at -32 66 23 --at -32 71 22
python -m blockstudio live screenshot $session --delay 40 -o out/after.png
python -m blockstudio live pull $session --id demo:readback --region -35 64 20 -24 72 25 -o out/readback.json
python -m blockstudio live stop $session
```

- `start` 新建本地沙盒。调试模块仅在显式启用会话、且运行于所选 GameTest 或专用开发世界时处理文件请求。没有远程监听端口。`--show` 可显示客户端，`camera --creative` 让测试玩家进入可编辑模式。`--time` 使用 0 到 23999 的游戏日内时刻。需要开发客户端的两项命令在服务端模式不可用。
- `push` 与 `audit` 的 `--at` 是世界原点，默认取工程 `origin`。`--region` 为局部范围。指定 `--base` 需要已按相同尺寸和原点实际放置过的基线。差量包括方块实体变化，变为未写入的格子从该会话保存的原始地形恢复。单次推送上限 500,000 条。只发送方块和方块实体，普通实体数量见 `skipped_entities`。
- `advance` 等待若干游戏刻。`read` 可给 1 到 4096 个世界点，返回状态、方块实体、碰撞、方块光、天空光和发光等级。`audit` 分批核对明确写入的格子。查看 `placement_matches`、`differences` 与样例，尤其注意会流动、生长或连接的方块。游戏本身可能改变放置后的状态。
- `pull` 输入世界边界，最多 262,144 格，生成带 `origin` 的新 `stamp` 工程。`--air` 保留显式空气。反向同步生成独立文件，可与原图对照、选择性合并。它不恢复原生成公式或运行时没有保存的组件树。
- 沙盒只处理 X/Z 绝对值不超过 2048 且在世界高度内的位置。`stop` 关闭当前沙盒，日志和输出留在会话目录。客户端原生截图不含 `.bspick`。要定位方块请用离线渲染或按世界坐标执行 `live read`。

### Java 构建

常规 `bridge/gradlew.bat build` 生成 `bridge/build/libs/blockstudio-bridge-0.1.0.jar`。它包含注册信息读取和显式沙盒逻辑。`src/probe` 下的 DataFixer 和 GameTest 用例只在调试任务中编入。完整命令行联动还依赖源码中的 Gradle 配置与 Python 侧会话管理。无需往正式 Mod 或日常游戏目录拷入这些调试文件。
