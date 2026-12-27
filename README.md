# MC Studio

给 Minecraft Java 模组开发者和 Agent 的一套工具。一次安装即可使用六个模块，既能从一条命令切换工作，也能让 Agent 通过同一个 MCP 服务编排多个模块。

[Agent 接入](docs/agents.md) · [工作区和代码结构](docs/workspace.md) · [游戏集成](docs/integration.md) · [参与开发](CONTRIBUTING.md) · [MIT](LICENSE)

| 模块 | 统一命令 | 负责的工作 |
| --- | --- | --- |
| [BlockStudio](BlockStudio/README.md) | `mcstudio block` | 建筑、关卡、结构 NBT、路径和承重标记 |
| [EntityStudio](EntityStudio/README.md) | `mcstudio entity` | 模型、骨骼、动作、技能事件与挂点 |
| [VFXStudio](VFXStudio/README.md) | `mcstudio vfx` | 时间轴、拖尾、几何预警、Photon 工程和 Java 播放器 |
| [WorldStudio](WorldStudio/README.md) | `mcstudio world` | 地形、有限地图、选址、分区检查和实机回读对比 |
| [BattleStudio](BattleStudio/README.md) | `mcstudio battle` | 战斗场景、伤害判定、回放与批量回归 |
| [GameBridge](GameBridge/README.md) | `mcstudio bridge` | 实验计划、连接游戏、截图和区块采样 |

## 快速上手

准备 Python 3.11+ 和 Node.js 20+。在仓库根目录用虚拟环境安装。Windows PowerShell 用 `.\.venv\Scripts\Activate.ps1` 激活环境，macOS 和 Linux 用 `source .venv/bin/activate`。

```sh
python -m venv .venv
# 激活虚拟环境后继续
python -m pip install -e .
mcstudio list
mcstudio doctor
mcstudio demo work/crab
```

`demo` 创建一个新目录，使用仓库里的水晶螃蟹跑通三条离线流程。无需启动游戏，不会覆盖已有目录。可以用 `python -m mcstudio` 代替 `mcstudio`。

- 打开 [示例代码](mcstudio/demo.py) 对照 `work/crab/report.json`。EntityStudio 导出动作，VFXStudio 读取挂点与接触时刻，再与 BattleStudio 的 `TIDE-01` 对照。预警在第 16 tick，命中在第 24 tick。两套后端使用相同的六个特效 ID。
- 打开 `work/crab/out/site/plan.html` 查看 BlockStudio 场地、WorldStudio 放置结果和流光路径。参考地形只有方块类型，出生点立足与地基支撑保留为 `unknown`。
- GameBridge 与 BattleStudio 分别解析同一个 48 步实验计划。报告中的 `ok` 表示离线数据对得上。游戏表现、实际碰撞和性能还需要实机验证。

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

## 接入 Agent

在 MCP 客户端配置里填入 `mcstudio` 可执行文件和工程目录的绝对路径。只做特效与地形时，可以只加载两个模块。

```sh
mcstudio mcp --root work/reef --modules vfx world
```

省略 `--modules` 即加载全部六个模块。使用 `tools/list` 查询当前工具。`--name` 选择已有的 GameBridge 实验会话。启动 MCP 本身不会启动游戏。详见 [接入配置](docs/agents.md)。

## 不安装也能看预览

下载源码并解压，保留目录结构。在支持 WebGL 2 的浏览器里直接打开以下文件。两个编辑器都能离线使用，不用先启动游戏。

| 本地入口 | 可以马上做的事 |
| --- | --- |
| [VFXStudio/index.html](VFXStudio/index.html) | 播放 70 tick 的七轨演出，单独查看藤蔓，拖动冲击波的开始时间 |
| [VFXStudio/sockets.html](VFXStudio/sockets.html) | 观察信标的挂点与预警，在第 20 tick 对照命中事件 |
| [WorldStudio/index.html](WorldStudio/index.html) | 切换三维地形、高度图、噪声和剖面，对比环境光照 |
| [WorldStudio/plan.html](WorldStudio/plan.html) | 移动石台，检查地基位置和特效路径是否同步 |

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

打开 `work/check/index.html`。这份合成回读故意在通道的 `(7, 1, 8)` 放了一格水，报告应标记一处液体泄漏。石台、挂点、地图和回读数据都由 [示例脚本](examples/generate.py) 生成。

## 环境与范围

- Python 发行包包含六个模块和 [studio_common](studio_common/README.md)。源码包另有测试、示例生成器与游戏集成工程。PNG 自动导出额外使用 Playwright 和本机 Chromium 系浏览器，安装步骤见 [开发指南](CONTRIBUTING.md)。
- 网页播放 `vfx/1` 工程。Photon 原生特效由 CLI 或 MCP 编辑，最终效果在安装 Photon 的客户端中核验。
- 内置地形采用参考生成器。实机比对需要另行提供采样，缺失区块会保留为未知。
- 集成目标为 Minecraft Java 1.21.1、NeoForge 21.1.268、Java 21。游戏、已编译的 Mod、存档和私有工程不随源码分发。

[第三方组件说明](THIRD_PARTY_NOTICES.md) · [本地数据与问题报告](SECURITY.md)
