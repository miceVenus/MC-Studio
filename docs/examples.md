# 离线示例

[快速上手](../README.md#快速上手) · [工作区和代码结构](workspace.md) · [Agent 接入](agents.md)

从仓库根目录运行示例。初始化和导出时，请选择尚未使用的目标路径。

## 开始自己的工程

```sh
mcstudio init work/reef
mcstudio --root work/reef entity validate crystal_crab --strict
mcstudio --root work/reef battle check
mcstudio --root work/reef bridge check GameBridge/examples/expedition.yaml
mcstudio --root work/reef block guide
mcstudio --root work/reef vfx init VFXStudio/bloom.json --preset garden
mcstudio --root work/reef world init WorldStudio/sky.json --preset sky --seed 771
```

`init` 复制可修改的样例。`--root` 放在模块名前，模块接收的相对路径都从该目录解析。单个模块的原命令也保留，例如 `entitystudio`、`worldstudio` 和 `gamebridge`。安装 wheel 后建议先创建工作区再执行依赖示例的命令。

## 不安装也能看预览

下载源码并解压，保留目录结构。在支持 WebGL 2 的浏览器里直接打开以下文件。两个编辑器都能离线使用，不用先启动游戏。

| 本地入口 | 可以马上做的事 |
| --- | --- |
| [VFXStudio/index.html](../VFXStudio/index.html) | 播放 70 tick 的七轨演出，单独查看藤蔓，拖动冲击波的开始时间 |
| [VFXStudio/sockets.html](../VFXStudio/sockets.html) | 观察信标的挂点与预警，在第 20 tick 对照命中事件 |
| [WorldStudio/index.html](../WorldStudio/index.html) | 切换三维地形、高度图、噪声和剖面，对比环境光照 |
| [WorldStudio/plan.html](../WorldStudio/plan.html) | 移动石台，检查地基位置和特效路径是否同步 |

## 特效与地形示例

这两个编辑器的基础命令可从仓库根目录用 Python 标准库和 Node.js 运行。每个 `preview` 都会生成可独立打开的 HTML。

```sh
python -m VFXStudio init work/bloom.json --preset garden
python -m VFXStudio inspect work/bloom.json --tick 45
python -m VFXStudio preview work/bloom.json -o work/bloom.html

python -m WorldStudio init work/islands.json --preset sky --seed 771
python -m WorldStudio survey work/islands.json --count 4 -o work/survey.json
python -m WorldStudio preview work/islands.json -o work/islands.html
```

默认保留已有文件。重复演练时换一个输出路径。运行 `python -m VFXStudio guide` 或 `python -m WorldStudio guide` 查看命令与预设。

## 一次跨工具演练

```sh
python -m examples.generate work/demo
python -m WorldStudio site work/demo/site/placement.json
python -m VFXStudio streams work/demo/flow.json -o work/lines
python -m WorldStudio diff work/demo/sample.json --design work/demo/designs.json -o work/check
```

打开 `work/check/index.html`。这份合成回读故意在通道的 `(7, 1, 8)` 放了一格水，报告应标记一处液体泄漏。石台、挂点、地图和回读数据都由 [示例脚本](../examples/generate.py) 生成。

## 环境与范围

- Python 发行包包含八个模块和 [studio_common](../studio_common/README.md)。源码包另有测试、示例生成器与游戏集成工程。PNG 自动导出额外使用 Playwright 和本机 Chromium 系浏览器，安装步骤见 [开发指南](../CONTRIBUTING.md)。
- 网页播放 `vfx/1` 工程。Photon 原生特效由 CLI 或 MCP 编辑，最终效果在安装 Photon 的客户端中核验。
- 内置地形采用参考生成器。实机比对需要另行提供采样，缺失区块会保留为未知。
- 集成目标为 Minecraft Java 1.21.1、NeoForge 21.1.268、Java 21。游戏、已编译的 Mod、存档和私有工程不随源码分发。
