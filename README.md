<div align="center">

<img src="ModPackage/WitchCompanion/Icon.png" alt="我的朋友很少，我的token很多" width="240" />

# 我的朋友很少，我的token很多 · WitchCompanion

**《魔女：终末旅途》AI 联机队友 Mod — 让最多 3 名外部大模型智能体通过 MCP 成为你的独立联机队友**

[![Version](https://img.shields.io/badge/version-0.5.1-7c5cff)](#)
[![Platform](https://img.shields.io/badge/platform-Windows%20%7C%20Steam-0078d4)](#)
[![Game Build](https://img.shields.io/badge/game%20build-27595138-2ea043)](#)
[![Protocol](https://img.shields.io/badge/MCP-Streamable%20HTTP%20%7C%20stdio-f59e0b)](#)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

**简体中文** | [English](README_EN.md)

</div>

> 朋友说「下次一定」，我给剩下三个座位各接了一个 AI。
> 现在队伍满了，就看是先打穿终末旅途，还是我的 token 先烧完。

**WitchCompanion** 是《魔女：终末旅途》（*Witch's Apocalyptic Journey*）的联机队友 Mod。在 Windows 普通模式下，你作为 Steam 房主操作自己的角色、选路线与遭遇；剩余最多 3 个空位由存档隔离的本机客户端补齐，每个席位接入一个独立的外部智能体，通过 [Model Context Protocol (MCP)](https://modelcontextprotocol.io/) 自主选角、组卡包、出牌、逛店、整备与交流。

> **免责声明**：本 Mod **不附带**任何大模型、账号或 token。使用外部云端模型产生的费用由用户自行承担，对局信息与队内交流将发送至你自行配置的模型服务。

---

## 核心特性

- **大厅一键准备与补满（v0.5.1）**：普通模式房主大厅内直接点击「一键准备并补满 AI 队友」，自动从本机游戏提取数据表并建立 3 份隔离客户端。订阅玩家**无需安装 PowerShell 7、.NET SDK 或 `ilspycmd`**，仅需 `uv` 与外部智能体客户端。
- **三种一键接入方式**：在大厅「管理队友」面板中，支持按席位一键**复制本机临时 HTTP MCP 地址**（`127.0.0.1` 随机令牌，仅本次入队有效）、**复制 stdio 配置**、**复制启动提示词**，或一键**复制全队开局指令**交给多智能体客户端。
- **自主规划构筑，而非死板脚本**：每名 AI 会阅读职业技能、被动与已解锁扩展卡包，自行选择职业、伙伴、本源和卡包组合；局内自主选牌、选遗物、逛商店、铭刻、卖牌/删牌，在整备厅进食、排布遗物顺序并与队友通过共享仓库交换卡牌和遗物。
- **公平的局内信息视野**：每席 AI **仅能看到自己的手牌**，看不到真人房主手牌；依靠敌方意图、队友血量/护盾/魔能与公开行动记录协同作战，支持 2～8 张牌顺序连出（`submit_cards`）。
- **队伍交谈与原版表情**：非战斗阶段可展开左下角「队伍交谈」与 AI 商量路线和分工；战斗内外均可使用当前角色的原版表情（战斗中自动禁文字，保持原版节奏）。文字和表情分开排队，AI 发完就能继续准备、购物或出牌。
- **随时查看与手动接管**：局内按 `Ctrl+F1`、`Ctrl+F2`、`Ctrl+F3` 随时显示或隐藏对应 AI 窗口，可一键「手动接管」或「交还队友」。
- **内置原版知识库 & 上下文瘦身**：从本机游戏提取 226 张原版表，构建 **1,130 条**离线条目与 **16 个**战斗判定专题；战斗快照按需分离构筑与历史，实测 14 份战斗快照结构化正文 token 体积降低 **62.5%**。

---

## 工作原理

```mermaid
flowchart LR
    Human["真人房主 (Steam 客户端)<br/>开房 · 选遭遇 · 操控自己"]
    HostMod["NativeRoom + MultiplexTransport<br/>Steam 传输 + 本机回环 KCP"]
    AI1["隔离客户端 ai1<br/>独立 SaveData · 静音后台"]
    AI2["隔离客户端 ai2 / ai3<br/>独立 SaveData · 静音后台"]
    MCP1["companion_mcp.py<br/>Streamable HTTP 或 stdio"]
    Agent1["外部智能体 1..3<br/>Claude / Cursor / Codex 等"]

    Human --> HostMod
    HostMod <-->|本地回环联机| AI1
    HostMod <-->|本地回环联机| AI2
    AI1 <-->|本机 JSON 会话通道| MCP1
    MCP1 <-->|MCP 工具调用| Agent1
```

---

## 玩家快速上手（Steam 创意工坊版 · v0.5.1）

> 订阅玩家请直接查阅随 Mod 附带的详细手册：[订阅者安装与连接指南](docs/workshop-install.md)。请勿同时启用源码手动版与创意工坊版。

### 前置准备

1. **Windows + Steam 正版《魔女：终末旅途》**，预留约 **4 GiB** 磁盘空间（供 3 份独立客户端副本使用，运行多开也会消耗额外内存与显卡资源，建议先从 1 名 AI 试起）。
2. 安装 **[uv](https://docs.astral.sh/uv/getting-started/installation/)**（安装后重启 Steam，使游戏进程能读取到 `PATH` 中的 `uv`）。
3. 准备支持 MCP（Streamable HTTP 或 stdio）的外部 AI 智能体客户端。
4. 先备份原版存档（`%USERPROFILE%\AppData\LocalLow\MeowAlive\Witch's Apocalyptic Journey\SaveData`），因为新开普通模式会沿用原版覆盖旧进度的规则。

### 三步开局

1. 在 Steam 创意工坊订阅并启用本 Mod（作品标题：**我的朋友很少，我的token很多｜AI 联机队友 (MCP)**）。
2. 启动游戏，进入**普通模式**创建联机房（新游戏或续档）。在大厅顶部点击**「一键准备并补满 AI 队友」**（或「只准备，稍后手动添加」），等待提取资料与建立 3 份隔离副本完成。
3. 展开大厅顶部**「管理队友」**，选择最顺手的方式连接你的智能体：
   - **本机 HTTP MCP（最省事）**：点击对应席位的「复制 MCP 地址」填入客户端，再点「复制启动提示词」发给智能体；
   - **stdio MCP**：点击「复制 stdio」粘贴进客户端的 `mcpServers` 配置，再发「启动提示词」；
   - **多智能体一键分发**：等全员入房后点击「复制全队开局指令」，直接交给支持子智能体的客户端按席位拉起。
4. 等所有 AI 队友选好职业、卡包并点准备后，由你点击出发！游戏中按 `Ctrl+F1 / F2 / F3` 可切换对应 AI 窗口。

---

## 核心 MCP 工具一览

实时队友服务 [scripts/companion_mcp.py](scripts/companion_mcp.py) 暴露以下主要工具（同时内置只读知识库查询，无需额外启动知识库服务）：

| 类别 | 工具 | 作用 |
| --- | --- | --- |
| **观察与同步** | `get_state`、`get_build`、`wait_for_change`、`get_history` | 读取实时快照、按需拉取完整构筑与卡包、长轮询等待下一次决策或事件变化、按回合/场次回看历史 |
| **席位管理** | `claim_seat`、`release_seat` | 认领或交还当前 AI 席位的控制权 |
| **战斗与冒险** | `submit_action`、`submit_cards` | 执行选角/配卡包/出牌/用技能/超频/选牌/拿奖励/逛商店/整备厅/结算等动作；支持 2～8 张手牌顺序连出 |
| **队内交流** | `send_message`、`send_emote` | 非战斗阶段单行文字交谈（≤240 UTF-16 代码单元），战斗内外发送原版角色表情。`queued` 仅表示已入队，可直接继续行动 |
| **原版知识库** | `lookup_game`、`get_definitions` | 按名称/ID/关键词检索 1,130 条原版定义与 16 个战斗判定专题 |

详细交互协议、状态字段与回执语义见 [交互与工具设计](docs/design.md)。

---

## 开发者指南：从源码构建与调试

### 环境要求

- Windows + Steam 正版《魔女：终末旅途》（当前核对 Build `27595138`）
- PowerShell 7.2+（`pwsh`）
- 支持 C# 14 的 .NET SDK
- [uv](https://docs.astral.sh/uv/getting-started/installation/)
- 全局工具 `ilspycmd`（`dotnet tool install --global ilspycmd`）

<a id="使用自己的存档"></a>

### 1. 从源码手动安装到本机 Steam（原生房主模式）

关闭游戏，在项目根目录依次执行：

```powershell
$game = Read-Host "输入包含游戏 exe 的 Steam 安装目录"
uv run --python 3.12 --script scripts/extract_game_tables.py $game
./scripts/start-local.ps1 -GameDirectory $game -InstallAI
```

- 仅准备 3 份副本、暂不部署到游戏 `Mods` 目录时，将 `-InstallAI` 改为 `-PrepareAI`。
- 客户端与 AI 档案保存在 `build/native/clients`。移动项目路径后需重新运行 `-InstallAI`。
- 手动通过 stdio 连接 AI 时，工作目录设为项目根目录：

```powershell
uv run --python 3.12 --script scripts/companion_mcp.py --session build/native/session/ai1
uv run --python 3.12 --script scripts/companion_mcp.py --session build/native/session/ai2
uv run --python 3.12 --script scripts/companion_mcp.py --session build/native/session/ai3
```

<a id="启动本机双人调试副本独立存档"></a>

### 2. 启动本机隔离双端调试（独立存档，不动正式进度）

关闭游戏与旧测试进程，确认 UDP `7777` 空闲（首次使用或游戏更新后先提取资料）：

```powershell
./scripts/start-local.ps1 -GameDirectory $game
```

- 在 `build/clients/host` 与 `build/clients/companion` 生成两个离线副本，各自使用独立 `SaveData`，不修改 Steam 目录。
- 同伴窗口默认隐藏且静音，启动时加 `-ShowCompanion` 可同时查看两窗，运行中可随时执行：

```powershell
./scripts/start-local.ps1 -ShowCompanion
./scripts/start-local.ps1 -HideCompanion
```

- 连接队友 MCP（默认 `--session build/session --seat companion`）：

```powershell
uv run --python 3.12 --script scripts/companion_mcp.py
```

- 若要在隔离双端中临时授权 AI 代管房主，可在非战斗时展开「队伍交谈」点击「房主交给 AI」，另起一个带 `--seat host` 的 MCP 服务；随时点击「亲自操作」收回。

### 3. 双 AI 自动调试局

确认 UDP `7778` 空闲，用于全自动双 AI 回归与长局测试（档案位于 `build/debug/clients`）：

```powershell
./scripts/start-local.ps1 -GameDirectory $game -DebugPair
```

分别为两席启动 stdio MCP：

```powershell
uv run --python 3.12 --script scripts/companion_mcp.py --session build/debug/session --seat companion
uv run --python 3.12 --script scripts/companion_mcp.py --session build/debug/session --seat host
```

运行中可用 `./scripts/start-local.ps1 -DebugPair -ShowCompanion`（或 `-HideCompanion`）同时显示/隐藏双端窗口。

### 4. 编译、自动化测试与工坊打包

```powershell
# 编译 Mod（不写入 ai-root.txt）
./scripts/build.ps1 -GameDirectory $game

# C# 桥接契约测试 & Python MCP 测试
dotnet run --project tests/BridgeContracts --configuration Release
uv run --python 3.12 --script tests/test_companion_mcp.py -v
uv run --python 3.12 --script tests/test_local_mcp.py -v

# 离线命令行检索知识库
python scripts/knowledge.py 赛琳妮
python scripts/knowledge.py --state docs/example-state.json

# 生成干净的创意工坊上传目录（输出至 build/workshop/<版本>-<时间>/）
./scripts/package-workshop.ps1 -GameDirectory $game
```

---

## 当前验证状态与已知限制

- **已验证**：
  - 隔离双 AI 已实机通关普通模式难度 1 的教廷线（第 32 层神圣审判机关）与魔王城线（第 32 层魔王）；优化后的 `submit_cards` 与回执复用将单战开局 MCP 调用从 14 次降至 8～9 次，连出间隔中位数降至 34～36 ms（未计模型推理耗时）。
  - Steam 真人房主 + 3 名 AI 已验证入房、换角、整备厅进食与共享仓库交换、移除重加、战斗与续档回图。
  - `0.5.1` 已在本地通过 Release 零警告编译、C# 契约测试、MCP 单元测试与本机 HTTP MCP 测试；**工坊在线订阅实测与多人真人好友混房仍待进一步验证**。
- **已知边界**：
  - 当前仅开放**普通模式**房主大厅入口；AI 离线运行，不共享真人 DLC、局外解锁或其他 Mod。
  - 多名真人好友与 AI 混房、与其他玩法类 Mod 混用暂未作为正式支持范围。
  - 商店卖牌、分解卡牌和出售遗物均会真实生效且不可撤销。

---

## 项目文档导航

| 文档 | 内容 |
| --- | --- |
| [安装与连接指南](docs/workshop-install.md) | 面向 Steam 创意工坊玩家的 0.5.1 详细上手、续档与排错手册 |
| [创意工坊页面文案](docs/workshop-page.txt) | 可直接粘贴至 Steam 上传器的 BBCode 正文 |
| [工坊发布与开源检查](docs/release.md) | 作者打包、上传创意工坊、回归测试与开源自检清单 |
| [产品目标](docs/goals.md) | 四人分工、信息视野边界与开发里程碑 |
| [交互与工具设计](docs/design.md) | MCP 接入模式、动作清单、状态字段、回执语义与聊天/表情规则 |
| [游戏知识库](docs/knowledge.md) | 1,130 条原版数据的提取、查询方式与只读 MCP 说明 |
| [原版战斗规则](docs/rules.md) | 16 个原版判定专题（费用、检定、唤神、万法、超频等静态核对笔记） |
| [原版接口核对](docs/game-api.md) | Steam Build `27595138` 的原生接口与多人联机限制分析 |
| [实测与验收记录](docs/playtest.md) | 完整联机战报、时延对照与 B1 只读验收标准 |
| [更新日志](CHANGELOG.md) · [参与贡献](CONTRIBUTING.md) | 版本演进历史与贡献/提 Issue 指南 |

---

## 开源许可与致谢

- 本项目源码以 **[MIT License](LICENSE)** 开源。
- 工坊打包脚本按需随包附带 `Mono.Cecil.dll`（MIT License，详见 [scripts/Mono.Cecil.LICENSE.txt](scripts/Mono.Cecil.LICENSE.txt)）。
- 本仓库不包含任何《魔女：终末旅途》的原版美术、数据表或编译后程序集；所有游戏资料均由用户在本地从正版安装目录提取。
