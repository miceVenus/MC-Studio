# 生存建档、世界快照与条件操作

以下命令在三个工具的父目录执行。只操作 GameBridge 启动的本机隔离客户端。先用 `python GameBridge build` 构建当前版本。旧实例自带旧 JAR，使用新功能请新建实例。

## 新世界预设

```powershell
python GameBridge --name voyage start --preset survival --seed 771 --generate-structures
python GameBridge --name voyage status
python GameBridge --name voyage resume
python GameBridge --name voyage freeze
```

| 预设 | 建档与初始状态 |
| --- | --- |
| laboratory | 默认。旁观者、礁石实验场、禁用结构及随机刻等规则 |
| survival | 原版普通世界生成器、自然出生、生存模式、正常难度、原版规则、生成结构、关闭作弊，不搭建平台 |
| benchmark | 平整石台、固定时间和天气，沿用实验室的受控规则 |

三个预设默认都在就绪时冻结。配置文件可以把 `frozen` 设为 false。支线测试可在 [生存配置](examples/survival.yaml) 上改动单项。下面的命令演示如何覆盖配置文件。

```powershell
python GameBridge --name test2 start --config GameBridge/examples/survival.yaml --no-generate-structures --rule doFireTick=false --rule randomTickSpeed=1
```

支持 `preset`、`gameMode`、`difficulty`、`allowCommands`、`arena`、`generateStructures`、`bonusChest`、`frozen` 和 `rules`。命令行优先。布尔值用 true / false，规则名称和类型在建档时与注册表核对。结构选项直接传入 WorldOptions。不会重写已有区块或 level.dat。新建时的 `worldSettings.requested` 和服务端实读的 `effective`、`differences` 可在 start、wait 或 status 查看。无等待启动仅返回请求。当前模式和冻结状态可随操作改变。重开沿用存档并先冻结。

生存模式仍可显式调用调试操作。**reset 会清空当前锚点周围的实验区**，在要保留的场景中不要执行 reset、arena 或会自动重建场地的 JSON 套件。

## 战前分支

```powershell
python GameBridge --name voyage snapshot create before_giant --no-reopen
python GameBridge snapshot verify before_giant
python GameBridge branch create melee --from before_giant
python GameBridge branch create ranged --from before_giant
python GameBridge branch start melee
python GameBridge --name melee status
python GameBridge branch compare melee
python GameBridge --name melee stop
python GameBridge branch reset melee
python GameBridge branch start ranged
```

- 在线快照先冻结、释放输入、采集基线、保存并正常关闭。默认重开原实例，`--no-reopen` 让它保持关闭。也可对已关闭的实例做快照，此时没有在线基线。扩展临时场地不支持重开。
- 存档全目录包含各维度、玩家、实体、区块、载具、世界设置和数据包。同时复制当前 Mod、配置、资源包、脚本和坐标锚点。排除锁文件、通信会话、日志、JVM 参数和截图。按文件核验 SHA-256。用 `snapshot list`、`snapshot inspect NAME`、`branch list` 查询。
- 分支沿用原世界名和玩家身份，拥有新的运行目录与会话。相同快照名不可覆盖。reset 只重建已关闭的同源分支，旧运行目录仍在磁盘上。分支开启前会核验 JAR。可独立调整分支里的 Mod 配置。每份副本都实际占用磁盘空间。
- 比较结果列出玩家生命、背包、状态、载具、维度、时间天气、加载的 Mod 版本和已登记生物的 UUID、位置、血量及持久数据差异。尚未加载的实体也可能出现在差异中。未注册的实体随存档复制。临时假人、仅内存状态、外部数据库和随机过程不保证重放。文件校验只能检测本地变化，请勿加载来源不可信的快照。
- 多策略对照用 BattleStudio trials（相邻仓库 `BattleStudio/DAMAGE.md`）。实验步骤里的 `snapshot: true` 仍只记录观测数据。

## 条件驱动

[落地与前进样例](examples/land_and_walk.yaml) 适用于新建实验平台。使用 `python GameBridge check GameBridge/examples/land_and_walk.yaml` 离线检查。下面是可组合的步骤片段，实际坐标和目标由用例提供。

```yaml
- act_until:
    keys: [forward, sprint]
    yaw: 0
    until: {region: [[-2, 60, 20], [2, 72, 25]]}
    ticks: 300
    stuck: 40
- act_until: {keys: [sneak], until: {y_lte: 45}, ticks: 200}
- act_until: {target: boss, aim: true, keys: [attack], attackEvery: 12, until: {target_dead: true}, ticks: 600}
- act_until: {until: {dimension: minecraft:the_nether, ready: true}, stable: 3}
- act_until: {until: {grounded: true}, stable: 2}
- act_until: {until: {mounted: true, vehicle: minecraft:boat}}
```

支持 worldPos 世界坐标、y_gte、y_lte、region、grounded、mounted、vehicle、dimension、ready、target_dead 及 all、any、not。多个条件默认同时满足。目标用已登记的名字或实验 targets 别名。瞄准时 attack 默认每 12 刻重按，可指定 attackEvery。实际操作仍受朝向、交互距离、客户端和游戏冷却限制。ready 检查维度、加载区块、视角、遮挡输入的界面以及客户端与服务端的位置是否接近。

`ticks` 默认 400，`seconds` 控制墙钟超时，`interval` 默认逐刻采样，`stable` 要求条件持续满足，`stuck` 可选检测原地停滞。间隔较大时无法看到两个采样点之间的变化。记录轨迹和失败原因，结束时保持世界冻结并清除本次按键操作期间的桥接输入。目标卸载或替换不会判成击杀。进程失联时查看 releaseError。也可调用 Python `Bridge("voyage").act_until({"grounded": True}, ticks=80)`、CLI `act_until @action.json` 或 MCP `lab_act_until`。
