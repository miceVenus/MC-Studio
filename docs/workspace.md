# 工作区和代码结构

[总览](../README.md) · [Agent 接入](agents.md) · [游戏集成](integration.md)

## 一个仓库，八个模块

MC Studio 使用普通 Git 目录，克隆一次即可取得全部源码。仓库根目录的 [pyproject.toml](../pyproject.toml) 管理 Python 发行包与九个命令入口。[mcstudio](../mcstudio/) 负责找到模块、选择工作区和分派请求。[studio_common](../studio_common/README.md) 保留通用的文档、预览和交换逻辑。算法和具体操作由各模块实现。

| 原命令 | 统一子命令 | 工作区数据 |
| --- | --- | --- |
| `blockstudio` | `block` | `scenes/命名空间/场景.json` |
| `propstudio` | `prop` | [自定义方块与陈设](../PropStudio/README.md) `PropStudio/props/` |
| `entitystudio` | `entity` | `EntityStudio/entities/` 和 `EntityStudio/inbox/` |
| `vfxstudio` | `vfx` | 建议放在 `VFXStudio/`，可显式指定文件 |
| `worldstudio` | `world` | 建议放在 `WorldStudio/`，可显式指定文件 |
| `battlestudio` | `battle` | `BattleStudio/scenarios/` |
| `gamebridge` | `bridge` | `GameBridge/examples/` 与 `GameBridge/.local/` |
| `musicstudio` | `music` | [配乐](../MusicStudio/README.md)使用 `MusicStudio/<id>.muser.json` 或工程相对路径，默认输出到 `out/music/` |

`mcstudio init 目录` 创建含示例的工作区。`mcstudio demo 目录` 额外生成场地、绑定、运行时资源和验证结果。两条命令各自使用新的目录。`mcstudio --root 目录 子命令` 切换模块的工作目录。`mcstudio mcp --root 目录` 对应一个工程，切换工程时重启服务。工程内的文件仍使用各模块原有格式。

省略 `--root` 时，源码版沿用原模块的默认目录和环境变量。安装 wheel 后，从工作区根目录执行命令，或显式使用 `--root`。构建 GameBridge、BlockStudio 探针和 EntityStudio 的开发 Mod 需要完整的源码及 Gradle 工程。请在源码根目录构建，普通数据工作区只存项目输入和结果。要给自有 Mod 导出代码时，可在数据工作区直接使用 `entity export-runtime` 或 `vfx player`。

## 素材导入

[工作区导入器](assets.md)属于统一命令。来源适配器只负责读取清单，原生文档交给对应 Studio 校验。工作区在 `.mcstudio/imports/` 保存导入记录，三个编辑器继续使用原有的 JSON 格式和路径。

## 单独运行模块

BlockStudio、EntityStudio、BattleStudio 和 GameBridge 各有独立的 `pyproject.toml`。在新的虚拟环境中，按需执行 `python -m pip install ./EntityStudio` 等命令。单独安装与统一安装提供同名的 Python 包和命令，请使用不同的虚拟环境。

独立版 EntityStudio 自带 Java 导出模板。通过 `ENTITYSTUDIO_HOME` 指定含 `entities/` 的工作目录。独立版 GameBridge 可通过 `GAMEBRIDGE_HOME` 指定运行目录。BattleStudio 可用 `BATTLESTUDIO_HOME` 指定含 `scenarios/` 的目录。各模块可分别进行离线检查，实机联调仍需要对应的游戏环境。

VFXStudio 和 WorldStudio 可以分别从源码根目录运行 `python -m VFXStudio` 或 `python -m WorldStudio`。单独分发源码时保留同级的 `studio_common/`、根目录的 `pyproject.toml` 和 `LICENSE`。合并仓里的工具共享方式见[公共层说明](../studio_common/README.md)。

## 水晶螃蟹示例

运行 `mcstudio demo work/crab` 后，从 [示例脚本](../mcstudio/demo.py) 可追踪以下文件的来历。

| 相对于 `work/crab` 的路径 | 用途 |
| --- | --- |
| `report.json` | 三组离线检查结果及证据类型 |
| `out/handoff/interface.zip`、`out/link.json` | 比对动作修订号、预警与命中时间 |
| `VFXStudio/reef.json`、`out/reef/manifest.json` | 原生 Photon 配方和构建清单 |
| `out/kit/runtime.json`、`out/kit/clips/` | 绑定和 VFX1 片段 |
| `scenes/demo/arena.json`、`out/arena/` | 可编辑的场景与发布的结构包 |
| `WorldStudio/terrain.json`、`WorldStudio/site.json` | 参考地形与选址输入 |
| `out/site/plan.html`、`out/site/report.json` | 选址预览和未确认的碰撞条件 |
| `VFXStudio/ring.json`、`out/flow/streams.json` | 引用场地的路径特效及运行时清单 |

`report.json` 的 `ok` 只表示交换和交叉检查成功。`placementVerdict` 根据证据单独给出。场地回读与攻击预警的实机可见性需要游戏实例。

## 维护

- [根目录 CI](../.github/workflows/ci.yml) 运行跨模块测试、校验 Git 清单和测试安装包。各目录保留原有的使用说明。进入模块目录后，按该模块文档运行局部命令。
- BattleStudio 保留独立运行时所需的 GameBridge 计划解析副本。修改协议后使用 `python BattleStudio/tools/sync_protocol.py --check` 检查是否一致。
- 根包版本记录在 [studio_common](../studio_common/__init__.py) 中。Gradle 构件和数据协议保留各自的版本号。

### 首次合入的来源

VFXStudio、WorldStudio 和公共层来自 MC Studio 0.1.0。其余模块从以下 Git 快照导入，原仓库的提交历史留在原处。

| 模块 | 基线提交 |
| --- | --- |
| BlockStudio | `6d335fd99c9e789c5868eef3c26b06db0023e577` |
| EntityStudio | `ae8b8579c5c91a44599980178d37eb3259a9cef8` |
| BattleStudio | `eb7b9d8c6a9422b869e6aecefd1cd838f0b043a1` |
| GameBridge | `628abd5c0d7d203b14330c2c8353b5a81354e29f` |
