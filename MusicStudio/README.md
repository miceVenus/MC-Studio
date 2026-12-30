# MusicStudio

[MC Studio](../README.md) 的第八个模块。项目使用原生 `.muser.json`。同一份工程可以在命令行、MC Studio 的 MCP 服务和 muser 混音台之间使用。音频由本机渲染，游戏端只用导出的资源。

## 安装与试音

在仓库根目录的 Python 虚拟环境中执行 `python -m pip install -e .`。已有 MC Studio 的旧版可编辑安装也需刷新一次，以生成 `musicstudio` 入口。

创作工具使用外部 [muser](https://github.com/muser-audio/muser/releases/tag/v0.10.2)，已用 0.10.2 Windows x64 验证。按下面的优先级查找，找到明确配置但路径无效时会报错。

1. 环境变量 `MCSTUDIO_MUSER`，指向可执行文件的绝对路径。
2. 源码安装可把路径单独写入仓库的 `.local/muser.path`。相对路径从该文件所在目录解析，随本机保存。
3. 系统 PATH 中的 `muser`。

FFmpeg 使用项目已有的 `imageio-ffmpeg`，也可通过 `IMAGEIO_FFMPEG_EXE` 指向本机版本。只查看指南、新建试音工程和检查文件引用时，无需启动引擎。

```sh
mcstudio guide music
mcstudio music doctor
mcstudio init work/score
mcstudio --root work/score music new cue --tempo 80
mcstudio --root work/score music inspect cue --full
mcstudio --root work/score music validate cue
mcstudio --root work/score music analyze cue --audio
mcstudio --root work/score music mix-report cue
mcstudio --root work/score music render cue
mcstudio --root work/score music preview cue
mcstudio --root work/score music export cue --event demo:house
```

第一次运行会生成含一个试音音符的四拍工程 `work/score/MusicStudio/cue.muser.json`。打开 `work/score/out/music/cue.html` 即可试听。现有工作区从 `music new` 开始即可。所有输出都使用新路径，重复执行可通过 `-o` 另取文件名或目录名。

## 编辑与对比

输入可写工程 ID 或工作区相对路径。ID 可用字母、数字、下划线和中划线，如 `cue-v2`。完整路径需以 `.muser.json` 结尾。音频片段的 `audio.file` 从工程文件所在目录解析。移动工程时一起保留音频的相对位置。

进入工作区后，`musicstudio` 和 `mcstudio music` 可互换。下面的命令在 `work/score` 中运行。

```sh
musicstudio catalog instruments
musicstudio catalog effects --item reverb
musicstudio view cue --open
```

`view` 在本机启动 muser 混音台，默认端口 8737，按 Ctrl+C 停止。页面中的保存会修改当前工程。需要保留原版时，先把新版本交给 `write`。它接受原生 JSON 对象，先用 muser 校验，再将文件发布到新路径。用 PowerShell 调整试音速度并比较两个版本的示例见下。

```powershell
$project = (musicstudio inspect cue --full | ConvertFrom-Json).document
$project.tempo = 65
$project.name = "Slower"
$project | ConvertTo-Json -Depth 64 | musicstudio write cue-v2 --document -
musicstudio preview cue-v2 --reference cue -o out/music/compare.html
```

对比页内嵌无损 FLAC。A 为参考工程，B 为当前工程，按 A 或 B 从当前时间切换。单曲试听可以省略 `--reference`。长音频生成的 HTML 较大，需频繁编辑时可直接用 `view`。

## MCP

```sh
mcstudio mcp --root work/score --modules music --guide
mcstudio guide music_write --modules music
```

第一个命令使用标准输入输出，第二个命令可另开终端查看参数和样例。也可在统一服务中同时启用 `music combat`。不需要额外启动 muser-mcp。

| CLI | MCP | 用途 |
| --- | --- | --- |
| `doctor` | `music_doctor` | 检查 muser 和 FFmpeg 实际版本 |
| `catalog` | `music_catalog` | 列出内置乐器、效果器或查询指定参数 |
| `new` | `music_new` | 新建单音试音工程 |
| `inspect` | `music_inspect` | 核对素材、轨道、总线和修订号。用 `full=true` 取得可编辑的 `document` |
| `write` | `music_write` | 以 `output` 和修改后的 `document` 创建新版本 |
| `validate` | `music_validate` | 调用 muser 校验工程 |
| `analyze` | `music_analyze` | 分析结构。纯音频工程建议开启 `audio=true` 查看分段频谱和响度 |
| `mix-report` | `music_mix_report` | 读取 `report.tracks`、`report.buses`、`report.master` 和 `report.warnings` |
| `render` | `music_render` | 根据输出扩展名生成 WAV、FLAC、MP3 或 OGG |
| `preview` | `music_preview` | 离线单曲或 A/B 播放页，无需浏览器服务 |
| `export` | `music_export` | 生成独立的 Minecraft 音乐资源目录 |

MCP 返回结构化 JSON，生成的路径相对 `--root`。例如工具 `music_export` 可传入 `{"source":"cue","event":"demo:house","output":"out/house"}`。交互式 `view` 仅供 CLI 使用。当前适配层接受内置乐器、效果器与工作区内的音频文件。外部插件、SFZ、独立音色库等工程可用原生 muser 处理。详见[工作区使用说明](../SECURITY.md)。

## 导出到模组

渲染采用 48 kHz 双声道，默认不增加尾音。可通过 `--tail 2` 追加两秒效果尾音。导出命令默认写到 `out/music/<工程名>-assets/`。选用事件 `demo:house` 时目录如下。

```text
assets/demo/sounds.json
assets/demo/sounds/music/house.ogg
```

OGG 使用 Vorbis 编码，清单的 `house` 条目使用 `stream: true`。这是一个待合并的资源目录。保留模组中其他声音条目，按事件名合并清单。命令不会改动游戏实例、注册 Java 事件或创建循环点。动态切换由模组播放器控制。私人录音和第三方音源不随 MusicStudio 发布。
