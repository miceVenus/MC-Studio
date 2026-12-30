# MC Studio

**本项目含 AI 量为 100%。**

> **目前仅确认 MC Studio 在 Windows 上可正常使用。** Linux、macOS 等其他平台的兼容性仍待验证。

MC Studio 是一套面向 Minecraft Java 版模组开发者和 AI Agent 的工具。用同一个工作区制作自定义方块、设计建筑、地形和实体，把动作与特效对齐，再用战斗场景检查命中时机。七个模块共用 `mcstudio` 命令和一个 MCP 服务。

| 模块 | 统一命令 | 负责的工作 |
| --- | --- | --- |
| [BlockStudio](BlockStudio/README.md) | `mcstudio block` | 建筑、关卡、结构 NBT、路径和承重标记 |
| [PropStudio](PropStudio/README.md) | `mcstudio prop` | 材质族、自定义方块、交互家具、短动画与 NeoForge 导出 |
| [EntityStudio](EntityStudio/README.md) | `mcstudio entity` | 模型、骨骼、动作、技能事件与挂点 |
| [VFXStudio](VFXStudio/README.md) | `mcstudio vfx` | 时间轴、拖尾、几何预警、Photon 工程和 Java 播放器 |
| [WorldStudio](WorldStudio/README.md) | `mcstudio world` | 地形、有限地图、选址、分区检查和实机回读对比 |
| [BattleStudio](BattleStudio/README.md) | `mcstudio battle` | 战斗场景、伤害判定、回放与批量回归 |
| [GameBridge](GameBridge/README.md) | `mcstudio bridge` | 实验计划、连接游戏、截图和区块采样 |

## 快速上手

准备 Python 3.11+。VFX 和 World 的命令行引擎优先使用系统 Node.js 20+，也能使用 Python Playwright 安装包附带的 Node。在仓库根目录运行 `python -m venv .venv`。Windows PowerShell 用 `.\.venv\Scripts\Activate.ps1` 激活环境，macOS 和 Linux 用 `source .venv/bin/activate`。

```sh
python -m pip install -e .
mcstudio doctor
mcstudio guide
mcstudio guide combat
mcstudio demo work/crab
```

水晶螃蟹示例可以离线运行。打开 `work/crab/report.json`，查看第 16 tick 的攻击预警和第 24 tick 的命中是否对齐。打开 `work/crab/out/site/plan.html`，查看场地、地形和流光路径。再次运行时请换一个新目录。

用 [战斗时间轴与组件](docs/combat.md) 把动作、特效与判定绑定到共享事件。运行 `mcstudio --root work/crab combat sample examples/combat/refraction.json --around fire --output out/refraction` 可查看开火前后同机位的离线示意图和逐帧 JSON。

只想看看编辑器，可以直接用支持 WebGL 2 的浏览器打开源码中的 [特效时间轴](VFXStudio/index.html) 或 [地形预览](WorldStudio/index.html)。

用 `mcstudio doctor --check-browser` 试画一帧，查看实际驱动和浏览器版本。VFX 和 World 可自动回退到 Python Playwright，常规截图无需额外安装 npm 包。首次运行可使用本机 Edge、Chrome 或执行 `python -m playwright install chromium`。

从[创作到验收](docs/acceptance.md)了解常用流程。用 `mcstudio guide catalog` 查看尚未编译的自定义方块声明，`mcstudio guide player` 查看多技能共享播放器，`mcstudio guide entity_check` 查看具体参数。

## 开始自己的工程

```sh
mcstudio init work/reef
mcstudio --root work/reef entity validate crystal_crab --strict
mcstudio mcp --root work/reef --modules entity vfx battle
```

最后一条命令启动供 Agent 连接的 MCP 服务。省略 `--modules` 可加载全部七个模块。实机验证需另行准备 Minecraft Java 1.21.1、NeoForge 21.1.268 和 Java 21。

已有 WEB-Atlas 导出目录时，用 `mcstudio --root work/reef assets import --from exports/observatory --catalog registries/blocks.json` 预检。默认只读，确认后只新增文件。用 `mcstudio --root work/reef assets status` 离线查看素材来源和本地改动。详见[素材导入与冲突处理](docs/assets.md)。

[离线示例](docs/examples.md) · [Agent 接入](docs/agents.md) · [工作区与架构](docs/workspace.md) · [游戏集成](docs/integration.md) · [参与开发](CONTRIBUTING.md)

[版本记录](CHANGELOG.md) · [MIT 许可](LICENSE) · [第三方组件](THIRD_PARTY_NOTICES.md) · [本地数据与问题报告](SECURITY.md)
