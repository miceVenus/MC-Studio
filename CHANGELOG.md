# MC Studio 版本记录

## 0.4.0 · 2026-12-30

### 新模块与素材复用

- [PropStudio](PropStudio/README.md) 接入 CLI 和 MCP。支持从材质族生成方块、编辑交互家具、预览短动画、导出方块注册表与 NeoForge 工程。GameBridge 可录制和回放机关事件。
- [WEB-Atlas 导入](docs/assets.md) 支持建筑、实体、特效和自定义方块。预检会检查原生格式、方块依赖和本地冲突。确认后用 `--apply --expect <planId>` 新增文件，`mcstudio assets status` 可离线查询来源和本地改动。
- [MusicStudio](MusicStudio/README.md) 成为第八个模块。CLI 和 MCP 可读写原生 `.muser.json` 工程、分析混音、生成 A/B 试听并导出 Minecraft 音频资源。渲染需要另装 muser。

### 战斗联调与验收

- 新增[共享战斗时间轴](docs/combat.md)。动作、光束、弹幕和伤害窗口绑定到同一组事件，支持按 tick 采样、调整事件时间、导出时间表和核对录制版本。用 `mcstudio guide linked` 复跑“折光”示例。
- EntityStudio 新增[材质分析和多距离预览](EntityStudio/MATERIALS.md)，可在同一动作帧比较 5、15、30、60 格的表现。VFXStudio 增加光束和螺旋几何，BattleStudio 支持弹幕编排和掩体测试。
- WorldStudio、BlockStudio 和 GameBridge 统一试验场坐标与机位。支持[场地回读](GameBridge/RANGE_REVIEW.md)以及[固定机位录制和对比](GameBridge/TAKES.md)。离线预测和实机记录分别标注。
- [Agent 指南](docs/agents.md) 增加跨模块调用顺序、示例和前置条件。独立安装的 Studio 可继续使用随包提供的公共代码。

### 从 0.3.0 升级

- 源码安装请重新运行 `python -m pip install -e .`，再用 `mcstudio --version` 确认统一发行包为 0.4.0。各 Studio 独立包和数据格式沿用各自的版本号。
- 战斗录制中的图片路径默认相对录制 JSON 所在目录解析。旧工程若以工作区根目录为基准，请在录制清单顶层设置 `"pathBase": "workspace"`。

## 0.3.0 · 候选版

- 新增 `mcstudio guide` 和只读 MCP 工具 `mcstudio_guide`，可按模块、工具和专题查询步骤、参数和示例。指定 `--modules` 的服务可用 `--guide` 开启受限指南。
- VFXStudio 与 WorldStudio 共用出图脚本。Node 侧 Playwright 缺失或浏览器启动失败时，自动尝试 Python Playwright。新增 `mcstudio doctor --check-browser` 和 JDK、Gradle 诊断。
- 统一 MCP 对字段错误给出可读提示和结构化信息。GameBridge 在连接实例前检查操作字段，BattleStudio 对 JSON 布场和重置错误提供示例。
- VFX 多片段清单可共用一个播放器。新增 `Telegraph.fromMinecraftYaw`，旧的 `sector` 接口和符号约定保持不变。
- 补充[创作和验收流程](docs/acceptance.md)以及[自定义方块离线声明](BlockStudio/docs/bridge.md)。独立安装方式见[工作区说明](docs/workspace.md)。

统一发行包更新到 0.3.0，各 Studio 独立发行包和数据格式保留各自的版本。升级后若旧 PNG 的像素反查提示渲染器已变更，请重新生成单帧及其元数据。当前只在 Windows 上确认运行。
