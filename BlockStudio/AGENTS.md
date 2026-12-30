# BlockStudio 工作指南

本仓库提供 Agent 使用的建筑工具。操作具体结构时，将 JSON 或生成脚本作为源文件，保留版本和导出路径。仓库根目录可以直接运行 `python -m blockstudio`。

1. 用 `guide` 或 `guide --topic <命令或操作>` 查询当前接口。完整文档从 [README](README.md) 进入。优先用固定 `uid` 命名要长期编辑的组和节点。
2. 用同一资源配置贯穿搜索、编译、渲染、检查和导出。`catalog get` 给出属性和默认值。需要正式验证时用 `--strict`。静态读取 JAR 不需要启动游戏。
3. 通过 `Project`、`request` 或 MCP 操作。处理大型输入先用 `inspect --region ... --cells --limit 16`、`node` 或 `pick --rect ...` 限定范围。
4. 默认先用色块检查形状，确认后用 MCP 的 `bake_textures=true` 或命令行的 `--assets`、`--profile` 烘焙贴图。看过 `texture_hint` 和 `fallback_examples` 再判断配色。渲染保留原 PNG、`.bspick`、`.camera.json`。用 `pick` 和 `node` 查清方块来源。修改前试跑 `patch-pixel --dry-run`。单格改动可用 `--target voxel`，多点改动用 `patch-pixels`。用新的输出目录和原相机复拍，再用 `compare` 查看差异。
5. 交付前按用途执行 `validate`、`analyze`、`build`。需要分块时做 `split` 和 `join --compare`。用 `manifest.json` 查产物归属、未验证状态、模拟外观和警告。
6. `live` 和 `verify` 针对独立测试环境。只有显式选择的实机操作才会运行游戏和 Mod 代码。给用户提供预览、可核实的验证结果和重要限制。
7. WEB 交接使用 `guide --topic manual.web`。在组和标记上固定 `uid`。先做 `web validate --previous`，再用新目录 `web export` 和 `web verify`。投影始终从局部值重算。交给 WorldStudio 时启用 `--worldstudio`。已有 `web-placement/1` 时直接用 `web placement` 指定实例与 UID，不重复输入原点。地形必须保留采样空隙。区分规划和实机回执。

8. 固定地图和关卡层用 `guide --topic manual.level`。已有生成器时可以直接读成品，保留其点位与原始配置。先用 `routes` 存基准，保持同一套实体、资源和接近规则。给关键支路独立的 `bounds`。修改前用 `level edit --dry-run` 检查差异，交付前用 `routes --baseline ... --enforce` 复核。明确区分两版实测和同图临时封路。整图只在选区内展开实体，保留原始层文件追溯来源。

9. 整图检查、多状态验收与模板清点用 `guide --topic manual.audit`。整图支撑交给 `integrity`，用 region 限制报告并保留区外支撑。多人或机关改动可以传入 `states` 的独立图层开关和补丁。用 `structure` 读原始模板与拼图候选连接。报告区分地图通行、逻辑权限和未经模拟的生成行为。

10. 混合移动和视角引导用 `guide --topic manual.journey`。先检查 `journey` 的 `reachable`、`passed` 与引导警告，再查看指定节点截图。GameBridge 使用计划的世界脚底位置和显式平移，预检后按需在独立环境执行，保留计划与回执并用 `journey-check` 核对。交付时标明哪些模式经过实机验证。

11. 实走验收用 `guide --topic manual.playtest`。直坡使用 `forward_only`，有转角的步道用 `walk`。先预检，明确执行时传 `--execute`，用 `--scene` 保留卡点来源和 3D 轨迹。分别报告 `reached`、`outcome` 和 `unverified`。回归时保留相同规则并传 `--baseline`，比较前后使用的服务端时钟模式须一致。

12. 掩体试验场用 `guide --topic manual.arena`。先 `arena sample` 查锁定与建墙前后的结果。向新目录 `arena export` 后用 `arena verify --enforce` 复查。动态场景从 `empty` 起步，单独交付补丁。已旋转的结构只平移一次。用放置后的配方和 `arena timing --require-server --enforce` 查计划建墙刻及前后各一刻。用 `arena compare` 复核完整施法。区分模拟回读、服务端时刻与实际伤害。

维护工具时用 `python -m unittest discover -s tests -v`。`examples/agent_loop.py`、`examples/level_lab.py`、`examples/audit_lab.py`、`examples/journey_lab.py` 和 `examples/arena_lab.py` 提供小型集成校验。测试生成物放 `out/`，机器专用配置和资源放 `.local/`。核心工具代码不依赖同级 Mod 源码。WEB 实机脚本仅在显式调用时使用可信的同级 Studio 和独立测试存档。
