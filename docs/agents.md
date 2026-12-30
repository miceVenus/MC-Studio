# Agent 调用指南

[返回总览](../README.md) · [创作到验收](acceptance.md) · [战斗时间轴与组件](combat.md)

## 在干净工作区复跑联调

先执行 `mcstudio init lab`，再从 `lab` 目录运行命令，或用 `mcstudio --root lab mcp --guide`。仅启用部分模块时，按实际需要加入 `world`、`entity`、`combat`、`battle`、`prop`。每次输出使用新路径。

| 目标 | 调用顺序 |
| --- | --- |
| 时钟与机位 | `world_arena` → `combat_export` → `entity_arena_handoff`。按最后一项指南的 `prerequisites` 设置前两项。螃蟹样例默认只取姿态 |
| 弹幕与光束 | `battle_barrage` 默认编译，传 `action=sample` 和 `ticks` 取样。`vfx_beam` 传 `{"options":{"describe":true}}` 读取参数。两轨联合运行见 `mcstudio guide linked` |
| 模型与材质 | `entity_joint_pose`、`entity_material_audit`、`entity_distance_review` 各自有可直接调用的样例。多距离出图需要浏览器 |
| 机关与遮挡 | `mcstudio guide cover_timing` 给出初始化、时钟导出和采样三次调用。时间轴中的预测不计入实测命中 |
| 真实记录复核 | `lab_range_review` 只接受已有的试验场包和可选录制目录。实际运行游戏仍用 GameBridge 原生命令 |

`guide` 中的 `example` 是示例参数，`inputTemplate` 是从 schema 提取的待填写结构。调用前需将尖括号占位符替换为工程值。需要新建目录、浏览器或录制文件的条件见对应工具文档。

## 先查能力和参数

没有 MCP 连接时，命令行也能离线查询。下面的查询只读取工具定义，不创建工程、启动游戏或修改场景。

```sh
mcstudio guide
mcstudio guide block
mcstudio guide drawer --modules prop
mcstudio guide prop_extract --modules prop
mcstudio guide prop_timeline --modules bridge
mcstudio guide entity_check
mcstudio guide combat
mcstudio guide combat_sample
mcstudio guide music
mcstudio guide music_export --modules music
mcstudio guide linked
mcstudio guide battle_barrage
mcstudio guide entity_arena_handoff
mcstudio guide cover_timing
mcstudio guide lab_range_review
mcstudio guide fixtures
mcstudio guide player --modules vfx
```

无参数时返回模块和专题。传模块名可查看推荐步骤和工具列表，传工具名可查看实时 `inputSchema` 和常用示例。统一 MCP 默认提供只读工具 `mcstudio_guide`，参数如 `{"topic":"catalog"}`。显式指定 `--modules` 时默认保留原工具清单，加 `--guide` 可启用仅列出所选模块的指南。全量服务也可用 `--no-guide` 关闭。

| 想做什么 | MCP 调用与注意事项 |
| --- | --- |
| 制作交互方块 | [PropStudio](../PropStudio/README.md) 的 `prop_inspect` 返回源版本和路径。用 `prop_patch` 试改，用 `prop_probe` 检查挂点、开合和射线命中 |
| 复用或排查机关 | `prop_extract` 拆出单件，`lab_prop_timeline` 记录指定位置的点击、排队、区块变化和槽位。用 `stop` 配合 `save=true` 保留记录 |
| 检查模型 | `entity_check` 接受 `{"id":"crystal_crab"}`，使用实体 ID |
| 让实验场停雨 | `lab_command` 传 `{"op":"weather","args":{"rain":false,"thunder":false}}`，会修改实机天气 |
| 读取方块 | `lab_command` 传 `{"op":"block","args":{"pos":[0,0,0]}}`，省略 `action`，传入 `type` 会写入方块 |
| 保存实机图 | `lab_photo` 传 `{"frames":1}`，在返回的 JSON 中读 `file`。直接使用 GameBridge 的 `photo` 时另传 `name` |
| 写 JSON 战斗套件 | `mcstudio guide fixtures` 给出带断言的样例。套件用 `fixtures`，用例在 `setup` 引用名称，每例自动重置 |

工具入参不符合已声明的字段、类型或枚举时，统一服务会给出 `isError` 和可读提示。可从 `structuredContent.error` 取出 `issues` 和可用的 `example`。操作细节和场景校验仍由对应 Studio 解释。未开放的工具返回 JSON-RPC `-32602`。

## 一个 MCP 服务

先运行 `mcstudio init work/reef`，再把下面两个占位符替换为可执行文件和工作区的绝对路径。Windows 可执行文件位于 `.venv/Scripts/mcstudio.exe`，macOS 和 Linux 位于 `.venv/bin/mcstudio`。JSON 中的 Windows 路径可以用正斜杠。

