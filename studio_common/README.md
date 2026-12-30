# studio_common

[MC Studio](../README.md) 的内部共享包，随合集安装和发布。VFXStudio 与 WorldStudio 共用这里的项目格式、编辑器与运行工具，统一命令和 MCP 入口位于 [mcstudio](../mcstudio/)。

| 文件 | 职责 |
| --- | --- |
| [`combat_clock.py`](combat_clock.py) | 事件求值、施法归属、编译窗口与导出摘要校验 |
| [`evidence.py`](evidence.py) | 录制基准目录、相机尺寸、图片摘要与证据状态 |
| [`arena.py`](arena.py) | 场地变换、相机角、掩体锚点和放置修订 |
| [`neoforge.py`](neoforge.py) | Entity 与 Prop 的 Gradle 包装器、许可文件和构建模板 |
| [`offline.py`](../mcstudio/offline.py) | 统一层的离线命令声明、工具参数、示例与工作区输入 |
| [`atomic.py`](atomic.py) | 发布写好的文件和目录，处理 Windows 临时文件锁 |
| [`rig.py`](rig.py) | EntityStudio 与 PropStudio 共用的骨骼变换、插值和父子矩阵合成。EntityStudio 独立包通过 `tools/sync_standalone.py` 同步 |
| [`jdk.py`](jdk.py) | 查找 JDK 21，读取 `release` 确认版本 |
| [`java_names.py`](java_names.py) | 校验 Java 包名的各段和保留字 |
| `project.py`、`exchange.py` | 读取与校验 JSON、版本历史、文件摘要、依赖路径、离线打包 |
| `cli.py`、`mcp.py`、`options.py`、`handoff.py` | CLI、请求格式、MCP 工具描述、跨工具命令分派 |
| [`mcp_transport.py`](mcp_transport.py) | 统一入口与 VFXStudio、WorldStudio 的 MCP 消息收发、握手、工具列表和错误恢复 |
| `nbt.py` | VFXStudio 的 Photon 文件和 WorldStudio 的结构检查共用的 Java NBT 编解码 |
| [`tool_help.py`](tool_help.py) | 从 MCP 输入定义生成参数提示、示例和字段纠错建议 |
| [`browser.py`](browser.py) | 查找 Chromium 浏览器，保留各模块的路径配置 |
| `dispatch.cjs`、`capture.cjs`、`capture.py`、`capture-page.js` | Node.js 引擎、两种 Playwright 驱动和共享的渲染与像素测量逻辑 |
| `core.js`、`geometry.js`、`view.js`、`ui.js`、`base.css` | 数学、坐标投影、WebGL 和编辑控件 |
| [`tests/`](tests/) | 跨模块回归、交换格式、浏览器和 Java 消费端测试 |

## 共享代码评审

对照各调用方的输入、输出和失败处理，把需要一起维护的规则放进公共层。算法和业务模型留在各自的 Studio。分派层按命令加载适配器，模块间优先交换带版本的文件。

- **一次导出整套文件时**，用 [`staged_directory(output)`](project.py) 创建临时目录。调用方在 `with` 内写文件并完成校验，正常退出时才发布到目标目录。返回给用户的路径指向最终目录。[流光打包](../VFXStudio/paths.py)核对依赖摘要，[网格分片](../WorldStudio/partitions.py)重组并比对原始网格。
- **合并读写器前**，先核对类型、大小限制和独立安装方式。例如 [BlockStudio 的 NBT 读取器](../BlockStudio/blockstudio/nbt.py)支持直接读取大型字节数组，保留这条路径可以避免把体素数据展开成 Python 整数列表。

改动共享行为时，用[公共层测试](tests/)覆盖成功和失败路径，再运行[全套测试](../CONTRIBUTING.md)验证各调用方。涉及统一入口时，同时检查[独立命令与 MCP 路由](../tests/test_mcstudio.py)。

## 调用方保留的规则

- `publish_atomic` 默认替换目标。新建时传 `replace=False`。[EntityStudio](../EntityStudio/entitystudio/compiler.py) 在 [GameBridge](../GameBridge/gamebridge/client.py) 的六次重试后，还会每隔一秒重试一次，最多再试六次。
- `find_jdk21` 按 `JDK21_HOME`、调用方配置、`JAVA_HOME`、`PATH` 中的 `javac` 查找。[GameBridge](../GameBridge/gamebridge/launcher.py) 传入本机工具配置。[EntityStudio](../EntityStudio/entitystudio/toolchain.py) 先查自己的环境，找不到才尝试调用 GameBridge。
- `valid_package` 逐段校验。[VFXStudio](../VFXStudio/player.py) 要求 2 至 12 段、小写、总长不超过 100 个字符，并排除 Windows 设备名。[EntityStudio](../EntityStudio/entitystudio/runtime_export.py) 允许单段和大写字母，另有限制 `java.` 前缀和 `record` 等名称的规则。

## 独立安装

统一安装时直接使用 `studio_common`。单独带走 EntityStudio 或 GameBridge 时，模块内的 `_shared.py` 会从私有目录 `_standalone/` 加载所需文件。两个目录都由[同步脚本](../tools/sync_standalone.py)生成。只修改上面的公共实现，然后从仓库根目录运行以下命令。

```sh
python tools/sync_standalone.py
python tools/sync_standalone.py --check
python -m unittest studio_common.tests.test_shared_tools
```

CI 检查副本是否一致，并分别安装这两个模块，在仓库外验证 EntityStudio 的 Java 导出和 GameBridge 的计划检查。BattleStudio 的[计划解析器](../BattleStudio/battlestudio/_protocol/)仍由[原有脚本](../BattleStudio/tools/sync_protocol.py)维护。
