# studio_common

[MC Studio](../README.md) 的内部共享包，随六个模块一起安装和发布。VFXStudio 与 WorldStudio 共用这里的项目格式、编辑器与运行工具，统一命令和 MCP 入口位于 [mcstudio](../mcstudio/)。

| 文件 | 职责 |
| --- | --- |
| `project.py`、`exchange.py` | 读取与校验 JSON、版本历史、文件摘要、依赖路径、离线打包 |
| `cli.py`、`mcp.py`、`options.py`、`handoff.py` | CLI、请求格式、MCP 工具描述、跨工具命令分派 |
| `nbt.py` | Photon 与建筑结构共用的 Java NBT 编解码，保留带类型的数值和数组 |
| `dispatch.cjs`、`capture.cjs` | Node.js 引擎调用、可选的浏览器渲染 |
| `core.js`、`geometry.js`、`view.js`、`ui.js`、`base.css` | 数学、坐标投影、WebGL 和编辑控件 |
| `tests/` | 双工具回归、交换格式、浏览器和 Java 消费端测试 |

算法与业务模型放在所属工具里。分派层按命令加载对应的适配器，浏览器共享资源通过相对路径加载。

模块间优先交换带版本的文件。共享代码修改后请运行[全套测试](../CONTRIBUTING.md)。
