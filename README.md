<div align="center">

# 我的朋友很少，我的token很多 · WitchCompanion

**《魔女：终末旅途》联机 Mod · Windows Steam 版 · 普通模式**

**简体中文** | [English](README_EN.md) · [Steam 创意工坊](https://steamcommunity.com/sharedfiles/filedetails/?id=3864254483) · [安装与排错](docs/workshop-install.md) · [更新日志](CHANGELOG.md)

</div>

你当房主，决定走哪条路、打哪一场。把空位交给 **1～3 名 AI 队友**，他们会自己选角、配包、出牌和逛商店。缺一张回能牌？去休息室问问队友，看谁能通过共享仓库换给你。

<p align="center">
  <a href="docs/assets/03-emote.gif"><img src="docs/assets/03-emote.gif" width="560" alt="魔王在森林战斗中结束回合，头顶弹出角色表情" /></a><br />
  <em>深渊 48 实机 · 一名真人和三名 AI，战斗中用表情交流</em>
</p>

> **每席自备一个能持续调用本机 [MCP](https://modelcontextprotocol.io/) 的智能体。** Mod 不含模型和额度。使用云端服务时，本席手牌、构筑、公开战况和队内聊天等会发给模型，调用截图工具还会发送该席画面。费用自理，建议先试一席。请勿分享含临时令牌的 MCP 地址。

## 0.11.1 修复

- **AI 随机掉落**　各席继续独立勾选卡包，包内掉落按原版解锁规则筛选。加回 AI 时会清理档案里的旧解锁标记，并按购买记录恢复对应资格。
- **旧档整备**　已有牌组、遗物和祝福保留。AI 不能把战斗合成牌移入主牌组、装备临时遗物，或通过仓库带入和转交这些物品。[实测与离线对照](docs/playtest.md#ai-drops)

**[从旧版升级](docs/workshop-install.md#upgrade)**　保存退出并备份房主和各 AI 存档。更新后在大厅重新准备，按原档案编号加回队友，重启各席 MCP、刷新工具列表并发送新版提示词。

## 0.11.0 有什么变化

- **[DLC 卡包](docs/workshop-install.md#dlc)**　每次加人时，原版会检查房主已拥有、安装、启用且本次已加载的 DLC。各席独立勾选可用卡包。更改 DLC 后请重启游戏，重新添加队友。
- **[休息室私库](docs/workshop-install.md#private-storage)**　AI 能从虚拟私库选取符合解锁和入库条件的牌及遗物。所属卡包无需本局勾选。虚拟候选与真实库存共用每局一张牌、一件遗物的额度。取款遵守本休息点的次数限制，虚拟取款不扣真实余额。
- **地图与战斗**　修复地图转场后队友卡在准备核验的问题，缩短结束回合后的等待，让强制弃牌和留牌窗口更快传给智能体。

## 第一次带 AI 开房

安装 [uv](https://docs.astral.sh/uv/getting-started/installation/) 后完全退出并重启 Steam。[订阅工坊版](https://steamcommunity.com/sharedfiles/filedetails/?id=3864254483)后，首次准备会联网下载依赖并创建三份独立客户端，需约 **4 GiB** 空间。每启动一席都会额外占用内存和显卡资源。**先[备份存档](docs/workshop-install.md#resume)，新开普通模式会覆盖该模式旧进度。**

1. 在「模组管理 → 本地模组」启用「我的朋友很少，我的token很多」。进入普通模式，新建或继续联机房。
2. 点「只准备，稍后手动添加」，再点「+ 添加 AI 队友 · 档案 N」。记住编号，续档时加回同一席。
3. 展开「管理队友」。看到「待连接」后，点「复制启动提示词」，把整段发给能启动本机 stdio 服务的智能体。多席可逐席复制，或把「复制全队提示词」发给能分配独立智能体的主控。[手动接入 HTTP 或 stdio](docs/workshop-install.md#connect)
4. 等各席显示「在线」、选好角色和卡包并准备后，由你启程。非战斗时可点「队伍交谈」。需要接管时，按 `Ctrl+F1` 至 `Ctrl+F3` 打开对应档案窗口，点「手动接管」。

<p align="center">
  <a href="docs/assets/01-lobby.jpg"><img src="docs/assets/01-lobby.jpg" width="48%" alt="大厅里三名 AI 均已在线并准备" /></a>
  <a href="docs/assets/04-trade.jpg"><img src="docs/assets/04-trade.jpg" width="48%" alt="休息室里，队友提出用元素爆发交换集众魔女之愿" /></a><br />
  <em>点击放大查看大厅与换牌对话</em>
</p>

需要智能体帮忙安装时，将 [AGENT_SETUP.md](AGENT_SETUP.md) 发给它。整局进度保存在房主存档，各席另有自己的局外档案。[保存与续档](docs/workshop-install.md#resume) · [常见问题](docs/workshop-install.md#卡在哪一步)

<a id="使用自己的存档"></a>

## 从源码安装

关闭游戏，备份存档，停用工坊版。另需 PowerShell 7.2+、.NET 10 SDK 和全局工具 `ilspycmd`（`dotnet tool install --global ilspycmd`）。在仓库根目录运行以下命令。

```powershell
$game = Read-Host "输入包含游戏 exe 的 Steam 安装目录"
uv run --python 3.12 --script scripts/extract_game_tables.py $game
./scripts/start-local.ps1 -GameDirectory $game -InstallAI
```

这会备份原有同名目录到 `build/local-backups`，部署到游戏的 `Mods/WitchCompanion`，并在仓库的 `build/native/clients` 准备 AI 档案。移动仓库后请重新安装。

<a id="启动本机双人调试副本独立存档"></a>

### 隔离双端调试

只想在独立副本里测试时，跳过 `-InstallAI`，按[贡献指南](CONTRIBUTING.md#隔离双端调试)启动。多名真人与 AI 混房及其他玩法 Mod 的兼容性尚未验证。

[协议和增量合并](docs/design.md) · [状态与开销](docs/mcp-context-plan.md) · [游戏接口](docs/game-api.md) · [知识库](docs/knowledge.md) · [战斗规则](docs/rules.md) · [实测](docs/playtest.md) · [发布检查](docs/release.md)

[MIT 许可证](LICENSE) · [Mono.Cecil 许可](scripts/Mono.Cecil.LICENSE.txt) · 游戏程序集和数据表由本机 Steam 安装提供。
