# VFXStudio

[打开本地编辑器](index.html) · [挂点编排](sockets.html) · [返回总览](../README.md)

以下命令都在仓库根目录执行。每秒 20 tick，位置单位为格，Y 轴向上。`garden`、`sword` 和 `portal` 是三套内置预设。

## 时间轴与战斗事件

```sh
python -m VFXStudio init work/king.json --preset garden
python -m VFXStudio patch work/king.json --set tracks.vines.count=8 --dry-run
python -m VFXStudio patch work/king.json --set tracks.vines.count=8 -o work/king-v2.json
python -m VFXStudio player work/king-v2.json --package example.boss.fx --sync-track shock --event-ticks 40 -o work/player
```

原工程的 `shock` 轨在第 45 tick 开始。播放器按 `40 / 45` 缩放整条时间轴，把爆发对齐到事件的第 40 tick。余下的花粉和结束标记依然播放。查看 `work/player/player.json` 的 `timing` 和同目录接入说明。

播放器输出 Java 源码与 VFX1 资源，支持跟随、脱离、取消和按施法实例中断。预警用几何面直接绘制，支持圆形、环形、扇形、矩形、十字和花瓣。它们独立于原版粒子数量设置，实际可见程度仍受地形、遮挡和相机影响。`Ground` 可将预警投影到已加载的碰撞面。伤害判定留给宿主 Mod 的服务端。

- `player --entitystudio` 额外生成调用 EntityStudio API 的适配器。默认生成物只要求目标游戏与 NeoForge 环境。
- `bake` 单独导出 `.vfxclip`，用 [VfxClip.java](embed/VfxClip.java) 解码。`frame` 查询单刻，`markers` 查询指定时间段内的事件。
- 已配置 [浏览器依赖](../CONTRIBUTING.md) 时，可执行 `python -m VFXStudio storyboard work/king.json --ticks 10 25 40 45 55 68 -o work/shots.png`。

## Photon 原生后端

```sh
python -m VFXStudio photon_create work/spray.fxproj --id demo:spray
python -m VFXStudio photon_inspect work/spray.fxproj
python -m VFXStudio photon_patch work/spray.fxproj --set spray.count=36 --set "spray.speed=[2,6]" -o work/spray-v2.fxproj
python -m VFXStudio photon_build work/spray-v2.fxproj -o work/resource-pack
python -m VFXStudio photon_build examples/photon.json -o work/catalog
```

适配 Photon 2.2.14 的版本 10 NBT。生成目录包含 `assets/`、`projects/` 和 `manifest.json`。单独的 `.fx` 可能没有资源名，构建时可用 `--id demo:spray` 指定。`photon_patch` 支持 `--expect` 和 `--dry-run`，也可按 JSON Pointer 调整已有的 NBT 字段。请保留原件。贴图 ID 和混合方式由实际客户端解析。

`vfx/1` 与 Photon 是独立工作流。选择前者可以直接检查时间轴与导出嵌入式播放器，选择后者可以读写原生粒子资源。网页不会模拟 Photon 的 GPU 运算。

## 实体、路径与预警

先在根目录执行一次 `python -m examples.generate work/demo`。如已按总览生成，可复用该目录。

```sh
python -m VFXStudio link work/demo/interface.zip --clip pulse --tick 15
python -m VFXStudio pack work/demo/interface.zip -o work/kit
```

在挂点页导入 EntityStudio 的 `interface.zip`。`reef/*` 信号有演示绑定，其他 `fx` 信号默认用冲击效果占位。自定义动作请先在挂点页核对信号、挂点与停止规则，导出编排文件后用 `pack ... --editor editor.json`。`streams` 接收 WorldStudio 的放置记录，按结构版本和路径 UID 生成环境特效。

`python -m VFXStudio visibility capture.json -o work/visibility` 需要 JDK 21 和已有的 `vfx-sight/1` 证据。命令会对照预警前、开始、中段、命中前和命中这五个时刻，检查其中三组开启、关闭、恢复画面的相机与姿态是否一致，生成 HTML 和 JSON 报告。变化像素比例只度量这一层预警的贡献。仓库不含专用 Boss 测试 Mod 或实拍画面。输入示例见 [可见性测试](../studio_common/tests/test_java.py)。

双后端运行时、环境流光 Mod 和第一人称采样插件的可选构建与接入步骤见 [游戏集成](../docs/integration.md)。
