# 参与贡献 / Contributing

感谢你对 **WitchCompanion（《我的朋友很少，我的token很多》）** 的兴趣！无论是反馈 Bug、改进文档还是提交代码，都欢迎参与。

## 提交问题（Bug Report）

请在 Issue 中尽量附带以下信息，方便定位：

1. **游戏 Build 号**与 **Mod 版本**（见 `ModConfig.json` 或游戏内模组列表）
2. **启动方式**：Steam 创意工坊版 / 源码手动安装版 / 隔离双端调试版
3. **AI 数量与接入方式**：1～3 名，使用本机 HTTP MCP 还是 stdio MCP，以及所用的外部智能体客户端
4. **发生阶段与复现步骤**：大厅 / 地图 / 战斗 / 商店 / 整备厅 / 续档 / 结算
5. **相关日志**：`%LOCALAPPDATA%\WitchCompanion\build\native\session\ai1\companion.log` 等

> **隐私提醒**：贴日志或截图前，请务必删去账号名、本机临时 MCP 地址（`http://127.0.0.1:...`）、API 密钥以及私人聊天内容。

## 开发环境要求

仅在 Windows 上开发与构建：

- Steam 正版《魔女：终末旅途》（*Witch's Apocalyptic Journey*）
- PowerShell 7.2+（`pwsh`）
- 支持 C# 14 的 .NET SDK（用于编译 `src/Entry/Entry.csproj` 与运行 `tests/BridgeContracts`）
- [uv](https://docs.astral.sh/uv/getting-started/installation/)（自动管理 Python 3.12 与 `mcp` 等依赖）
- 全局工具 `ilspycmd`（`dotnet tool install --global ilspycmd`，开发脚本复用其内置的 `Mono.Cecil.dll`）

## 构建与本地测试

在仓库根目录执行（将 `$game` 替换为本机 Steam 游戏目录）：

```powershell
$game = "D:\Steam\steamapps\common\Witch's Apocalyptic Journey"

# 1. 从本机游戏提取知识库数据表（不入库）
uv run --python 3.12 --script scripts/extract_game_tables.py $game

# 2. Release 编译 Mod
./scripts/build.ps1 -GameDirectory $game

# 3. 运行 C# 桥接契约测试
dotnet run --project tests/BridgeContracts --configuration Release

# 4. 运行 Python MCP 单元测试与本机 HTTP MCP 测试
uv run --python 3.12 --script tests/test_companion_mcp.py -v
uv run --python 3.12 --script tests/test_local_mcp.py -v
```

## 提交规范与合规边界

- **严禁提交原版游戏资产**：不要将 `reference/game-data/`、`*.dll`、`*.sav`、本机路径配置（`ai-root.txt`、`AGENTS.md`）或上传器项目文件（`*.modproj`）提交进 Git。
- **不要引入隐性出牌副作用**：任何战斗只读观察路径都不得调用原版 `RuntimeGameplayAutomationService.GetLegalActions()` 或 `CommonCardItem.TryUse()` 等有副作用的方法（详见 [docs/game-api.md](docs/game-api.md)），修改战斗观察逻辑后请补跑只读检查 B1（见 [docs/playtest.md](docs/playtest.md)）。
- **保持零警告**：提交前确认 `build.ps1`、`BridgeContracts` 及 MCP 测试全部通过。
