# MC Studio

**[当前版本 0.4.0](CHANGELOG.md)** · **本项目含 AI 量为 100%。**

> **目前仅确认 MC Studio 在 Windows 上可正常使用。** Linux、macOS 等其他平台的兼容性仍待验证。

MC Studio 是一套面向 AI Agent 的 Minecraft Java 版模组开发工具。Agent 用代码和结构化文本描述模型、建筑、特效与战斗规则，运行命令生成预览，再根据校验报告修改源文件。八个模块共用一个工作区、一条 `mcstudio` 命令和一个 MCP 服务。

| 模块 | 统一命令 | 负责的工作 |
| --- | --- | --- |
| [BlockStudio](BlockStudio/README.md) | `mcstudio block` | 建筑、关卡、结构 NBT、路径和承重标记 |
| [PropStudio](PropStudio/README.md) | `mcstudio prop` | 材质族、自定义方块、交互家具、短动画与 NeoForge 导出 |
| [EntityStudio](EntityStudio/README.md) | `mcstudio entity` | 模型、骨骼、动作、技能事件与挂点 |
| [VFXStudio](VFXStudio/README.md) | `mcstudio vfx` | 时间轴、拖尾、几何预警、Photon 工程和 Java 播放器 |
| [WorldStudio](WorldStudio/README.md) | `mcstudio world` | 地形、有限地图、选址、分区检查和实机回读对比 |
| [BattleStudio](BattleStudio/README.md) | `mcstudio battle` | 战斗场景、伤害判定、回放与批量回归 |
| [GameBridge](GameBridge/README.md) | `mcstudio bridge` | 实验计划、连接游戏、截图和区块采样 |
| [MusicStudio](MusicStudio/README.md) | `mcstudio music` | muser 原生工程、混音分析、A/B 试听和 Minecraft 音频资源导出 |

## 快速上手

准备 Python 3.11+。VFX 和 World 的命令行引擎优先使用系统 Node.js 20+，也能使用 Python Playwright 安装包附带的 Node。在仓库根目录运行 `python -m venv .venv`。Windows PowerShell 用 `.\.venv\Scripts\Activate.ps1` 激活环境，macOS 和 Linux 用 `source .venv/bin/activate`。

```sh
python -m pip install -e .
mcstudio --version
mcstudio doctor
mcstudio guide
mcstudio guide combat
mcstudio demo work/crab
```

从 0.3.0 升级时，重新运行 `python -m pip install -e .` 生成 `propstudio` 和 `musicstudio` 命令。`mcstudio --version` 应返回 `mcstudio 0.4.0`。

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

最后一条命令启动供 Agent 连接的 MCP 服务。省略 `--modules` 可加载八个模块、共享战斗时间轴和指南。显式选择模块时，把 `combat` 加入列表可启用时间轴，追加 `--guide` 可查询已启用工具的参数与示例。实机验证需另行准备 Minecraft Java 1.21.1、NeoForge 21.1.268 和 Java 21。

用 `mcstudio guide drawer` 查看交互抽屉的建模和修改步骤。用 `mcstudio guide linked` 查看弹幕、光束和动态掩体如何共用一个时钟。更多离线联调示例见 [Agent 调用指南](docs/agents.md)。

用 `mcstudio guide music` 查看编曲工作流。用 `mcstudio --root work/reef music new cue` 创建试音工程。新建和检查引用可离线完成。渲染需要单独安装 [muser](MusicStudio/README.md)，可用 `mcstudio music doctor` 检查。

已有 WEB-Atlas 导出目录时，用 `mcstudio --root work/reef assets import --from exports/observatory --catalog registries/blocks.json` 预检。默认只读，确认后只新增文件。用 `mcstudio --root work/reef assets status` 离线查看素材来源和本地改动。详见[素材导入与冲突处理](docs/assets.md)。

[离线示例](docs/examples.md) · [Agent 接入](docs/agents.md) · [工作区与架构](docs/workspace.md) · [游戏集成](docs/integration.md) · [参与开发](CONTRIBUTING.md)

[版本记录](CHANGELOG.md) · [MIT 许可](LICENSE) · [第三方组件](THIRD_PARTY_NOTICES.md) · [本地数据与问题报告](SECURITY.md)
