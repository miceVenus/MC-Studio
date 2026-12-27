# 第三方组件与素材

本仓库的 [MIT 许可](LICENSE) 覆盖本项目编写的源码、示例和文档。运行环境和外部项目由使用者另行安装，遵循各自的许可。

| 可选集成 | 用途 | 仓库提供的内容 |
| --- | --- | --- |
| Node.js 与 Playwright | 命令行运算、浏览器测试和 PNG 导出 | 调用脚本、开发依赖声明 |
| Minecraft Java、NeoForge、JDK、Gradle | 播放器、地形列采样、世界回读 | Java 源码模板、探针、构建配置 |
| Photon 与 LDLib | 原生粒子运行时 | NBT 工程的读写和编译代码 |
| Pillow、PyYAML、Playwright 和 imageio-ffmpeg | 图像、实验计划、浏览器与录制 | Python 依赖声明和调用代码 |

合并时保留了 [BlockStudio](BlockStudio/LICENSE)、[EntityStudio](EntityStudio/LICENSE)、[BattleStudio](BattleStudio/LICENSE) 和 [GameBridge](GameBridge/LICENSE) 的 MIT 声明。各模块的说明见 [实体素材](EntityStudio/THIRD_PARTY_NOTICES.md)、[战斗样例及协议](BattleStudio/THIRD_PARTY_NOTICES.md) 和 [实验桥接](GameBridge/THIRD_PARTY_NOTICES.md)。

源码包含三个 Gradle Wrapper 及其 LICENSE、NOTICE，分别位于 [BlockStudio](BlockStudio/bridge/gradle/wrapper/legal/)、[EntityStudio](EntityStudio/runtime/gradle/wrapper/legal/) 和 [GameBridge](GameBridge/gradle/wrapper/legal/)。随 wheel 提供的 EntityStudio 运行时模板也保留这些声明。另含两份测试结构 NBT 与 GameBridge 诊断音效 `probe.ogg`。已核对的二进制文件见[发布检查清单](tools/check_source.py)。

发行包不含 Minecraft 客户端、反编译游戏源码、原版资源、已编译的游戏模组、游戏存档、实机采样或测试会话。材质名称、方块 ID 和包名用于识别兼容接口。

用户导入的工程、材质、截图与生成物可能受其他条款约束。分发包含本项目代码的 Java 播放器或 HTML 编辑器时，请保留 MIT 版权和许可声明。

本项目由社区独立开发，与 Mojang 或 Microsoft 无隶属关系。
