# 我的朋友很少，我的token很多 · 创意工坊与开源发布指南（v0.5.1）

[工坊正文](workshop-page.txt) · [订阅者安装说明](workshop-install.md) · [封面](../ModPackage/WitchCompanion/Icon.png) · [实测范围](playtest.md) · [更新日志](../CHANGELOG.md)

## 首发建议

**0.5.1 建议先以 Steam 私有作品完成一轮完整订阅验证，通过后再切公开测试版，并同步推送 GitHub 开源仓库。**

私有验证重点：在没有手动开发版的干净环境中完成工坊订阅 → 进普通模式大厅点击「一键准备并补满 AI 队友」→ 分别用「复制 MCP 地址（HTTP）」与「复制 stdio」连接 AI → 完成一场战斗、领奖、正常退出与续档 → 再验房主带三名 AI 的大厅移除/重加与续档。确认无阻断问题后再公开。真人好友混房与其他玩法 Mod 兼容性暂不列为正式支持项。

---

## 一、生成 Steam 创意工坊发布包

在项目根目录用 PowerShell 7.2+ 运行（开发构建环境见[首页](../README.md#使用自己的存档)）：

```powershell
$game = Read-Host "输入包含游戏 exe 的 Steam 安装目录"
./scripts/package-workshop.ps1 -GameDirectory $game
```

脚本会在 `build/workshop/0.5.1-<时间戳>/` 下新建一份白名单打包目录：

- 上传时**只选其中的 `WitchCompanion` 文件夹**，`创意工坊正文.txt` 在它同级外部。
- 不要把仓库根目录、开发安装目录、`build/native` 或游戏副本交给上传器（上传器会递归收集文件）。
- `WitchCompanion` 包内清单：
  - `ModConfig.json`（游戏内 `ModName` 保持 `我的朋友很少，我的token很多`，`ModVersion` 为 `0.5.1`，`ModAuthor` 为 `WitchCompanion`）
  - `Icon.png`（< 1 MiB）
  - `安装说明.md`（由 `docs/workshop-install.md` 复制）
  - `Scripts/Entry.dll`
  - `Setup/scripts/` 下的 7 个准备与运行脚本
  - `Setup/lib/Mono.Cecil.dll` 与 `Setup/lib/Mono.Cecil.LICENSE.txt`（MIT，用于 Windows 自带 PowerShell 隔离副本存档，让玩家免装 .NET SDK / `ilspycmd`）
  - `Setup/docs/rules.md`
- 游戏本体、原版程序集、用户存档与提取的数据表均不打包，由玩家本机在首次准备时生成于 `%LOCALAPPDATA%\WitchCompanion`。

### 使用游戏自带上传器

1. 登录 Steam，在游戏属性中浏览本地文件，运行 `Witch's Apocalyptic Journey_Data\StreamingAssets\Mod Upload Tool\WorkshopUploader.exe`（App ID `3709430`，对应[本游戏创意工坊](https://steamcommunity.com/app/3709430/workshop/?l=schinese)）。
2. 点击「选择 Mod」，选中上一步生成的 `WitchCompanion` 文件夹。**首发确认「创意工坊条目 ID」为空**，不带旧 `.modproj`。
3. 在「内容」填入：
   - **创意工坊标题（推荐方案 A）**：`我的朋友很少，我的token很多｜AI 联机队友 (MCP)`
     （游戏内 `ModConfig.json` 保持简洁名称 `我的朋友很少，我的token很多`，避免列表截断并保持 `ModName.ModAuthor` 稳定。）
   - **创意工坊描述**：全文粘贴同级的 `创意工坊正文.txt`。
4. 「媒体与标签」核对主图 `Icon.png`，标签建议选「工具」与「中文」。建议追加 4～5 张遮去账号与私密聊天的实机截图（大厅一键准备与管理面板、四人战斗与表情、队伍交谈、选卡包/整备厅、三步接入示意图）。「项目与依赖」留空，不要把 `uv` 或外部模型填作工坊作品 ID。
5. 「发布」页首次测试先切为 **私有**。更新说明可填：
   > v0.5.1 测试版。AI 发送文字和原版表情时分别排队，等待送达不再耽误准备、购物或出牌。等待队友时也能收到新表情提醒。战斗中仍只允许表情。
6. 确认协议并点击上传，妥善保存返回的作品链接、数字 ID 与 `.modproj`（切勿提交进 Git）。后续更新时先递增 `ModVersion` 并重新打包，把 `.modproj` 带入新生成的 `WitchCompanion` 目录核对条目 ID 后再上传。

---

## 二、GitHub 开源发布前自检

1. **务必使用干净提交历史推送（重要）**：
   - 本地早期历史包含原 `WitchMod-Selene-Dynamic` 的旧素材目录（`out/selene-reference/` 等）。开源前请创建全新的干净仓库（建议仓库名 **`WitchCompanion`**），用 orphan 初始提交仅纳入当前纯净源码与文档，**切勿把旧历史 `push` 到公开仓库**。
2. **确认入库内容边界**：
   - 应入库：`README.md`、`README_EN.md`、`LICENSE`（MIT）、`CHANGELOG.md`、`CONTRIBUTING.md`、`.gitignore`、`docs/`（不含被忽略的 `docs/sky-host.md`）、`scripts/`、`src/Entry/`、`ModPackage/WitchCompanion/ModConfig.json`、`ModPackage/WitchCompanion/Icon.png`、`tests/`。
   - **绝不入库**：`AGENTS.md`、`docs/sky-host.md`、`reference/game-data/`、`build/`、`*.dll`、`*.pdb`、`*.sav`、`*.modproj`、`ai-root.txt`、`.workshop-id`、任何包含本机路径或密钥的文件。
3. **开源后回填链接**：
   - 创建 Steam 创意工坊条目与 GitHub 仓库后，把公开链接分别回填到 [docs/workshop-page.txt](workshop-page.txt)、[README.md](../README.md) 与 [README_EN.md](../README_EN.md) 中。

---

## 三、订阅回归与本地复核清单

### 离线构建与自动化测试

在干净源码目录中设置 `$game` 并执行：

```powershell
uv run --python 3.12 --script scripts/extract_game_tables.py $game
./scripts/build.ps1 -GameDirectory $game
dotnet run --project tests/BridgeContracts --configuration Release
uv run --python 3.12 --script tests/test_companion_mcp.py -v
uv run --python 3.12 --script tests/test_local_mcp.py -v
```

### 0.5.1 订阅实机回归要点

- 关闭游戏，备份真人和 AI 存档；确认已将旧手动版 `Mods/WitchCompanion` 移出游戏 `Mods` 目录。
- 从工坊下载启用后进入普通模式房主大厅，验证**大厅内一键准备**能在仅有 `uv`（无需手动开 PowerShell 7 / .NET SDK / `ilspycmd`）的环境下顺利生成 3 份隔离副本并写入 `workshop-ready.txt`。
- 验证「管理队友」的四种复制按钮：
  - 「复制 MCP 地址」正常拉起 `127.0.0.1` 端点并复制，移除席位或退出游戏后端口自动关闭，且地址未出现在宿主日志；
  - 「复制启动提示词」「复制 stdio」「复制全队开局指令」内容完整无乱码。
- 验证换角名牌、移除已准备席位后重加、战斗中不暴露房主手牌、`Ctrl+F1/F2/F3` 切换窗口、打完一战领奖回图后正常退出并按原编号续档。
- 验证 AI 发言后能立即准备或购物，战斗中发表情不打断连出，入战前未送达的文字不会在战后补发。
- 更新 Mod 版本后重进大厅，确认触发重新准备且 `%LOCALAPPDATA%\WitchCompanion\build\native\clients\ai1..3\SaveData` 原有档案完好保留。

---

## 四、历史阶段本地验证摘要

- **0.4.0 本地验证**：Release 零警告零错误，8 组 C# 契约检查及 36 项 MCP 测试通过；隔离副本在含空格与中文路径完成工坊准备、提取 226 张表并建立 3 份客户端，重复准备后三份测试存档字节一致。对 14 份双端历史战斗快照按 `o200k_base` 计数，结构化状态正文从 167,351 tokens 降至 62,813 tokens（减少 62.5%；不含系统提示、工具定义与模型输出）。
- **0.3.1 修复后补测**：Steam 房主带 3 名 AI 完成换角、窗口切换、首战领奖、正常退出与续档回到第 2 层地图；移除已准备中间席后空位清空且其余两席保持准备（对应旧版手动安装，0.5.1 需按工坊订阅路径复测）。
- **0.3.1 早期与 0.2.x 实测**：Steam Build `27595138` 下完成四席战斗、整备厅进食（各 +44 上限）、共享仓库互换卡牌与遗物、装备排序与失败结算；隔离双 AI 通关普通模式难度 1 教廷线与魔王城线。完整记录见 [docs/playtest.md](playtest.md)。

## 扩大支持范围前

若后续计划正式宣称支持好友混房，需分别用 `2 真人 + 2 AI`、`3 真人 + 1 AI` 及 `4 真人无 AI` 验证邀请、满席、准备、模组差异弹窗、出战与续档，并补测非空私人仓库取物及多遗物同事件触发顺序。
