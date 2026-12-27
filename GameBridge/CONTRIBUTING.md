# 参与 GameBridge

在仓库根目录使用 Python 3.11 或更高版本。建议先创建并激活专用虚拟环境，再运行以下命令。

```text
python -m pip install -e .
python -m unittest discover -s tests -v
python -m gamebridge check examples/expedition.yaml
python tools/check_source.py
```

Java 构建需要 JDK 21。首次构建会解析 NeoForge 依赖。

```powershell
.\gradlew.bat build
```

修改指令时核对 Python 操作表、CLI、MCP 和 Java 端校验。`gamebridge/plans.py`、`gamebridge/operations.py` 是离线协议定义。变动后请同时更新 BattleStudio 中的协议副本并检查现有用例。

提交改动时请包含问题背景、最小复现步骤和测试结果。区分离线检查与实际游戏验证。未运行的项目直接标明。新增依赖或样例时说明来源与用途，提交前执行 `git diff --cached --stat` 并核对新增文件。

请只提交有权以本项目 [MIT 许可证](LICENSE) 提供的贡献。不要提交玩家数据、第三方游戏文件、缓存、访问令牌或带私人路径的实验结果。涉及安全问题请参见 [SECURITY.md](SECURITY.md)。
