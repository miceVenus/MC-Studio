# 固定场地联调

[返回 GameBridge](README.md) · [材质相机](TAKES.md#使用-worldstudio-平地机位) · [WorldStudio 场地](../WorldStudio/ARENA.md) · [BlockStudio 掩体](../BlockStudio/docs/arena.md)

`range-review` 针对 05 号固定场地包的 0° 机位。只在新建的一次性实验世界运行。需要同一份 MC Studio 检出中的 WorldStudio、BlockStudio 和 GameBridge，Python 环境需有 Pillow。离线复查动态墙依赖 BlockStudio 的 `check_arena_timing`。命令从仓库根目录运行。

## 从交接包采集

解压交接包，保留目录结构。下例假设 WorldProbe 位于解压目录的 `probe/`。本地构建可将 `$probe` 指向相同摘要的 `WorldStudio/lab/build/libs/worldprobe-1.1.0.jar`。只加载一份 WorldProbe。

```powershell
$pack = "work/world-arena-05"
$probe = "$pack/probe/worldprobe-1.1.0.jar"
$out = "work/arena-observed"
python GameBridge range-review $pack
python GameBridge build
python GameBridge --name arena start --preset benchmark --extended --seed 771 --size 1280x720 --mod $probe
python GameBridge --name arena range-review $pack --execute --out $out
python GameBridge --name arena stop
python GameBridge range-review $pack --verify $out
```

默认离线核对清单、场地编译结果、布局修订及插墙补丁。只有 `--execute` 会连接已启动的实验世界，输出目录必须是新路径。可加 `--group terrain` 或 `--group cover` 仅运行一组，复查时用相同参数。实验世界需为 minimal、benchmark、extended、种子 771、主世界、20 TPS、空闲冻结状态。仅允许 GameBridge 和指定摘要的 WorldProbe。实测使用晴天、日内第 6000 刻。

- `terrain/` 按平地、半砖、台阶和高地采集，每组各拍四个自由机位和一个第一人称机位。保留客户端实际矩阵和网格重建帧。
- `cover/` 按空场、完整墙、留缝墙和动态墙采集，每组从技能刻 0 记录到 151。GameBridge 使用无 AI 的原版羊作为伤害来源，以场地提供的斜向射线做校准。生存玩家固定在目标位置，测试期间临时抗击退。射线按原版碰撞查询截断，命中测试使用玩家包围盒向外扩 0.84 格，第 96、109 刻分别有一次命中机会，每次尝试调用原版受伤流程 2 点。
- 每个场景覆盖 12 个已加载区块、10,868 个方块状态，包含显式空气。桥按原坐标放置，退出时只回滚本次回执绑定的布局，再逐格比较。不会倒退世界时间、回收已生成区块、恢复计划刻或撤销所有实体行为。请勿在需保留的存档上运行。

## 交付给各工具

每场的 `receipt.json` 和 `restore.json` 对应放置与恢复回执。`before.json` 和 `after.json` 保存所有覆盖坐标和方块状态。根目录 `report.json` 给出完成的场次、清理情况和首个失败。若进程中断，保留 `identity.json`，先查同一会话的 `layout action=status`，只对身份一致的任务执行 `bridge.reset_layout(receipt)`。

| 用途 | 相对场景目录的文件 |
| --- | --- |
| WorldStudio | `capture/readback/index.json` 和同目录的 `tiles/` 整体回传。复查结果见 `observed/report.json` |
| BlockStudio | `readback.json` 是带场次的 `blockstudio.arena-readback/1`，`comparison.json` 是整段判定。动态墙的 `initial-geometry.json` 仅验证初始空槽 |
| 摄像机和视觉 | `raw/` 保存刷新后干净帧，`overlay/` 标注场地锚点和终点。同名 JSON 在场景根目录。战斗 `shots/` 是渲染事件触发时的自动帧，可能早于地形重建 |
| 战斗 | `trace.jsonl` 原始事件，`record.json` 保存时钟和独立探针，`combat.json` 给出伤害与像素观察。共享 `capture.json` 标记为 `synthetic: true`，不能代替宿主技能验收 |

动态墙从空槽开始。桥在第 85 刻更新前应用已校验的 `block-assets/patches/insert.nbt`。事件中的 `readGameTime` 是更新前读数，以连续两次实际采样的“全空 → 全石头”判定生效刻。第 84、85、86 刻在 `cover/dynamic/ticks/<刻>/` 各存完整冻结切片。`binding.json` 绑定同一动态场地、施法、参与者和独立探针。第 85 刻以后使用静态墙布局作几何对照，动态场地身份保持不变。

光束遇到玩家身后的地板时也会有首个碰撞方块。判断目标能否受到攻击要同时看端点、`take.ray.clear`、实际接触、攻击尝试和生命变化。单帧亮点或设计预测均不能证明玩家已受伤。
