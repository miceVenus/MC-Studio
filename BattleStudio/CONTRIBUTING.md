# 参与 BattleStudio

在仓库根目录使用 Python 3.11 或更高版本。建议先创建并激活专用虚拟环境，再运行以下命令。

```text
python -m pip install -e .
python -m unittest discover -s tests -v
python -m battlestudio check scenarios/crystal_crab.json
python -m battlestudio check scenarios/arrow_dodge.yaml
python tools/check_source.py
```

`battlestudio/_protocol` 收录 GameBridge 的只读协议校验器。请在上游修改协议，随后执行 `python tools/sync_protocol.py ../GameBridge` 并审阅差异。`--check` 只检查同步状态。新增战斗场景时写清初始条件、可观察结果和失败断言。

提交改动时请包含问题背景、最小复现步骤和测试结果。区分离线检查与实际游戏验证。未运行的项目直接标明。新增依赖或样例时说明来源与用途，提交前执行 `git diff --cached --stat` 并核对新增文件。

请只提交有权以本项目 [MIT 许可证](LICENSE) 提供的贡献。不要提交玩家数据、第三方游戏文件、缓存、访问令牌或带私人路径的实验结果。涉及安全问题请参见 [SECURITY.md](SECURITY.md)。
