# 第三方组件与素材

GameBridge 的项目代码使用 [MIT](LICENSE)。下面的组件及用户另外取得的依赖保留各自的许可和声明。

运行所需的 Minecraft 客户端、NeoForge 与游戏资源由使用者在本地提供。仓库中的 `probe.ogg` 仅供诊断声音事件。其他 Studio 的源码见 [MC Studio 总览](../README.md)。联动示例使用的外部模组和存档需要单独准备。

仓库保留 Gradle 9.2.1 Wrapper 启动脚本、JAR 及其附带的 [LICENSE](gradle/wrapper/legal/LICENSE) 和 [NOTICE](gradle/wrapper/legal/NOTICE)。构建脚本使用 NeoForge ModDevGradle。Gradle 发行包的校验值位于 [wrapper 配置](gradle/wrapper/gradle-wrapper.properties)。仓库未打包 Minecraft、NeoForge 或其开发依赖。

Python 依赖和版本范围见 [pyproject.toml](pyproject.toml)。分发包含依赖的二进制包时，请逐项检查所使用版本随附的授权文件。
