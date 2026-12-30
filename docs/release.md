# WitchCompanion 0.11.1 发布检查

[安装与排错](workshop-install.md) · [工坊正文](workshop-page.txt) · [更新日志](../CHANGELOG.md) · [实测记录](playtest.md) · [贡献指南](../CONTRIBUTING.md)

目标为 Windows Steam 版普通模式，一名真人房主带 1～3 名本机 AI。玩家需要 uv 和自备的外部 MCP 智能体。多名真人与 AI 混房尚未验证。

**本版验证范围**　游戏 Build `27755940` 已完成[隔离双端开局与掉落池离线对照](playtest.md#ai-drops)。实机覆盖营地查阅、首战领奖和旅行商人。真人 Steam 房主带旧档复测仍待完成。预览录像沿用[此前的深渊 48 三席局](playtest.md#party-0110)。

## 生成发布包

1. 对照 [ModConfig.json](../ModPackage/WitchCompanion/ModConfig.json)、更新日志、安装说明与工坊正文核对版本。按[贡献指南](../CONTRIBUTING.md)从干净源码提取资料并完成构建、契约、stdio、HTTP 和知识库检查。
2. 在同一 PowerShell 会话执行 `./scripts/package-workshop.ps1 -GameDirectory $game`。脚本只编译和打包，每次创建独立的 `build/workshop/版本-时间戳/`。
3. 核对 `WitchCompanion/` 中的 **17 个文件**。根目录含配置、图标、安装说明、[接入指南](../AGENT_SETUP.md)和项目许可。`Scripts/` 只含 `Entry.dll`，`Setup/` 包含八个脚本、战斗规则、Mono.Cecil 及[许可](../scripts/Mono.Cecil.LICENSE.txt)。
4. [中文 README](../README.md)、[英文 README](../README_EN.md) 和[工坊正文](workshop-page.txt)都只保留最新一版的更新说明和[升级步骤](workshop-install.md#upgrade)。每次发布同步替换这三处的旧版更新段落，历史记录留在 Steam「改动说明」和 [CHANGELOG.md](../CHANGELOG.md)。
5. 正文取自脚本输出的 `创意工坊正文.txt`。正文、更新说明、封面和六张预览都留在上传目录之外。

## GitHub

在 [yuchen-ya/WitchCompanion](https://github.com/yuchen-ya/WitchCompanion) 沿用现有仓库。发布前核对 `git diff --cached --check` 和 `git diff --cached --name-status`，确保新源码及契约测试一并收录。检查本机路径、临时令牌、游戏程序集、资料表、存档、日志、录屏和上传器项目均未混入源码。发布时补上更新日志日期，版本标签使用 `v0.11.1`。

| 附件 | 内容 |
| --- | --- |
| `WitchCompanion-0.11.1.zip` | 仅压缩上面的 `WitchCompanion/`，保留这一层目录。解压后逐文件与工坊上传目录比对。 |
| `WitchCompanion-0.11.1-source.zip` | 从已检查的发布树导出，根目录为 `WitchCompanion-0.11.1/`。解压后核验文档链接，按贡献指南重建并复跑离线检查。 |

<a id="更新现有条目"></a>

## Steam 创意工坊

更新[原条目 3864254483](https://steamcommunity.com/sharedfiles/filedetails/?id=3864254483)。本机 Steamworks 发布工具会核对已安装 Mod 的 `.workshop-id`、当前账号与条目所有者、游戏、可见性和上一版内容。手动上传可用游戏目录下的 `Witch's Apocalyptic Journey_Data\StreamingAssets\Mod Upload Tool\WorkshopUploader.exe` 打开原有 `.modproj`。内容目录只选本次生成的 `WitchCompanion/`。工坊标题沿用「我的朋友很少，我的token很多｜AI 联机队友 (MCP)」，游戏内 `ModName` 保持「我的朋友很少，我的token很多」。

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
- 用旧 AI 档案核对普通奖励与商店的候选、已购解锁和原有构筑。确认职业技能与战斗合成牌不能从备选区移入主牌或通过仓库转交，固定奖励和永久进化牌仍能带入。
- 分别启用和停用 DLC，重启游戏后重新加人，核对卡包和私库候选。跨休息室及续档检查真实和虚拟库存共用每局一张牌、一件遗物的额度。确认取款次数、钱包到账和真实仓库余额。
- 验证三席同时在线时地图转场能解除核验、等待房主时不重复准备。强制弃牌或留牌后核对结束回合只提交一次，并分别记录房主勾选和工具返回时间。
- 发布后核对原条目、版本、可见性、正文、预览顺序、两种语言首页的链接和订阅下载内容。只启用订阅版复查首次准备、添加队友与连接智能体。
