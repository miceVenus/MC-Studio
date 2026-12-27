# 第三方组件与素材

EntityStudio 的项目代码使用 [MIT](LICENSE)。下面的组件及用户另外取得的依赖保留各自的许可和声明。

示例包括[水晶螃蟹](entities/crystal_crab.json)及[翠羽疾行龙生成脚本](examples/plume_runner.py)。导出的 Java 运行时附带 `src/main/resources/META-INF/LICENSE-EntityStudio.txt`，合并到宿主工程时请一并保留。用户导入的模型、音频、贴图及其他 Mod 素材不在本项目授权范围内。Playwright 使用的浏览器、FFmpeg 和游戏文件需要在本地准备。

仓库保留 Gradle 9.2.1 Wrapper 启动脚本、JAR 及其附带的 [LICENSE](runtime/gradle/wrapper/legal/LICENSE) 和 [NOTICE](runtime/gradle/wrapper/legal/NOTICE)。构建脚本使用 NeoForge ModDevGradle。Gradle 发行包的校验值位于 [wrapper 配置](runtime/gradle/wrapper/gradle-wrapper.properties)。仓库未打包 Minecraft、NeoForge 或其开发依赖。

Python 依赖和版本范围见 [pyproject.toml](pyproject.toml)。分发包含依赖的二进制包时，请逐项检查所使用版本随附的授权文件。
