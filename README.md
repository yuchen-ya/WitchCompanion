<div align="center">

<a href="docs/assets/steam-cover.jpg"><img src="docs/assets/steam-cover.jpg" alt="创意工坊封面 · 红帽女巫读书" width="180" /></a>

# 我的朋友很少，我的token很多 · WitchCompanion

**《魔女：终末旅途》联机 Mod · Windows Steam 版 · 普通模式**

**简体中文** | [English](README_EN.md) · [Steam 创意工坊](https://steamcommunity.com/sharedfiles/filedetails/?id=3864254483) · [安装与排错](docs/workshop-install.md) · [从源码安装](#使用自己的存档) · [更新日志](CHANGELOG.md)

</div>

你当房主，操作自己的角色，决定路线和遭遇。剩下的空位可以交给 **1～3 名 AI 队友**。每名队友都在你的电脑上运行一份独立存档的游戏客户端，自己选职业、搭卡组、出牌、逛商店，还能在整备厅通过共享仓库和你交换卡牌与遗物。

> **每席需要你自备一个能持续调用 [MCP](https://modelcontextprotocol.io/) 工具的外部智能体。** Mod 不附带模型、账号或额度。使用云端模型时，构筑、战况、行动记录和队内交流会发送给模型服务。调用截图工具时还会发送该 AI 的游戏画面。费用由你承担，建议先试一席。

<p align="center">
  <a href="docs/assets/01-lobby.gif"><img src="docs/assets/01-lobby.gif" alt="在大厅添加 AI 队友" width="32%" /></a>
  <a href="docs/assets/02-deal.gif"><img src="docs/assets/02-deal.gif" alt="战斗开场发牌" width="32%" /></a>
  <a href="docs/assets/03-combo.gif"><img src="docs/assets/03-combo.gif" alt="队友连续出牌" width="32%" /></a>
  <br />
  <a href="docs/assets/04-attack.gif"><img src="docs/assets/04-attack.gif" alt="战斗攻击" width="32%" /></a>
  <a href="docs/assets/05-finisher.gif"><img src="docs/assets/05-finisher.gif" alt="终结一击" width="32%" /></a>
  <a href="docs/assets/06-chat.gif"><img src="docs/assets/06-chat.gif" alt="队伍交谈" width="32%" /></a>
  <br />
  <em>点击动图查看原图</em>
</p>

推荐订阅 [Steam 创意工坊](https://steamcommunity.com/sharedfiles/filedetails/?id=3864254483)。订阅包自带 Mod 和 MCP 脚本。下载后，把下面这句话发给能访问本机文件的 Agent，也可以直接发给它 [AGENT_SETUP.md](AGENT_SETUP.md)。

> 我已订阅 WitchCompanion。请读取 Steam 库里的 `steamapps\workshop\content\3709430\3864254483\AGENT_SETUP.md`，只补缺少的运行环境，告诉我下一步点哪里。

如果选择[从源码安装](#使用自己的存档)，请勿同时启用工坊版。

**[0.10.0 更新](CHANGELOG.md)**　队友能看到自己的魔力、精神、感知和幸运，连续吃食物、分解卡牌、领取固定奖励。商店遗物满槽时，可先卖再买，也能决定是否把新遗物放进备用区。

**升级方法**　先保存退出并备份。Steam 更新后，在房主大厅点「只准备，稍后手动添加」，按原档案编号[重新连接队友](docs/workshop-install.md#upgrade)。重启每席 MCP、刷新工具列表，再复制新版提示词。

## 第一次带 AI 开房

### 开始前

- 准备 Windows 和 Steam 正版游戏。安装 [uv](https://docs.astral.sh/uv/getting-started/installation/) 后完全退出并重启 Steam。工坊版首次准备会联网下载 Python 3.12 和依赖，无需另装 PowerShell 7、.NET SDK 或 `ilspycmd`。
- 预留约 **4 GiB** 磁盘空间。即使只添加一名队友，准备时也会创建三份副本。每启动一份都会额外占用内存和显卡资源。
- **关闭游戏，先备份存档。** 新开普通模式会沿用原版规则，覆盖该模式的旧进度。原版存档目录为 `%USERPROFILE%\AppData\LocalLow\MeowAlive\Witch's Apocalyptic Journey\SaveData`。

### 在大厅添加队友

1. 在 [Steam 创意工坊](https://steamcommunity.com/sharedfiles/filedetails/?id=3864254483) 订阅「我的朋友很少，我的token很多｜AI 联机队友 (MCP)」，下载后到游戏内「模组管理 → 本地模组」启用「我的朋友很少，我的token很多」。进入**普通模式**，新建或继续联机房。
2. 首次在大厅顶部点「只准备，稍后手动添加」。完成后点「+ 添加 AI 队友 · 档案 N」，记下档案编号。想直接补满四人队伍，可在准备时选「一键准备并补满 AI 队友」。
3. 展开「管理队友」。当状态从「加入中」变成「待连接」，该席游戏客户端已入房，还需要连接外部智能体。

### 在「管理队友」连接智能体

如果客户端能按消息中的配置启动本机 stdio MCP 服务，点 **「复制启动提示词」**，整段发给智能体即可。提示词已包含本席配置和本机路径。

有多名 AI 时，逐席点「复制本席提示词」发给各自的智能体。若客户端能分配独立智能体，也可以等全员入房后点一次 **「复制全队提示词」**，整段发给主控智能体。每名智能体只连接自己的席位。

需要手动添加服务时，展开该席的 **「手动配置」**。用「复制 MCP 地址」添加本机 Streamable HTTP 服务，或用「复制 stdio」导入 `mcpServers` 配置。连接后点「仅复制提示词」发给该席智能体。

**请勿分享本机 MCP 地址。** `127.0.0.1` 地址含临时令牌，仅本次入队有效。智能体领取席位后，面板会显示「在线」。等队友选好职业、卡包并准备完毕，由你点击出发。

## 游玩、接管与续档

- **配合**　每席只能看到自己的手牌，可根据敌方意图、队友血量、护盾、魔能和公开行动配合。非战斗时点左下角「队伍交谈」商量分工，战斗中可以发原版表情。
- **手动接管**　在房主窗口按 `Ctrl+F1`、`Ctrl+F2`、`Ctrl+F3`，分别显示或隐藏档案 1、2、3 的窗口。在对应 AI 窗口点「手动接管」即可操作。点「交还队友」后，让智能体重新读取状态并领取席位。**卖牌、分解卡牌和出售遗物无法撤销。**
- **续档**　领奖回到地图后，等队友关闭牌组、房主收到换牌结果并保存，再正常退出。下次继续同一局时，按原档案编号加回队友，重新连接并发送提示词。使用 HTTP 时要重新复制地址。

整局进度保存在房主的原版存档里。工坊版 AI 的局外档案在 `%LOCALAPPDATA%\WitchCompanion\build\native\clients\ai1\SaveData`，另两席对应 `ai2` 和 `ai3`。详见[保存、退出与续档](docs/workshop-install.md#resume)。

## 支持范围与实测

当前支持 **1 名 Steam 真人房主 + 1～3 名本机 AI**。多名真人好友与 AI 混房、与其他玩法 Mod 混用仍待验证。AI 副本不继承你的存档和其他 Mod。原生联机的离线 AI 档默认解锁原版允许的局外内容，遵守 DLC 限制，不改变房主解锁进度或额外发放局内资源。

| Windows · Steam 版 | 已验证的场景 |
| --- | --- |
| [0.10.0 三席续档与复盘](docs/playtest.md#party-0100) | 真人带三席从第 3 层续玩至第 32 层通关。复盘后修正的商店弹窗与隐藏窗口截图已做离线检查，仍需实机复测。见[调用次数与返回量](docs/mcp-context-plan.md#shop-0100)。 |
| [0.9.0 连续三战](docs/playtest.md#pair-090) | 隔离双席领席后 156 次行动和等待都返回增量。60 次战斗返回正文中位数 325 token，峰值 808。见[逐场数据与计数口径](docs/mcp-context-plan.md#session-090)。 |
| [0.8.2 交易、领奖与截图](docs/game-api.md) | 该版离线验证新旧报价、商店监听清理、截图权限和 JPEG 传输，未实机复测领奖及隐藏窗口成像。 |
| [0.8.1 金币奖励](docs/game-api.md) | 已离线核对游戏 Build `27728236` 与 `27595138` 的金币结算和余额上限。尚未在游戏中复测开箱。 |
| [0.8.0 离线回放](docs/mcp-context-plan.md#replay-080) | 7 个曾被客户端保存到文件的战斗返回降至每帧 6,197～6,894 字节，核对了 54 个候选。未实测新版整局耗时。 |
| [0.7.0 隔离双席](docs/playtest.md#pair-070) | 验证了续档、战斗、奖励、交易和整备。首轮到第 24 层战败，第二轮同层提前结束，未验证通关。 |
| [0.7.0 日志回放](docs/mcp-context-plan.md#replay) | 核对 16 个战斗返回中的 118 个候选。仅更换格式时，正文合计从 58,956 降至 35,747 token。实际费用还取决于模型和调用次数。 |
| [0.6.0 离线回归](docs/mcp-context-plan.md#离线测量) | C# 契约、stdio、本机 HTTP 和知识库测试通过。房主与队友席使用模拟快照，未复测实机整局。 |
| [0.5.5 私有工坊订阅版](docs/playtest.md#private-055) | 隔离双席由测试程序控制。第 4 层续档、战斗、领奖和回图通过，57 次出牌均有对应生效记录。此版未复测真人房主带三席通关。 |
| [0.5.4 真人房主与三名 AI](docs/playtest.md#steam-clear-054) | 从第 13 层继续，10 战全胜，击败第 32 层魔王，四席完成胜利结算并返回大厅。 |

<a id="使用自己的存档"></a>

## 从源码安装

准备好上述游戏、`uv` 和智能体，另装 PowerShell 7.2+、支持 C# 14 的 .NET SDK 和全局工具 `ilspycmd`（`dotnet tool install --global ilspycmd`）。关闭游戏，备份存档，确认没有同时启用工坊版。在仓库根目录用 PowerShell 运行以下命令。

```powershell
$game = Read-Host "输入包含游戏 exe 的 Steam 安装目录"
uv run --python 3.12 --script scripts/extract_game_tables.py $game
./scripts/start-local.ps1 -GameDirectory $game -InstallAI
```

`-InstallAI` 会编译、准备三份副本并部署到游戏的 `Mods/WitchCompanion`，已有同名目录会先备份到 `build/local-backups`。源码版的 AI 档案在仓库的 `build/native/clients`。移动仓库后请重新运行安装命令。随后从 Steam 进入普通模式联机大厅，直接添加队友并按上文连接。

<a id="启动本机双人调试副本独立存档"></a>

### 隔离双端调试

只想调试时，执行上面的目录设置和资料提取后，跳过 `-InstallAI`，改用下列一种方式。两个副本各用独立存档，不向 Steam 安装目录部署 Mod。

| 调试方式 | 启动命令 | 会话目录 |
| --- | --- | --- |
| 真人房主与 AI 队友 · UDP 7777 | `./scripts/start-local.ps1 -GameDirectory $game` | `build/session` |
| 双 AI · UDP 7778 | `./scripts/start-local.ps1 -GameDirectory $game -DebugPair` | `build/debug/session` |

普通调试房的队友使用 `uv run --python 3.12 --script scripts/companion_mcp.py`。双 AI 调试时，请让两个智能体分别启动对应的 stdio 服务。

```powershell
uv run --python 3.12 --script scripts/companion_mcp.py --session build/debug/session --seat companion
uv run --python 3.12 --script scripts/companion_mcp.py --session build/debug/session --seat host
```

### 代码与文档

[游戏端](src/Entry/NativeRoom.cs)通过本机回环把各副本接入房间。[MCP 服务](scripts/companion_mcp.py)通过各席独立的会话目录读写快照、操作请求和回执。智能体先用 `get_state` 读取状态、用 `claim_seat` 领取席位，并可按需调用 `get_build`、`get_piles`、`get_teammates` 和 `get_history` 获取完整构筑、本席牌堆、公开队友面板与历史记录。服务内置只读知识库查询。

**自定义 MCP 客户端**　0.10.0 沿用 0.9.0 的 `act(decision_id, steps)` 和增量合并规则。每席独立保存上一帧和面号。有 `base` 时按[合并规则](docs/design.md#逐轮合并增量)更新，无 `base` 时整份替换。基线丢失或版本不符时用 `get_state()` 恢复，先核对上次操作，避免重复执行。

- [交互协议与 MCP 工具](docs/design.md) · [MCP 快照字段与测量](docs/mcp-context-plan.md) · [原版接口](docs/game-api.md) · [游戏知识库](docs/knowledge.md) · [战斗规则](docs/rules.md)
- [项目目标](docs/goals.md) · [实测记录](docs/playtest.md) · [构建、测试与问题反馈](CONTRIBUTING.md) · [工坊打包与发布检查](docs/release.md)

项目源码采用 [MIT 许可证](LICENSE)。工坊包附带的 `Mono.Cecil.dll` 也采用 [MIT 许可证](scripts/Mono.Cecil.LICENSE.txt)。游戏程序集和数据表由玩家本机的 Steam 安装提供。
