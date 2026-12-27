# 参与 EntityStudio

在仓库根目录使用 Python 3.11 或更高版本。建议先创建并激活专用虚拟环境，再运行以下命令。

```text
python -m pip install -e .
python -m unittest discover -s tests -v
python -m entitystudio validate crystal_crab --strict
python tools/check_source.py
```

Java 构建需要 JDK 21。首次构建会解析 NeoForge 依赖。如有多个 Python 环境，将 `ENTITYSTUDIO_PYTHON` 指向这里使用的 Python 可执行文件。

```powershell
Set-Location runtime
.\gradlew.bat build checkRigPose
```

修改模型编译或运行时导出时，请同时检查普通实体、嵌入式运行时和共享运行时。`STUDIO_TEST_BROWSER=1` 启用本机无头浏览器测试。Agent 接入测试需要相邻的 GameBridge 仓库。缺少联动环境时，本地测试会明确跳过对应项。

导入模型的 JSON 可能内嵌贴图。`entities/` 默认只跟踪水晶螃蟹。要贡献新示例，请先确认模型、动画和贴图的来源，在 `.gitignore` 中为该示例单独增加例外，并更新第三方说明。

提交改动时请包含问题背景、最小复现步骤和测试结果。区分离线检查与实际游戏验证。未运行的项目直接标明。新增依赖或样例时说明来源与用途，提交前执行 `git diff --cached --stat` 并核对新增文件。

请只提交有权以本项目 [MIT 许可证](LICENSE) 提供的贡献。不要提交玩家数据、第三方游戏文件、缓存、访问令牌或带私人路径的实验结果。涉及安全问题请参见 [SECURITY.md](SECURITY.md)。
