# 把 Atlas 素材加入现有工程

[总览](../README.md) · [工作区](workspace.md) · [创作到验收](acceptance.md)

`mcstudio assets` 读取解压后的 WEB-Atlas 工作副本，复用四个编辑器的原生校验器。选材、材料替换和授权审核在 Atlas 完成。导入只需要本地文件，无需安装 Atlas 或启动游戏。独立安装各 Studio 时仍可直接编辑原生文件。

## 先预检，再确认

以下 PowerShell 示例假设 `work/reef` 是已有工程，交付目录包含 `atlas.lock.json`。命令行中的相对路径从当前终端目录解析。工作区和来源目录分开放置。

```powershell
$root = "work/reef"
$source = "exports/observatory"
$catalog = "registries/blocks.json"
$plan = mcstudio --root $root assets import --from $source --catalog $catalog | ConvertFrom-Json
$plan.summary
$plan.items | Format-Table id, nativeId, path, state
$plan.items | Where-Object state -NotIn new,unchanged | ConvertTo-Json -Depth 12
```

默认只读。检查 `canApply`、目标路径和问题明细。确认整批都应保留在工程里后，单独执行下面的命令。修改选择、补全方块表或解决冲突后需重新预检。

```powershell
mcstudio --root $root assets import --from $source --catalog $catalog --apply --expect $plan.planId
mcstudio --root $root assets status
```

有建筑时优先使用 `--catalog` 指定的 JSON。也可以在目标工程放置 `.mcstudio/catalog.json`，两次命令都省略 `--catalog`。方块表缺失或为空时报告 `catalog_required`。仅导入实体和特效时无需方块表。未编译 Mod 可使用[自定义方块声明](../BlockStudio/docs/bridge.md)。

## 如何读结果

预检输出 JSON，包含 `ok`、`canApply`、`planId`、`summary` 和 `items`。每件会报告 Atlas ID、原生 ID、版本、相对路径、交付摘要、状态和问题。查看 `items[].issues` 定位单件错误，整批无法读取时查看 `error`。阻塞或失败返回非零退出码。

| 单件状态 | 含义和处理 |
| --- | --- |
| `new` | 目标和原生 ID 空闲，确认后写入 |
| `unchanged` | 已登记且没有变化，跳过 |
| `local_modified` / `missing` | 已修改或删除，保留作者的选择 |
| `incoming_changed` | 来源版本、交付内容或材料替换等发生变化。查看 `differences` 中的 `imported` 与 `incoming` |
| `both_changed` | 交付物与本地都发生变化，需要人工合并 |
| `conflict` | 已有文件、其他素材、原生 ID 或路径被占用 |
| `invalid` | 校验失败，检查清单、来源摘要、格式、路径或方块依赖 |

只有整批都处于 `new` 或 `unchanged` 状态才能执行。即使已有未登记稿与来件字节相同，也不会自动接管。没有强制覆盖、自动改名、自动升级或恢复已删除文件的选项。要保留改稿并引入另一版，可先在单独工程审阅，或在上游重新选择并导出不冲突的组件。

写入时重新核对工作区、清单、源文件、附属 NBT、方块表、相关占用和收据。收到 `stale_plan` 时重新预检。成功后看 `imported` 和 `skipped`，重复导入完全相同的交付物不会产生新记录。

## 工作文件与来源

| 原生格式 | 原生 ID 示例 | 工作区目标示例 |
| --- | --- | --- |
| `blockstudio.scene/1` | `demo:hall` | `scenes/demo/hall.json` |
| `entitystudio/1` | `entitystudio:guardian` | `EntityStudio/entities/guardian.json` |
| `vfx/1` | `demo:flare` | `VFXStudio/demo/flare.json` |
| `propstudio/1` | `demo:amber` | `PropStudio/demo/amber.json` |

Prop 源稿由命名空间和文件名标识，可以包含整套方块。预检严格编译并展开 `families`、`blocks`，返回 `blockIds`，同时检查本批次、已有工作文件和历史登记。整包和拆出的单件可能声明相同方块。遇到 `duplicate_block_id` 时按 `value`、`occupiedBy` 和 `path` 重新选材。同一命名空间可以有多个互不冲突的源稿。贴图使用内嵌 PNG、绘制参数或游戏资源 ID，交付清单外的本地 PNG 请先内嵌。外部资源列在 `externalTextures`。

- 首版支持 Minecraft 1.21.1 的 `atlas.lock/1`，整份清单导入。只读清单列出的文件，拒绝越界、链接、重复 ID 和大小写碰撞。建筑引用仅从清单内已验证的建筑解析。附属 NBT 校验路径与摘要后标为 `derived_skipped`，需要时用 BlockStudio 重新生成。
- `sha256` 对应本次交付字节，`source` 对应替换前原稿。同版本替换稿可能拥有不同的交付摘要。核对的是实际方块状态，标记中的特效 ID 不作为方块依赖，`requires` 也不能证明整个 Mod 的运行依赖已满足。
- 每个有新增文件的批次在 `.mcstudio/imports/<batchId>/` 保存原清单和 `receipt.json`，只登记本次新增的工作文件。项目根目录中原有的锁文件保持不变。迁移工程请连同导入记录一起保存。记录中可能含内部来源或待审核的署名、许可信息，公开前需要检查。
- `assets status` 无需原始目录、方块表或游戏。它按登记路径列出来源、版本、替换信息和本地变化。移动原文件后原路径显示 `missing`。手工复制的后代和上游未导出的更新不在本地记录中。

## 写入边界

单次清单上限 8 MiB、4096 件，工作文件和模板单文件上限 48 MiB，实体上限 32 MiB，总交付内容上限 256 MiB。方块表 JSON 上限 256 MiB。

写入使用工作区锁和同卷暂存，逐件独占发布，最后登记收据。普通写入失败会撤销本次创建的文件，已被其他程序修改的文件会保留并报告 `rollback_incomplete`。断电、强制结束进程或跨文件系统挂载无法保证整批原子性。出现 `import_busy` 时先检查是否仍有导入进程。异常退出后请备份工程并核对暂存目录 `.mcstudio/import.lock/`、已写文件与收据，再处理残留的锁。
