# 参与 WitchCompanion

[玩家安装指南](docs/workshop-install.md) · [接入协议](docs/design.md) · [实测记录](docs/playtest.md) · [发布检查](docs/release.md)

## 反馈问题

请说明游戏 Build、Mod 版本、安装方式（工坊、手动或隔离调试）、队伍人数、智能体客户端和连接方式（HTTP 或 stdio）。写出出错的阶段、最短复现步骤、预期结果与实际结果。续档问题还请注明是否沿用原档案编号。

工坊版单席日志位于 `%LOCALAPPDATA%\WitchCompanion\build\native\session\aiN\companion.log`，把 `N` 换成档案编号。请只截取相关时段，去掉账号、个人路径、临时 MCP 地址、密钥和私人聊天。无需附上整个会话目录或存档。

## 从干净源码构建

开发环境为 Windows、Steam 版《魔女：终末旅途》、PowerShell 7.2+、.NET 10 SDK（C# 14）和 [uv](https://docs.astral.sh/uv/getting-started/installation/)。游戏端目标为 `netstandard2.1`，契约测试使用 `net10.0`。

在项目根目录运行。第一次先从本机安装提取游戏资料，游戏更新后也要重新提取。开发构建默认只生成文件，部署到游戏需要单独选择安装方式。

```powershell
$game = Read-Host "输入包含游戏 exe 的 Steam 安装目录"
uv run --python 3.12 --script scripts/extract_game_tables.py $game
./scripts/build.ps1 -GameDirectory $game
```

## 运行检查

```powershell
dotnet run --project tests/BridgeContracts --configuration Release
uv run --python 3.12 --script tests/test_companion_mcp.py -v
uv run --python 3.12 --script tests/test_local_mcp.py -v
uv run --python 3.12 --script tests/test_knowledge.py -v
```

以上检查不启动游戏。修改战斗观察时，再运行 [B1 只读探针](docs/playtest.md#recheck)。需要固定牌组时参阅[预设场景](tests/presets/README.md)。

## 隔离双端调试

先按上文设置 `$game` 并提取资料，安装全局工具 `dotnet tool install --global ilspycmd`。以下两种方式都使用独立存档，不向 Steam 安装目录部署 Mod。

| 调试方式 | 启动命令 | 会话目录 |
| --- | --- | --- |
| 真人房主与 AI 队友 · UDP 7777 | `./scripts/start-local.ps1 -GameDirectory $game` | `build/session` |
| 双 AI · UDP 7778 | `./scripts/start-local.ps1 -GameDirectory $game -DebugPair` | `build/debug/session` |

第一种方式用 `uv run --python 3.12 --script scripts/companion_mcp.py` 接入队友。第二种方式让两个独立智能体各启动下面对应的一条命令。

```powershell
uv run --python 3.12 --script scripts/companion_mcp.py --session build/debug/session --seat companion
uv run --python 3.12 --script scripts/companion_mcp.py --session build/debug/session --seat host
```

自定义 MCP 客户端应为每席单独保存上一帧及牌面编号。有 `base` 时按[合并规则](docs/design.md#逐轮合并增量)更新，无 `base` 时整份替换。基线丢失时用 `get_state()` 恢复，先核对上次操作，避免重复执行。

## 修改入口

| 涉及内容 | 从这里开始 |
| --- | --- |
| 本机联机、席位与存档 | [NativeRoom.cs](src/Entry/NativeRoom.cs)、[start-local.ps1](scripts/start-local.ps1)、[原版接口](docs/game-api.md) |
| 战斗、选牌与整备 | [Battle.cs](src/Entry/Battle.cs)、[BattleEvents.cs](src/Entry/BattleEvents.cs)、[Adventure.cs](src/Entry/Adventure.cs) |
| MCP 工具、提交与回执 | [companion_mcp.py](scripts/companion_mcp.py)、[companion_bridge.py](scripts/companion_bridge.py) |
| 资料提取与查询 | [知识库说明](docs/knowledge.md)、[knowledge.py](scripts/knowledge.py) |

- 观察路径不能触发原版用牌检查的副作用，尤其是 `RuntimeGameplayAutomationService.GetLegalActions()` 和 `CommonCardItem.TryUse()`。只向本席提供自己的手牌、选择和可执行动作。
- 修复问题时补上能复现玩家所见行为的测试。实测请区分真人参与、隔离测试和人为构造的场景，注明未覆盖的部分。
- 提交前检查暂存内容。请保留本机的游戏程序集、数据表、存档、录屏、调试日志和上传器项目，勿随源码分发。
