# Agent 调用指南

[返回总览](../README.md)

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

删除 `--modules` 及后面的模块名会开放全部六个模块。服务在 `tools/list` 和 `tools/call` 两处都检查启用列表。各模块保留自己的工具名称、参数和返回内容。命令行退出码和原始输出也由对应模块定义。

`mcstudio mcp` 与 VFXStudio、WorldStudio 的独立 MCP 入口共用[消息收发逻辑](../studio_common/mcp_transport.py)。每行一条 UTF-8 JSON 消息，单行上限为 8 MiB，含行结束符。遇到编码错误、JSON 解析失败或超长行时，服务返回 `-32700`，从下一行继续处理。无效请求返回 `-32600`，没有 `id` 的有效通知无需响应。

| 任务 | 建议模块 | 可先调用的工具 |
| --- | --- | --- |
| 水晶螃蟹动作与攻击预警 | `entity vfx battle` | `entity_check`、`entity_handoff`、`vfx_link`、`battle_check` |
| 建筑、选址和路径特效 | `block world vfx` | `list_scenes`、`scene_guide`、`world_guide`、`vfx_guide` |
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
