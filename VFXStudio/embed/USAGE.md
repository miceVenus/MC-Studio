# __ASSET__ · Java 播放器

将本目录中的 `src/main/java` 和 `src/main/resources` 合入 Java 21、NeoForge 1.21.1 工程。包名 `__PACKAGE__`，每个导出项目可选不同包名。只在物理客户端持有一个播放器，事件处理切回客户端线程。播放器使用内置 VFX1 资源，不依赖 Photon。原生 Photon 资源继续由 Photon 路径处理。

```java
// Client initialization
var player = new __PACKAGE__.VfxPlayer();
player.onMarker((id, marker) -> System.out.println(marker.event()));

// On receiving the server's start signal. The host supplies a unique castId,
// a world Vec3 called origin and the original startGameTime in game ticks.
player.play(castId, origin, startGameTime);
```

`__TRACK__` 的第 __CUE__ 刻对齐战斗第 __TICKS__ 刻，尾段继续按比例播放。运行时传 `player.timing(actualTicks)` 可适配新的蓄力时长。若尾段有独立结束时间，传 `new EventClock(player.clip.duration, VfxPlayer.SYNC_TICK, actualTicks, actualEnd)`。`actualEnd` 以本次开始为零。未指定同步轨道时按整条时间轴映射。

```java
player.play(effectId, castId, VfxPlayer.fixed(origin), startGameTime, player.timing(actualTicks));
player.warn(warningId, castId, ground, warningStart, warningTicks,
    Telegraph.flower(2.5, 2, 4, aliveMask, 0xff4259, 0x4c93ff, 0x76ef56, 0xff872f, 0xd583ff, 0xffdf5e));
```

`ground` 为地面世界坐标。`circle / ring / sector / rectangle / cross / flower` 使用直接绘制的几何面，角度单位为度，半径和宽度单位为格。用同一 warningId 与原始开始时刻重新调用 warn 可以更新半径、颜色或花瓣位掩码，倒计时保持不变。伤害、遮挡和攻击资格由宿主服务器处理。

```java
// On a synced radius, health, or minion update, keep the original warningStart.
int color = healthRatio < 0.25f || minions > 3 ? 0xff364c : 0xff9125;
var shape = Ground.circle(clientLevel, ground, attackRadius, 2, color);
player.warn(warningId, castId, ground, warningStart, warningTicks, shape);
```

平面预警使用 `Telegraph.circle(radius, color)`。`Ground.circle` 在客户端缓存各列碰撞面的高度，按格裁切预警。其余内置形状可用 `Ground.project(clientLevel, ground, extent, verticalRange, shape)`，`extent` 覆盖形状的最大水平偏移，最多 24 格。取指定垂直范围内最高碰撞面，适合整块和半砖。楼梯、栅栏按每列最高点近似，多层地形请缩小搜索范围。未加载或没有落脚面的列跳过。地形或圆心变动后重建投影，避免在逐帧回调中重新查询世界。

`EntitySockets.java` __ADAPTER__。启用时需要 EntityStudio 的 StudioMob API。收到战斗 cue 后，`EntitySockets.untilHit(player, effectId, castId, mob, cueId, startGameTime)` 读取当前动画的 cue、挂点和命中时刻。逐帧解析位置和三条局部轴。已绑定同名插槽的轨道优先使用对应插槽，其余使用 cue 挂点。请将同名锚点位置设置为局部偏移。未启用适配器时，可以传入自定义 `VfxPlayer.Follow`。播放器不自行注册服务端网络包。

- `player.detach(effectId)` 固定当前世界姿态，继续播放。
- 默认按客户端世界时钟播放。独立冻结步进或自定义战斗时钟可用 `new VfxPlayer(syncedTickSupplier)`，传入线程安全的 `LongSupplier`，起播时刻与计时器需使用同一时间基准。
- `player.cancel(effectId)` 移除一个实例。`player.interrupt(castId)` 清理同次施法的所有实例和预警。收到服务端打断、换招、死亡或撤回通知时调用，特别是相同动画重新施放时。
- 换世界和退出会清空实例。销毁播放器时调用 `player.close()`。
- Marker 是客户端表现通知。请勿据此结算伤害。可以使用 `activeCount()`、`warningCount()` 和 `warningVertices()` 做实机检查。
