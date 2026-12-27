# 可选游戏集成

[总览](../README.md) · [VFXStudio](../VFXStudio/README.md) · [WorldStudio](../WorldStudio/README.md)

七个 Gradle 工程分别按需构建。目标环境为 Java 21、Minecraft Java 1.21.1、NeoForge 21.1.268。使用 Gradle 9.2.1 验证过。首次构建需要外部开发依赖，缓存完整后可添加 `--offline`。示例在仓库根目录运行，命令中的 JAR 和目录参数请换成本机绝对路径。

## 用同一份水晶螃蟹验证构建

先完成 [Python 安装](../README.md)，在源码根目录运行下列命令。可将 `gradle` 替换为 `./GameBridge/gradlew`，Windows 下使用 `.\\GameBridge\\gradlew.bat`。EntityStudio 使用当前 Python 环境，可通过 `ENTITYSTUDIO_PYTHON` 指定解释器。

```sh
mcstudio demo work/crab
gradle -p BlockStudio/bridge build
gradle -p GameBridge build
gradle -p EntityStudio/runtime build checkRigPose
gradle -p WorldStudio/lab build
gradle -p VFXStudio/environment build -PflowPack=../../work/crab/out/flow
gradle -p VFXStudio/runtime build benchJar -PentityJar=../../EntityStudio/runtime/build/libs/entitystudio-0.1.0.jar -PphotonDir=/path/mods -PreefPack=../../work/crab/out/kit -PphotonAssets=../../work/crab/out/reef/assets
gradle -p VFXStudio/qa/visibility build -PentityJar=../../../EntityStudio/runtime/build/libs/entitystudio-0.1.0.jar -PphotonDir=/path/mods
```

`-P` 指定的相对文件路径从相应 Gradle 工程解析。`/path/mods` 指向本机的 Photon、LDLib2 与 KilaGraph 依赖。构建过程不启动游戏。进一步操作见 [BlockStudio 探针](../BlockStudio/docs/bridge.md)、[EntityStudio](../EntityStudio/README.md)、[GameBridge](../GameBridge/README.md) 和 [BattleStudio](../BattleStudio/README.md)。

## 选择 VFX 接入方式

- 只需时间轴和几何预警时，按 [播放器示例](../VFXStudio/README.md) 导出 Java 源码。`player` 适合嵌入自己的 Mod。
- 对接 EntityStudio 的服务器动作与挂点时，使用 [双后端运行时](../VFXStudio/runtime/)。它消费 `pack` 生成的绑定与片段。运行时会核对实际实体的 ID、修订号、信号和挂点。合成信标只用于离线协议验证，进游戏时请使用真实实体导出的接口包和相匹配的 EntityStudio 运行库。
- 需要绑定到建筑路径的特效时，使用 [环境流光](../VFXStudio/environment/)。它读 `streams.json` 及其引用的 `lines/`，根据维度和激活方块决定是否绘制。

```sh
python -m VFXStudio photon_build examples/reef.json -o work/reef
python -m VFXStudio pack work/entity/interface.zip --editor work/entity/editor.json -o work/kit
gradle -p VFXStudio/runtime build -PentityJar=/path/entitystudio.jar -PphotonDir=/path/mods
gradle -p VFXStudio/environment build
```

`editor.json` 由挂点页导出。使用内置绑定时可省略 `--editor`。双后端示例使用六个 `web:reef/*` 资源，[示例配方](../examples/reef.json) 只包含参数。构建时需要 Photon 2.2.14、LDLib2 和 KilaGraph 的 NeoForge JAR。使用 `-PreefPack`、`-PphotonAssets` 可替换默认的 `work/kit` 和 `work/reef/assets`。环境流光默认使用总览里创建的 `work/lines`，可用 `-PflowPack` 更改。构建产物在各工程的 `build/libs/` 下。

客户端有兼容的 Photon 时优先使用原生效果，缺少后端时使用 VFX1。启动参数 `-Dvfxstudio.legacy=true` 可强制使用 VFX1。单独执行 `benchJar` 可构建基准采样插件。选择后端时请在同一硬件和同一场景实测。

## 第一人称采样

仅针对已准备好的、可重置的 GameBridge `minimal` 单人测试场。测试会重置场地、改变时间和玩家状态，在水下或高亮测试中放置方块，并在指定时刻暂停。请使用独立测试存档。命令连接已运行的实例，不会安装 Mod、启动或关闭游戏。

1. 使用 `gradle -p VFXStudio/qa/visibility build -PentityJar=/path/entitystudio.jar` 构建 [采样插件](../VFXStudio/qa/visibility/)。它依赖匹配的 EntityStudio 渲染器和 `StudioMob.noteDraw` 接口。
2. 将插件、实体及所需的特效运行时装入隔离实例，并安装该实例配套的 GameBridge Python 客户端。选择有预警和命中事件的攻击，确认测试站位处于技能射程内。
3. 使用下列命令分别采集和分析。按实际情况替换实例名、实体 ID 与动作名。

```sh
python -m VFXStudio.capture --instance test-arena --entity entitystudio:crystal_crab --clip tidal_crush --cases day minimal night fog -o work/sight
python -m VFXStudio visibility work/sight/capture.json -o work/report
```

`--cases` 也可选 `water bright reverse double forward sky`。`reverse` 是相机滚转，`double` 同时施放两个技能。对照只隐藏主要目标的地面预警，仍保留模型、其余特效和 HUD。`visibility` 也可独立处理已有证据。请检查报告中每个采样刻的原图，特别是没有明显像素变化的情况。

## 世界回读

[WorldProbe](../WorldStudio/lab/) 使用 GameBridge 的 `lab.v1` 消息接口，无需复制 GameBridge 源码。安装与输入格式见 [WorldStudio 回读说明](../WorldStudio/README.md)。每次实验应记录种子、维度、探针环境和区块范围，保留未读区块以及显式生成新区块的记录。
