# Java 特效播放器 · `__PACKAGE__`

将本目录中的 `src/main/java` 和 `src/main/resources` 一起合入 Java 21、Minecraft 1.21.1、NeoForge 21.1.268 工程。所有片段共用一个客户端播放器。请在客户端线程创建和调用它。播放器使用内置 VFX1 资源，不依赖 Photon。

| 片段名 | 资源 ID | 原始时长 (tick) | 原始同步点 → 事件时刻 (tick) | 每刻采样数 |
| --- | --- | ---: | ---: | ---: |
__CLIPS__

默认片段为 `__DEFAULT__`（`__ASSET__`）。`VfxCatalog.ENTRIES` 列出全部片段。`VfxCatalog.contains(name)` 可在分发战斗消息时检查名称是否存在。`player.clip(name)` 按片段名、资源 ID 或导出的完整 `/assets/…` 路径加载并缓存。创建播放器时只加载默认片段。若希望在战斗前加载全部资源，调用 `player.preloadAll()`。

**扇形朝向**　`Telegraph.sector` 在 XZ 平面沿 `(+sin yaw, +cos yaw)` 展开，Minecraft 实体朝向为 `(-sin yRot, +cos yRot)`。两者均用度数，0° 指向 +Z，实体 +90° 指向 −X。传入 `Entity.getYRot()` 时取反一次。已有的 `-entity.getYRot()` 写法继续有效，勿重复转换。

```java
var slash = Telegraph.sector(6, Telegraph.fromMinecraftYaw(entity.getYRot()), 90, 0xffaa00);
```

```java
// Client initialization
var player = new __PACKAGE__.VfxPlayer();
player.onMarker((id, marker) -> System.out.println(marker.event()));

// For a baked scene only. Use a socket resolver for a beam.
player.play(bakedName, effectId, castId, VfxPlayer.fixed(origin), startGameTime);
```

### 动态光束

`player.json` 中带有 `beam` 的片段使用 `.vfxclip` 的事件和 `.vfxbeam` 的参数。两份资源必须一起打包。下面的 `readWorldPoints` 由宿主提供，每帧返回 `Map<String, Vec3>`。按 `beam.sockets` 的顺序提供起点、截断终点和汇聚挂点的世界坐标。宿主负责更新截断点，离线样例的 `anchors` 不参与实机播放。

```java
player.onBeamDraw(frame -> recordSubmission(frame));
player.play(name, effectId, castId, partial -> {
    var points = readWorldPoints(partial);
    if (points == null) return null;
    return socket -> {
        var p = points.get(socket);
        return p == null ? null : VfxPlayer.Pose.at(p);
    };
}, startGameTime);
```

`startGameTime` 是施法开始时刻。返回 `null` 会中断实例。`onBeamDraw` 在提交几何后报告起点、终点、顶点数和预算裁切，屏幕可见性需要同机位开关对照。光束使用直接绘制的几何，贴近相机时降低发光层不透明度，预警线保留原透明度。改变单个战斗事件时请重新编译事件表再导出，避免整段缩放影响其他事件。

多段演出可用同一个 `castId`，为每段传入不同的 `effectId` 和起播时刻。每段按自己的时钟和挂点播放，起播顺序由宿主安排。`player.play(effectId, origin, startGameTime)` 仍可播放默认片段。`new VfxPlayer(clock, name)` 可指定实例的默认片段。

默认片段将 `__TRACK__` 的第 __CUE__ 刻对齐战斗第 __TICKS__ 刻，尾段继续按比例播放。未指定同步轨道时按整条时间轴映射。运行时传 `player.timing(name, actualTicks)` 可调整指定片段的蓄力时长。若尾段有独立结束时间，取 `var e = VfxCatalog.entry(name)`，传 `new EventClock(e.duration(), e.syncTick(), actualTicks, actualEnd)`。`actualEnd` 以本次开始为零。

```java
player.play(name, effectId, castId, VfxPlayer.fixed(origin), startGameTime, player.timing(name, actualTicks));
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

`EntitySockets.java` __ADAPTER__。启用时需要 EntityStudio 的 StudioMob API。收到战斗 cue 后，`EntitySockets.untilHit(player, name, effectId, castId, mob, cueId, startGameTime)` 读取当前动画的 cue、挂点和命中时刻。省略 `name` 时使用实例默认片段。逐帧解析位置和三条局部轴。已绑定同名插槽的轨道优先使用对应插槽，其余使用 cue 挂点。请将同名锚点位置设置为局部偏移。未启用适配器时，可以传入自定义 `VfxPlayer.Follow`。播放器不自行注册服务端网络包。

- `player.detach(effectId)` 固定当前世界姿态，继续播放。
- 默认按客户端世界时钟播放。独立冻结步进或自定义战斗时钟可用 `new VfxPlayer(syncedTickSupplier)`，传入线程安全的 `LongSupplier`，起播时刻与计时器需使用同一时间基准。
- `player.cancel(effectId)` 移除一个实例。`player.interrupt(castId)` 清理同次施法的所有实例和预警。收到服务端打断、换招、死亡或撤回通知时调用，特别是相同动画重新施放时。
- 换世界和退出会清空实例。销毁播放器时调用 `player.close()`。
- Marker 是客户端表现通知。请勿据此结算伤害。可以使用 `activeCount()`、`warningCount()` 和 `warningVertices()` 做实机检查。
