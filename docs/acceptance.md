# 从创作到验收

[返回总览](../README.md) · [Agent 接入](agents.md) · [离线示例](examples.md) · [游戏集成](integration.md)

## 先做一次离线交付

在安装目录之外用新目录运行下面的命令。前三条检查本地环境和输入格式，最后一条生成水晶螃蟹示例。浏览器诊断会在本地画一帧，不启动游戏。

```sh
mcstudio doctor --check-browser
mcstudio guide entity_check
mcstudio guide fixtures
mcstudio demo work/crab
```

打开 `work/crab/report.json`，确认 `mode` 为 `offline`，`combat`、`arena`、`experiment` 分别通过。记录预警和命中的 tick，保留原始工程、报告和 `out/site/plan.html`。若只做一个模块，可用 `mcstudio guide 模块名` 查看对应工具。

## 做一座带技能预警的观测台

1. **选址和分组**。在 WorldStudio 固定种子和采样区域，保存地形预览与选址结果。在 BlockStudio 把基座、穹顶和星环分别建成 `Scene.group(...)`，给需要单独修改的节点设置稳定的 `uid`。记录入口、战斗中心和玩家退路。
2. **检查建筑**。用 `--strict` 校验方块状态。自定义方块还没打包时，按[离线声明示例](../BlockStudio/docs/bridge.md)提供 `--catalog custom.json`。用 [integrity](../BlockStudio/docs/audit.md) 找意外浮空的组件。六面连通只说明方块相接，另用 [routes](../BlockStudio/docs/level.md) 验证玩家能从入口走到目标，检查实际路径和净空。
3. **核对动作**。先运行 `mcstudio --root work/crab entity validate crystal_crab --strict`。修改自己的实体后，用对应的 ID 检查骨骼、穿地和共面问题。从玩家视角检查前摇，在命中刻核对武器、挂点和判定区。
4. **对齐技能**。把预警、命中和余波的 tick 写进同一份时间表。用 `storyboard` 看连续动作，固定相机和时间做前后对比。像素反查用单帧原图及同名 JSON。多个技能按 [VFX 播放器示例](../VFXStudio/README.md)共用一个播放器，核对导出目录中的 `player.json`、`README.md` 和片段列表。
5. **编写回归**。先用 `mcstudio --root work/crab battle check` 离线检查套件。JSON 套件通过 `fixtures` 复用布场步骤，在每例的 `expect` 中明写命中时刻、伤害或最终状态。每例自动重置，YAML 实验计划另按其显式步骤执行。
6. **实机验收**。编译宿主 Mod 后，在专用测试存档中先查 `lab_status`，核对维度和原点。放置结构后回读关键方块，跑战斗断言，在预警、命中和结束时分别用 `lab_photo` 留图。记录游戏和加载器版本、执行结果与 `file` 路径。未接游戏时把实机项标为待验。

## 坐标和单位速查

| 数据 | 约定 |
| --- | --- |
| 时间 | 正常速度每秒 20 个模拟 tick。服务器事件、客户端帧、墙钟秒数分别记录，变速时按事件 tick 核对 |
| [实体挂点](../EntityStudio/entitystudio/handoff.md) | 实体脚底中心为原点，局部 +Y 朝上、+Z 朝前。1 格等于 16 模型像素，`modelPx` 用像素，`pos` 用格 |
| 特效预警 | 距离用格，角度用度。0° 朝 +Z，实体 +90° 朝 −X。调用 `Telegraph.sector` 时传 `Telegraph.fromMinecraftYaw(entity.getYRot())` 或 `-entity.getYRot()`，只转换一次 |
| GameBridge | 实验场的 `block.pos` 是相对 `status.origin` 的整数三元组。`teleport.pos`、`dimension.pos`、`survey.pos`、`input.worldPos` 使用世界坐标。用 `mcstudio guide block_query` 核对 |
| 地形与图像 | 世界种子用十进制字符串保留完整精度。像素位置从原图左上角量起，裁切、缩放或重新渲染后重新取点 |
