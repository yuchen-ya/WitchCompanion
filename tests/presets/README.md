# 双席流派实机测试

[decks.json](decks.json) 定义每席各 15 张主牌。每个预设从隔离调试档的副本继续，首次进入地图时仅替换两席主牌。保留原有职业、装备、备选牌、金币、生命、难度和敌人。原版洗牌、发牌、判定及联机结算。此方法检查能否操作给定构筑，不衡量自然成型率或通关率。

## 启动

先按[项目说明](../../README.md)准备游戏、静态资料和一个可以继续到地图的双 AI 调试存档。退出调试客户端，确保本机 UDP 7778 空闲。PowerShell 7.2+ 在项目根目录执行。

```powershell
$game = Read-Host "包含游戏 exe 的 Steam 安装目录"
./tests/presets/start.ps1 -GameDirectory $game -Profile build/debug -Match burn -Label burn-01
$session = 'build/inspect/qa-burn-01/build/debug/session'
```

每次使用新标签。脚本仅从项目 build 目录复制两端 SaveData 及续档记录到新的 QA 目录。专用构建通过 Probe.targets 加入 Preset.cs，只允许在隔离双人调试目录中使用。只给原版允许的卡，若卡被 DLC 限制、牌数不合法或回执不一致，应停止该测试。测试牌表可能超出本局所选掉落卡包。正式包不含该入口。

分别为两个模型启动下列 stdio MCP 服务，各自领取席位并准备。会话目录用相同的绝对路径。正式玩家客户端不能用调试房主席位。

```powershell
uv run --python 3.12 --script scripts/companion_mcp.py --session $session --seat host
uv run --python 3.12 --script scripts/companion_mcp.py --session $session --seat companion
```

进入地图后核对两份 `preset-*.json` 的 run_id、match 和 applied=true，并在 get_state 核对双方实际主牌。房主选择遭遇，双方各自操作。若只测试经营，可在进入战斗前结束。不要在桥接层写入出牌或移除顺序。

| Match | 房主席 | 队友席 | 验收要点 |
| --- | --- | --- | --- |
| burn | 降临者焚毁 | 联机护盾 | 主动选择焚毁、超魔进度与仪式结算，双方护盾变化 |
| spells | 法术序列 | 时之笼 | 新生成的法术实例、使用结果，入笼与钟声清空 |
| counter | 唤神 | 反击 | 神启累积及宣告，受伤叠反击、敌方行动时释放 |
| blood | 流血 | 金币 | 乘算和触发流血，铸金、花费与余额 |
| fire | 灼烧 | 治疗 | 灼烧层数及后续联动，恢复生命与状态变化 |
| arcane | 法术序列 | 复还 | 素材图标、可生成法术、复还层数与弃牌 |
| shop | 元素混合起手 | 血鬼混合起手 | 双方主牌均有 3 张法杖敲头，按实例追踪移动、付费销毁和商店出售 |

## 复核

```powershell
uv run --python 3.12 tests/presets/report.py --session $session
uv run --python 3.12 tests/presets/report.py --session $session --battle-number 10
uv run --python 3.12 tests/check_adventure.py --session $session
```

数字 10 仅为示例，取本次新打的 battle_number。报告核两席装载牌表、跨席身份、出牌提交与对应观察、焚毁和原版结局，并单列当前主牌的变化。旧档可能带有相同冒险的多场战斗，不能重复计算。具体机制仍需结合实时状态和事件时间线逐项验证。见[实测记录](../../docs/playtest.md)。