```json
{
  "mcpServers": {
    "mcstudio": {
      "command": "MCSTUDIO_EXECUTABLE",
      "args": ["mcp", "--root", "PROJECT_ROOT", "--modules", "entity", "vfx", "battle"]
    }
  }
}
```

删除 `--modules` 及后面的模块名会开放全部八个模块。服务在 `tools/list` 和 `tools/call` 两处都检查启用列表。各模块保留自己的工具名称、参数和返回内容。命令行退出码和原始输出也由对应模块定义。

`mcstudio mcp` 与 VFXStudio、WorldStudio 的独立 MCP 入口共用[消息收发逻辑](../studio_common/mcp_transport.py)。每行一条 UTF-8 JSON 消息，单行上限为 8 MiB，含行结束符。遇到编码错误、JSON 解析失败或超长行时，服务返回 `-32700`，从下一行继续处理。无效请求返回 `-32600`，没有 `id` 的有效通知无需响应。

| 任务 | 建议模块 | 可先调用的工具 |
| --- | --- | --- |
| 给建筑加入新方块 | `prop block` | `prop_init`、`prop_validate`、`prop_catalog`、`prop_export` |
| 水晶螃蟹动作与攻击预警 | `entity vfx battle` | `entity_check`、`entity_handoff`、`vfx_link`、`battle_check` |
| 建筑、选址和路径特效 | `block world vfx` | `list_scenes`、`scene_guide`、`world_guide`、`vfx_guide` |
| 制作与对比配乐 | [`music`](../MusicStudio/README.md) | `music_doctor`、`music_new`、`music_inspect`、`music_write`、`music_mix_report`、`music_preview`、`music_export` |
| 连接已有实验实例 | `bridge`，按需再加其他模块 | `studio_guide`、`lab_status`、`lab_sample_grid` |

`--name` 默认选择 `lab` 会话。需要调用 `lab_*`、`battle_run`、实机动作检查等工具时，先确认目标实例与存档。部分实体和战斗操作也会连接 GameBridge，模块筛选只限制工具入口。请使用可信的本地工程，详情见 [本地数据说明](../SECURITY.md)。

## 特效与世界的 CLI 和 Python

先用 `guide` 探索命令，再按创建、采样、试改、验证和导出的顺序迭代。大帧、网格和报告可使用 `output` 保存到磁盘。

```sh
python -m VFXStudio --pretty guide
python -m WorldStudio --pretty guide
```

CLI 正常响应含 `ok` 和 `result`。校验失败会返回 `error`、位置或额外说明，并以非零状态退出。运行 `python -m VFXStudio request` 或 `python -m WorldStudio request` 时，可从标准输入提交单个 JSON 请求，也可在 `request` 后传入 UTF-8 文件名。

```json
{
  "action": "patch",
  "source": "work/bloom.json",
  "options": {"changes": {"tracks.vines.count": 8}, "dry_run": true}
}
```

```python
from VFXStudio import Project as Effect
from WorldStudio import Project as World

effect = Effect.example(preset="garden")
print(effect.markers(after=45, through=70))
print(effect.frame(45)["particles"])

world = World.example(preset="sky", seed="9007199254740993")
print(world.survey(seeds=["771", "772"])["summary"])
```

种子建议始终使用十进制字符串。读取后把 `revision` 留给后续修改。`patch` 支持按轨道 ID 定位和 JSON Pointer。试改确认后可写入新路径，原地修改需提供 `--expect`。旧版本保存在工程旁的历史目录，`history` 和 `restore` 可查看与恢复。

## 特效与世界的 MCP 参数

仍可单独运行 `python -m VFXStudio mcp --root PROJECT_ROOT` 或 `python -m WorldStudio mcp --root PROJECT_ROOT`。使用统一服务时这两组工具的调用方式保持一致。

工具名称以 `vfx_` 或 `world_` 开头。用 `tools/list` 读取实际 schema。`source`、`output`、`design` 等路径字段位于顶层，均使用工程目录下的相对路径。参数示例如下。

| 工具 | 参数 |
| --- | --- |
| `vfx_init` | `{"output":"bloom.json","options":{"preset":"garden"}}` |
| `vfx_patch` | `{"source":"bloom.json","changes":{"tracks.vines.count":8},"dry_run":true}` |
| `vfx_player` | `{"source":"bloom.json","output":"player","options":{"sync_track":"shock","event_ticks":40}}` |
| `world_init` | `{"output":"valley.json","options":{"preset":"ridge","seed":"771"}}` |
| `world_survey` | `{"source":"valley.json","output":"survey.json","options":{"count":4}}` |

MCP 的 `patch` 与 `restore` 默认试改。确认写入时显式传 `dry_run: false`，原地编辑同时提交 `expect`。MCP 文本响应上限为 512 KiB，图像回传上限为 3 MiB。实时游戏采样独立于这两个本地 MCP 进程。
