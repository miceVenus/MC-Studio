# 参与开发

在仓库根目录使用 Python 3.11+ 和 Node.js 20+。在虚拟环境中运行 `python -m pip install -e .`，八个模块共享同一个 Python 环境。构建 wheel 时需要 setuptools 77.0.3 或更高版本。

## 验证修改

首次在开发环境中运行 `python -m pip install ruff==0.17.8`，使用与 CI 相同的检查版本。以下命令都从仓库根目录运行。

```sh
python -m ruff check .
python tools/sync_standalone.py --check
python tools/test.py -v
python BattleStudio/tools/sync_protocol.py --check
python tools/check_source.py
```

[测试入口](tools/test.py) 分进程运行各模块原有的单元测试、公共层测试和统一入口测试。只测入口可运行 `python -m unittest discover -s tests -v`。默认不连接游戏。通过 `JDK21_HOME`、`JAVA_HOME` 或 `PATH` 提供 JDK 21 后，会编译 Java 片段读取器并验证预警开关对照。设置 `STUDIO_TEST_BROWSER=1` 可开启 EntityStudio 的本地无头浏览器测试。BlockStudio 的实机测试仅在指定独立实验会话时运行。

[源码检查](tools/check_source.py) 在 Git 仓库中核对暂存区内的许可证、文档链接、二进制文件摘要和本机路径。请先暂存准备提交的文件。直接下载的源码 ZIP 不含 Git 索引，可跳过此项。

运行 `mcstudio doctor` 可检查 Python 依赖、Node 来源、两套 Playwright、JDK 21 和 Gradle Wrapper。可选依赖缺失时会给出建议。`mcstudio doctor --check-browser` 还会在本地实际渲染一帧，截图失败时返回非零退出码。

VFX 和 World 的 PNG、分镜、像素探测和比较共用页面脚本。默认 `MCSTUDIO_CAPTURE=auto`，找不到 Node 侧 Playwright 或无法启动浏览器时尝试 Python 驱动。场景和绘制错误直接返回。设置 `python` 或 `node` 可单独验证一种驱动。可用 `MCSTUDIO_BROWSER` 指向浏览器可执行文件，BlockStudio 和 EntityStudio 优先使用各自的 `BLOCKSTUDIO_BROWSER` 和 `ENTITYSTUDIO_BROWSER`。

运行 JavaScript 编辑器回归需要 Node.js 版 Playwright。在源码根目录安装开发依赖。Windows 上若已安装 Edge 或 Chrome，可先使用已有浏览器。其他环境可安装 Playwright 配套的 Chromium。

```sh
npm install
npx playwright install chromium
npm test
```

测试从本地文件打开四个页面，阻止页面的 HTTP 请求。它覆盖播放、时间轴、撤销、挂点、地形、路径、环境、不同窗口宽度与文件导出。使用安装版 CLI 时，可将 `NODE_PATH` 指向安装了 Playwright 的 `node_modules` 目录。

## 目录约定

- 业务代码放入对应的 Studio。统一入口只处理模块路由和工作区。修改 [公共层](studio_common/README.md) 后运行整套测试。CLI、MCP 和 Python 的同名动作应保持行为一致。
- 修改 `studio_common` 下的 `atomic.py`、`jdk.py` 或 `java_names.py` 后，运行 `python tools/sync_standalone.py` 更新独立包，连同生成的 `_standalone/` 文件一起提交。
- `examples/` 存放可读的原创输入或生成脚本。浏览器中的两份接口样例由 `python -m examples.generate work/new-demo --refresh` 重建。命令会更新仓库中的两个 `*-fixture.js` 文件，提交前核对差异。
- 个人工程放到 `work/`，本地工具和私有配置放到 `.local/`。不要提交游戏分发包、JAR、原版素材、存档、抓取的会话、截图、用户目录和访问凭据。二进制输入用代码生成测试替身。
- 文件格式带有版本。改变结构、坐标空间、时间单位或未知值处理时，请补充兼容性说明、最小样例和回归测试。

## 发布前

1. 检查 `git status --short` 与 `git diff --cached --check`。确认版本、许可、外部依赖和 README 一致。
2. 从干净检出运行测试及 [快速上手](README.md)。需要验证游戏集成时，按 [集成说明](docs/integration.md) 在隔离环境中单独构建。
3. 用 `python -m pip wheel --no-deps . -w dist` 构建本地 wheel。将 wheel 安装到新的虚拟环境，从仓库外运行 `mcstudio doctor`、`mcstudio demo crab` 和 `python -m unittest discover -s /path/to/MC-Studio/tests -v`。
4. 发布源码使用已审查的 Git 树生成归档。请勿打包整个开发目录。

提交修改时附上复现命令和预期结果。若更改了游戏行为，请区分本地合成验证和实际游戏验证。
