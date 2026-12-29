# WitchCompanion 0.11.0 发布检查

[安装与排错](workshop-install.md) · [工坊正文](workshop-page.txt) · [更新日志](../CHANGELOG.md) · [实测记录](playtest.md) · [贡献指南](../CONTRIBUTING.md)

目标为 Windows Steam 版普通模式，一名真人房主带 1～3 名本机 AI。玩家需要 uv 和自备的外部 MCP 智能体。多名真人与 AI 混房尚未验证。

**本版验证范围**　游戏 Build `27755940` 的[深渊 48 三席通关](playtest.md#party-0110)和预览录像来自本轮地图与战斗修复之前。[修复后检查](playtest.md#party-0110-fixes)记录了离线结果和待复测项目。发布说明中请区分通关录像、代码修复和最终订阅包实测。

## 生成发布包

1. 对照 [ModConfig.json](../ModPackage/WitchCompanion/ModConfig.json)、更新日志、安装说明与工坊正文核对版本。按[贡献指南](../CONTRIBUTING.md)从干净源码提取资料并完成构建、契约、stdio、HTTP 和知识库检查。
2. 在同一 PowerShell 会话执行 `./scripts/package-workshop.ps1 -GameDirectory $game`。脚本只编译和打包，每次创建独立的 `build/workshop/版本-时间戳/`。
3. 核对 `WitchCompanion/` 中的 **17 个文件**。根目录含配置、图标、安装说明、[接入指南](../AGENT_SETUP.md)和项目许可。`Scripts/` 只含 `Entry.dll`，`Setup/` 包含八个脚本、战斗规则、Mono.Cecil 及[许可](../scripts/Mono.Cecil.LICENSE.txt)。
4. 工坊正文、更新说明、封面和六张预览都留在上传目录之外。正文取自脚本输出的 `创意工坊正文.txt`，更新说明概述 DLC、私库、地图准备和战斗响应，附上[升级步骤](workshop-install.md#upgrade)。

## GitHub

在 [yuchen-ya/WitchCompanion](https://github.com/yuchen-ya/WitchCompanion) 沿用现有仓库。发布前核对 `git diff --cached --check` 和 `git diff --cached --name-status`，确保新源码及契约测试一并收录。检查本机路径、临时令牌、游戏程序集、资料表、存档、日志、录屏和上传器项目均未混入源码。发布时补上更新日志日期，版本标签使用 `v0.11.0`。

| 附件 | 内容 |
| --- | --- |
| `WitchCompanion-0.11.0.zip` | 仅压缩上面的 `WitchCompanion/`，保留这一层目录。解压后逐文件与工坊上传目录比对。 |
| `WitchCompanion-0.11.0-source.zip` | 从已检查的发布树导出，根目录为 `WitchCompanion-0.11.0/`。解压后核验文档链接，按贡献指南重建并复跑离线检查。 |

<a id="更新现有条目"></a>

## Steam 创意工坊

使用游戏目录下的 `Witch's Apocalyptic Journey_Data\StreamingAssets\Mod Upload Tool\WorkshopUploader.exe` 和本机保留的 `.modproj` 更新[原条目 3864254483](https://steamcommunity.com/sharedfiles/filedetails/?id=3864254483)。核对所有者、游戏和可见性。内容目录只选本次生成的 `WitchCompanion/`。工坊标题沿用「我的朋友很少，我的token很多｜AI 联机队友 (MCP)」，游戏内 `ModName` 保持「我的朋友很少，我的token很多」。

沿用[方形封面](assets/steam-cover.jpg)。按下列顺序单独管理预览，检查玩家昵称、私人聊天、账号和 MCP 地址。仓库仅保留两张截图和一张动图，完整六张随本地发布材料存放。

| 预览 | 画面 |
| --- | --- |
| [01-lobby.jpg](assets/01-lobby.jpg) | 三席在线，四人准备 |
| `02-tactics.jpg` | 地图上讨论血量和下一步安排 |
| [03-emote.gif](assets/03-emote.gif) | 森林战斗结束回合时的表情 |
| [04-trade.jpg](assets/04-trade.jpg) | 休息室里商量换牌 |
| `05-combo.gif` | 连续出牌与伤害结算 |
| `06-clock.gif` | 钟盘前的连击，不含结局对话 |

## 实机回归

- 关闭游戏并[备份存档](workshop-install.md#resume)，停用重复安装副本。验证领席、选角、手动接管、手牌隔离、交谈与表情、领奖和按原档案编号续玩。
- 分别启用和停用 DLC，重启游戏后重新加人，核对卡包和私库候选。跨休息室及续档检查真实和虚拟库存共用每局一张牌、一件遗物的额度。确认取款次数、钱包到账和真实仓库余额。
- 验证三席同时在线时地图转场能解除核验、等待房主时不重复准备。强制弃牌或留牌后核对结束回合只提交一次，并分别记录房主勾选和工具返回时间。
- 发布后核对原条目、版本、可见性、正文、预览顺序、两种语言首页的链接和订阅下载内容。只启用订阅版复查首次准备、添加队友与连接智能体。
