# MC Studio 版本记录

## 0.3.0 · 候选版

- 新增 `mcstudio guide` 和只读 MCP 工具 `mcstudio_guide`，可按模块、工具和专题查询步骤、参数和示例。指定 `--modules` 的服务可用 `--guide` 开启受限指南。
- VFXStudio 与 WorldStudio 共用出图脚本。Node 侧 Playwright 缺失或浏览器启动失败时，自动尝试 Python Playwright。新增 `mcstudio doctor --check-browser` 和 JDK、Gradle 诊断。
- 统一 MCP 对字段错误给出可读提示和结构化信息。GameBridge 在连接实例前检查操作字段，BattleStudio 对 JSON 布场和重置错误提供示例。
- VFX 多片段清单可共用一个播放器。新增 `Telegraph.fromMinecraftYaw`，旧的 `sector` 接口和符号约定保持不变。
- 补充[创作和验收流程](docs/acceptance.md)以及[自定义方块离线声明](BlockStudio/docs/bridge.md)。独立安装方式见[工作区说明](docs/workspace.md)。

统一发行包更新到 0.3.0，各 Studio 独立发行包和数据格式保留各自的版本。升级后若旧 PNG 的像素反查提示渲染器已变更，请重新生成单帧及其元数据。当前只在 Windows 上确认运行。
