# WitchCompanion 0.10.0 发布检查

[安装与排错](workshop-install.md) · [工坊正文](workshop-page.txt) · [更新日志](../CHANGELOG.md) · [实测记录](playtest.md) · [贡献指南](../CONTRIBUTING.md)

**适用于 Windows Steam 版《魔女：终末旅途》普通模式，一名真人房主带 1～3 名本机 AI。** 需要 uv 和用户自备的外部 MCP 智能体。早期实测游戏 Build 为 `27595138`。多名真人与 AI 混房未验证。

0.10.0 更新四维、整备、商店、等待和截图。更新后请[重新准备队友](workshop-install.md#upgrade)，重启各席 MCP 服务、刷新工具列表并重新复制提示词。0.9.0 客户端可沿用原有[响应解析](design.md#逐轮合并增量)。本机领席标识仍为 `act/2`，只看工具名称或领席结果无法确认服务已升级。

## 各版本验证范围

| 版本 | 实测范围 | 结果 |
| --- | --- | --- |
| 0.10.0 | [真人房主与三席复盘](playtest.md#party-0100) · [离线对照](mcp-context-plan.md#shop-0100) | Build `27728236`。开发版三席从第 3 层续玩通关。复盘后 C# 契约、86 项 stdio、23 项本机 HTTP 与计划回归、3 项知识库检查通过。满槽购买和隐藏窗口截图待实机复测。 |
| 0.9.0 | [隔离双席三战](playtest.md#pair-090) · [逐场统计](mcp-context-plan.md#session-090) | C# 契约、77 项 stdio、16 项本机 HTTP 与计划回归、3 项知识库检查通过。Build `27728236` 连续三战、领奖和回图通过。未用本版复测真人房主带三席或工坊下载。 |
| 0.8.2 | [交易和回调](game-api.md) · [截图与传输](mcp-context-plan.md) | C# 契约、62 项 stdio、16 项本机 HTTP 与计划回归、3 项知识库检查通过。已用 JPEG 样本验证传输，尚未实机复测隐藏窗口、交易和领奖。 |
| 0.8.1 | [金币奖励核对](game-api.md) | C# 契约、59 项 stdio、5 项本机 HTTP、11 项计划回归及 3 项知识库检查通过。覆盖新旧结算方式和余额上限，未在游戏中复测开箱。 |
| 0.8.0 | [本机离线回放](mcp-context-plan.md#replay-080) | C# 契约、59 项 stdio、5 项本机 HTTP、11 项计划回归及 3 项知识库检查通过。7 个战斗返回核对了 54 个候选，未启动游戏。 |
| 0.7.0 | [隔离双席](playtest.md#pair-070) · [离线回归](mcp-context-plan.md#离线回归) · [实战日志回放](mcp-context-plan.md#replay) | C# 契约、56 项 stdio、5 项本机 HTTP、7 项计划回归及 3 项知识库检查通过。16 个战斗返回逐项核对了 118 个候选。 |
| 0.6.0 | [离线回归与 MCP 返回量对照](mcp-context-plan.md#离线测量) | C# 契约、52 项 stdio、5 项本机 HTTP 和 2 项知识库测试通过。模拟房主、队友各连续读取 10 次。未重跑实机整局。 |
| 0.5.5 | [工坊订阅包与隔离双端](playtest.md#private-055) | 实际下载包跑通第 4 层战斗、领奖和回图。另在隔离场景验证复活中断、回执超时、快照缺失和鬼牌标记。未用本版重跑真人三席整局。 |
| 0.5.3 → 0.5.4 | 真人开房，三名智能体各自选角、构筑、战斗和消费。升级后按原编号[续玩](playtest.md#steam-parity-054) | [第 13 层至魔王战](playtest.md#steam-clear-054)共 10 战全胜，47 组选牌均核对到入账实例。四席进入胜利结算。 |

沿用现有公开的 [Steam 创意工坊条目（3864254483）](https://steamcommunity.com/sharedfiles/filedetails/?id=3864254483) 与 [GitHub 仓库（yuchen-ya/WitchCompanion）](https://github.com/yuchen-ya/WitchCompanion)。工坊附图和动图预览由条目单独管理。

## 从源码生成工坊包

先按[贡献指南](../CONTRIBUTING.md)在干净目录提取本机资料，完成构建和契约、stdio、HTTP、知识库检查。确认 [ModConfig.json](../ModPackage/WitchCompanion/ModConfig.json)、更新日志、安装说明与正文版本一致。在同一 PowerShell 会话中运行以下命令。

```powershell
./scripts/package-workshop.ps1 -GameDirectory $game
```

脚本从 `ModConfig.json` 读取 `ModVersion`，每次新建 `build/workshop/版本-时间戳/`。它会编译和打包，不部署到游戏，也不上传。含 [Agent 接入指南](../AGENT_SETUP.md) 的上传目录应有 **17 个文件**，其中 `Setup/scripts/` 下有 8 个脚本，包含 `companion_compact.py`。

| 产物 | 用法 |
| --- | --- |
| `WitchCompanion/` | 上传器选择此目录。根目录有配置、图标、`安装说明.md`、`AGENT_SETUP.md` 和项目许可，`Scripts/` 内是 `Entry.dll`，`Setup/` 内是运行脚本、规则、Mono.Cecil 和它的许可。 |
| `创意工坊正文.txt` | 将其中的 BBCode 粘贴到作品描述。该文件留在上传目录外。 |
| [工坊封面](assets/steam-cover.jpg)与六张动图 | 中英文首页按工坊顺序展示[大厅](assets/01-lobby.gif)、[发牌](assets/02-deal.gif)、[连出](assets/03-combo.gif)、[攻击](assets/04-attack.gif)、[终结](assets/05-finisher.gif)、[交谈](assets/06-chat.gif)。替换前核对昵称、私人聊天、临时连接地址及账号信息。 |

## 更新现有条目

1. 打开游戏目录下的 `Witch's Apocalyptic Journey_Data\StreamingAssets\Mod Upload Tool\WorkshopUploader.exe`。使用本机保留的 `.modproj` 关联原条目，核对作品 ID、所有者和游戏。仅选本次新建的 `WitchCompanion` 文件夹。保留原条目，避免重复创建。
2. 核对创意工坊标题 **「我的朋友很少，我的token很多｜AI 联机队友 (MCP)」**（游戏内 `ModConfig.json` 的 `ModName` 保持简洁名「我的朋友很少，我的token很多」，不影响列表显示与 `ModName.ModAuthor` 校验）、[工坊封面](assets/steam-cover.jpg)、动图顺序、正文、更新说明和可见性。工坊说明应保留外部模型费用、磁盘占用、存档覆盖和隐私提醒。
3. 核对订阅下载内容与打包目录。关闭游戏、[备份房主和各 AI 存档](workshop-install.md#resume)，停用重复手动安装的副本。核实只启用订阅版本，重进大厅能准备、添加队友和连接智能体。
4. 运行代码变更后，复查领席与手动接管、准备与换角、房主手牌隐私、聊天与表情、战斗领奖和原档案续玩。记录复现步骤及未覆盖项。候选消失、重复扣款、误操作其他席位或隐私泄露都应先修复。
5. 更新现有条目时保留原有可见性。回查作品 ID、版本、标题、正文和预览，核对[中文首页](../README.md)和[英文首页](../README_EN.md)中的工坊链接。

## 源码分发

源码包应可独立构建，保留项目许可和 [Mono.Cecil 许可](../scripts/Mono.Cecil.LICENSE.txt)。只收录首页、变更记录、贡献说明、忽略规则、文档、源码、脚本、测试以及 Mod 的配置和图标。发布前从压缩包解压复测，检查相对链接和暂存清单。

早期开发历史含旧项目素材。首次分发使用仅含上述文件的独立仓库，保留原开发仓库供本地追溯。游戏本体、提取的资料表、存档、原始录像、含玩家昵称的本地截图（如被 `.gitignore` 忽略的 `docs/assets/lobby-party.jpg`）、上传器项目和本机配置均留在本地，手动打源码包时务必排除。
