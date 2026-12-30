# BlockStudio

[返回 MC Studio](../README.md) · [统一 Agent 接入](../docs/agents.md)

已安装整套工具时，可在 MC Studio 根目录运行 `mcstudio block guide`。下文的单模块安装步骤可跳过，`.\.venv\Scripts\python` 可换成已激活环境里的 `python`。

> **本项目为 100% AI 产品。**

BlockStudio 是面向 AI Agent 的 Minecraft Java 版建筑与关卡工具。通过 Python、命令行或 MCP 搭建结构、检查地图，并导出可供 Mod 使用的原生结构 NBT。

## 主要功能

- **[程序化建造](docs/scene.md)**　用曲线、曲面、布尔运算和预制件搭建建筑，按组件调整造型和材质。
- **[预览与编辑](docs/API.md)**　离线查看 3D 场景，从截图像素反查方块坐标、组件和生成节点。
- **[Mod 资源](docs/bridge.md)**　读取本地 JAR 和资源包中的方块模型与贴图，导入旧版结构，分块导出大型建筑。
- **[关卡检查](docs/audit.md)**　查找悬空方块、断裂结构和净空不足的位置，对比机关触发前后的路线。
- **[混合寻路](docs/journey.md)**　在同一条路线上组合步行、乘船、潜水、倒置行走、气流飞行和轨道交通，用第一人称视角检查地标是否可见。
- **[关卡实走](docs/playtest.md)**　通过 GameBridge 测试纯步行、探索、视线、追逐和逃生，保存失败现场，在 3D 预览中定位卡点并比较改版前后的表现。
- **[掩体试验场](docs/arena.md)**　生成空场、石墙和留缝墙，预测激光截断位置，导出动态建墙补丁，用逐刻回读核对生效时间和阻挡方块。

## 快速上手

需要 Python 3.11 或更高版本。在 `BlockStudio/` 目录运行以下 Python 示例，搭一座带灯的石门。无需启动 Minecraft。

```python
from blockstudio import Scene

gate = Scene("demo:gate", (7, 6, 3))
for x in (0, 6):
    gate.box((x, 0, 0), (x, 4, 2), "minecraft:stone_bricks")
gate.box((0, 5, 0), (6, 5, 2), "minecraft:stone_bricks")
gate.block((3, 4, 1), "minecraft:lantern[hanging=true]")
gate.save("out/gate.json")
```

用命令行校验并导出这座石门。

```sh
python -m blockstudio validate out/gate.json
python -m blockstudio build out/gate.json -o out/gate
```

用浏览器打开 `out/gate/preview.html` 查看 3D 预览。结构文件位于 `out/gate/resources/data/demo/structure/gate.nbt`。

默认用色块检查造型。定稿时，命令行可通过 `--assets` 或 `--profile` 导入[本地材质](docs/bridge.md)，MCP 可传 `bake_textures=true` 烘焙贴图。缺少贴图的方块保留色块。

要让其他项目直接引用这份源码，请激活该项目的 Python 环境，再到 BlockStudio 根目录执行 `python -m pip install -e .`。

[API 手册](docs/API.md) · [示例](examples/) · [MIT 许可证](LICENSE) · [Gradle Wrapper 声明](bridge/gradle/wrapper/legal/NOTICE)
