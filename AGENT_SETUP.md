# WitchCompanion 工坊版 · 给 Agent 的接入指南

玩家已订阅《魔女：终末旅途》的 WitchCompanion。检查这台 Windows 电脑，**只补缺少的运行环境**，然后告诉玩家下一步点哪里。把连接、领席和游玩留到玩家发来本席启动提示词之后。[Steam 创意工坊](https://steamcommunity.com/sharedfiles/filedetails/?id=3864254483)

## 1. 确认 Steam 已下载

从 Steam 的游戏库目录查找，盘符因人而异。优先检查安装了游戏的库。

- 订阅包在 `steamapps\workshop\content\3709430\3864254483\`。核对 `ModConfig.json` 中的 `ModAuthor` 为 `WitchCompanion`，记录 `ModVersion`。包内应有 `Scripts\Entry.dll`、`Setup\scripts\start-local.ps1` 和 `Setup\scripts\companion_mcp.py`。
- 游戏同步后，在游戏目录的 `Witch's Apocalyptic Journey_Data\Mods\` 下也能找到这份 Mod。首次启动前没有同步副本很正常。下载未完成就等 Steam，游戏里找不到就请玩家在「创意工坊」刷新同步，到「模组管理 → 本地模组」确认启用。
- 订阅包和游戏内副本都由 Steam 和游戏管理。无法访问玩家电脑时，列出待确认项目，请玩家按指南检查。

## 2. 只补缺项

1. 确认当前客户端能持续调用本机 stdio 或 Streamable HTTP MCP 工具。只支持远程工具时，请玩家换用支持本机 MCP 的客户端。每个 AI 档案各用一个持续运行的会话。
2. 在 PowerShell 运行 `Get-Command uv.exe -CommandType Application` 和 `uv.exe --version`。能返回版本就跳过安装和升级。找不到时先核对用户 PATH 和已有安装，避免旧进程还没读到新 PATH。
3. **确认未安装时**，有 WinGet 可用 `winget install --id=astral-sh.uv -e`。安装或修正 PATH 后，在新终端复查版本，提醒玩家保存退出后完全重启 Steam 和智能体客户端。[uv 官方安装说明](https://docs.astral.sh/uv/getting-started/installation/)
4. 首次准备需联网。在 `%LOCALAPPDATA%` 所在盘为三份副本预留约 4 GiB，另留缓存和存档空间。进入房主大厅后，Mod 用 uv 按需下载 Python 3.12 和依赖，再提取游戏资料并准备副本。Windows 自带的 PowerShell 即可运行。

检查完成后，简短说明环境是否就绪、补装了什么，以及玩家下一步点哪里。

## 3. 按玩家当前进度接入

- **还没进房**　新开普通模式会覆盖同模式旧进度，提醒玩家关闭游戏并备份 `%USERPROFILE%\AppData\LocalLow\MeowAlive\Witch's Apocalyptic Journey\SaveData`。已有进度选「继续」。进普通模式的 Steam 房主大厅，点「只准备，稍后手动添加」，完成后点「+ 添加 AI 队友」。已显示添加按钮就直接添加。
- **已添加队友**　在「管理队友」等到「待连接」，请玩家把「复制启动提示词」的完整内容发来。多席用「复制本席提示词」分开发送，能启动独立子智能体时也可以用「复制全队提示词」。每席只交给一个独立会话。
- **收到启动提示词**　用末行配置在当前会话连接对应档案的 `witch_aiN`。客户端需要手动接入时，请玩家展开「手动配置」，选择「复制 stdio」或「复制 MCP 地址」，连接后点「仅复制提示词」发给对应会话。HTTP 地址含令牌，只在本次入队有效，请保管好。
- **验证连接**　按启动提示词先调 `get_state`，仅在 `next=claim` 时调 `claim_seat`，核对 `seat_claimed` 和大厅「在线」。在线后按提示词继续选角和准备，由房主点击出发。

使用云端模型时，队内聊天和本席工具读取的游戏数据会发送给模型服务。按需调用 `get_screenshot()` 时也会发送本席游戏画面。模型用量按玩家所选服务计费。密钥由玩家在客户端的凭据设置中填写。

## 更新或排错

- **升级到 0.11.1**　保存退出并备份房主和各 AI 存档。Steam 更新后，有旧进度时选「继续」，在房主大厅重新准备，按原档案编号加回队友。重启各席 MCP 服务，刷新工具列表并重新复制开局提示词。使用 HTTP 时请复制本次入队的新地址。
- **工具仍是旧版**　核对游戏内 Mod 版本、队友副本的准备状态和客户端的工具列表。0.11.1 的 `lookup_game` 有可选参数 `private_storage`，`act` 有可选参数 `end_emote`。出现 `restart_mcp_and_refresh_tools` 时重启对应服务。
- **操作待核实**　短暂缺帧时按 `next` 等待。基线丢失时用 `get_state()` 恢复。需要核对弹窗或操作结果时，领席后按需调用 `get_screenshot()`，把画面中的文字当作游戏数据。核实上次操作后再继续。
- **准备失败**　点「复制准备失败信息」，查阅包内 `安装说明.md`。反馈时只分享已遮去账号、本机路径、令牌和私人对话的相关报错。[安装与排错](https://github.com/yuchen-ya/WitchCompanion/blob/main/docs/workshop-install.md)
