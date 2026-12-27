# MCP 快照字段与离线测量

[接入与行动流程](design.md) · [战斗示例](example-state.json) · [知识库查询](knowledge.md) · [更新日志](../CHANGELOG.md)

从 0.6.0 起，stdio、本机 HTTP 和隔离调试席共用一套精简的返回格式。升级时请同步更新客户端对社交回执、手牌、状态和牌组候选的解析。席位权限、实例号和动作提交参数不变。[服务](../scripts/companion_mcp.py)返回的 `content[0].text` 是无缩进 JSON，解析结果与 `structuredContent` 相同，客户端只需读取一份。

## 先看哪份结果

| 需要的信息 | 调用与返回 |
| --- | --- |
| 初次接入或重连 | 无参数调用 `get_state()`。确认已连接、席位可用后再 `claim_seat()`。只有 `seat_claimed=true` 才能操作。 |
| 下一步行动 | 直接读 `submit_action`、`submit_cards` 或 `wait_for_change` 返回的快照。`decision_ready=true` 时用这次的 `decision_id` 和 `actions`。即使 `timed_out=true` 也要检查返回状态。 |
| 文字或表情的送达情况 | 两个社交工具只回[队列结果](#social)。送达记录见后续快照的 `messages` 和 `recent_emotes`。 |
| 完整构筑、牌堆或公开队友资料 | 分别用 `get_build()`、`get_piles()` 和 `get_teammates()`。后两项须领席，仍受原版界面可见性限制。 |
| 可见事件原文、资料或判定规则 | 用 `get_history()` 查历史，用 `get_definitions(ids)` 批查已知 ID，用 `lookup_game(query)` 按名称或关键词检索。 |

[桥接层](../scripts/companion_bridge.py)先按本席权限筛选，再[整理当前快照](../scripts/companion_compact.py)。每次行动都以当次候选为准。`hints` 按面板和动作提示超频风险、奖励满位、分解和出售等注意事项，不能据此补造候选。快照暂缺时会标记 `snapshot_status=unavailable`，此时只读等待，勿重领、重发。

## 大厅目录

`get_state()`、`claim_seat()` 和换角已提交的回执展开当前可见的职业技能、伙伴祝福和天赋说明。配置和等待回执保留实际配置与全部合法候选，省去其他职业的称号和技能、伙伴候选的祝福效果以及本源天赋的效果文字。需要重新比较时调用 `get_state()`。

- 用 `attribute` 在本席 `preparation.origins` 查本源名称、效果、赠牌和上限。与该处相同的值不在候选中重复。检查 `slot`、`selected` 和可能的 `also_changes`，切换本源可能同时改变另一栏。
- 卡包看 `preparation.packs`、`pack_min` 及开关候选的 `enable`。只提交当前 `kind` 与 `instance_id`，每步核对新配置。领席前或续档没有相应候选时，不能从静态资料推断可选项。
- 大厅不附 `definitions`。`missing` 仍列未收录的 ID。按需批查卡包的 `cards` 和 `relics`。

<a id="social"></a>

## 文字和表情

`emotes` 是当前可发表情的实例号到名称的映射，未领席或无可用项时为 `{}`。同名不同实例可分别发送。实例号重复时排除该号的所有项，缺少有效实例号或名称的项也会排除。按[示例](example-state.json)中的映射，调用 `send_emote` 的参数可写成 `{"emote":{"instance_id":"-7"}}`。冷却或切换角色后使用最新映射。

`send_message` 和 `send_emote` 分别异步排队。以下是表情成功入队的回执示例。

```json
{"status":"queued","request_id":"req7","run_id":"demo","seat":"companion","connected":true,"seat_claimed":true,"decision_id":"demo-b1-c7"}
```

`queued` 只表示入队，可以继续行动。拒绝或过期时检查 `reason`，结果不明勿重发。社交回执不带快照和 `revision`，等待时用上次快照的版本号，避免漏掉并发消息。只有同局、连接正常、仍持席、快照有效且非空 `decision_id` 未变时才可沿用上次已就绪的候选。动作在途时窗口编号可为 `null`。换局后须重新读状态。

<a id="battle"></a>

## 战斗

### 手牌与动作

[示例对局](example-state.json)中，两项 `play_card` 都指向敌人 `m1`。按 `instance_id` 关联同一快照的本席手牌可知，`a1/-101` 需 1 点魔能，`a2/-102` 为 0 费。提交后者时使用[完整的出牌参数](design.md#从读取到一次行动)。

- 仅在同一实例唯一匹配时，`play_card` 才省去与手牌相同的 `definition_id`、`required_power` 和 `cost`。前者标识牌，后两者分别是门槛与预计扣费。保留差异值和 0。手牌可见不代表能打，部分手牌只能 `overclock`。抽牌中即使已有部分候选，仍要等 `decision_ready`。独立的 `Deck` 选牌窗口可先处理。
- 仅当本席手牌的 `instance_id` 由物理牌号、斜杠和 Unity 整数实例号组成时才省略相同的 `card_id`。例中的物理牌号为 `a2`。重抽或变形后界面实例可能改变，出牌始终提交完整实例。弹窗、历史、回执和构筑中的标识按原值使用。
- 即使 `decision_id` 未变，目标也可能改变。按当前 `targets` 对照本席、`allies` 和 `enemies` 的身份及 `relation`，勿默认选首项。连出中断时看 `receipts`、`submitted_count`、`observed_count`、停止原因和弹窗，勿重发整串。

### 定义与状态

大厅以外，普通 `definitions[id]` 只列名称。状态、遗物和职业技能保留简要定义。本席职业技能已有实时名称和效果、同定义无其他用途时，只保留关联的 `related_rules`，无关联规则时省去该条目。冷却、费用和额外代价看实时技能。

- 单位状态保留 `definition_id` 与 `stacks`。与定义相同的 `name` 和 `type` 分别从本帧定义的 `name` 和 `Type` 读取。同一定义至少出现两次，且每项上限均已知且相同时，改在 `definitions[id].upper_bound` 记录一次。上限不同、缺值或缺定义时保留逐项原值。
- 状态省去 `effect` 表示无可用的实时悬停文本。`statuses: null` 表示未知，`statuses: []` 表示已知没有状态，零层状态仍有单独记录。显示用 `effect` 去掉颜色和字号标签，保留数值、图标和比较符。空字符串 `face` 和仅含空字符串的 `tags` 省去。玩家聊天不做此处理。
- 已知 `adventure_id` 与 `run_id` 完全相同时省去前者。续档如有差异会保留。玩家资料的 `id` 与同一对象非空 `instance_id` 相同时省去 `id`。不能据此跨对象匹配身份。

### 近期事件

`recent_events` 最多列最近 6 条可见事件。其中 `visible_change` 只报告[房主相邻采样](../src/Entry/BattleEvents.cs)的净变化。例如下方敌人生命从 78 降到 64，盾值未变，灼烧从 3 层增至 8 层，无力状态消失。

```json
{
  "event":"visible_change","source":"host","seq":42,"round":2,"stage":"player","elapsed_ms":9100,
  "evidence":"host_snapshot","change_source":"unknown",
  "changes":[{"instance_id":"m1","hp":64,"hp_delta":-14,"status_changes":{"buff_burn":[3,8],"buff_weak":[1,null]}}]
}
```

`status_changes` 的值是前后层数，`null` 指该侧没有该状态，0 指状态存在且层数为零。两侧状态都可核对时只列变化项。整表未知、定义 ID 缺失或同侧重复、层数非整数时保留 `statuses_before` 与 `statuses`。变化不能归因给某张牌或与 `damage`、`observed` 累加。用 `get_history(round, battle_number)` 读取对应场次，再按 `(source, seq)` 定位原文。

<a id="deck"></a>

## 牌组与领奖

仅在 `phase=deck`，同一实例和定义的一次移动与一次分解或出售可合成一行。该行没有顶层 `kind`。单项、存在冲突的项、`close_deck` 及其他动作仍直接列出 `kind`。以下是牌组候选片段。

```json
{
  "actions":[
    {"instance_id":"a7","definition_id":"card_1","offers":[
      {"kind":"move_card","destination":"deck"},
      {"kind":"decompose_card","zone":"reserve","price":10}
    ]},
    {"kind":"close_deck"}
  ]
}
```

从 `actions[].offers` 中选一个 `kind` 并沿用所在行的 `instance_id`。例如将备选移入主牌时，`submit_action` 的 `action` 为 `{"kind":"move_card","instance_id":"a7"}`。分解或卖牌须另传该项的 `price`，含 0。上例分解需支付 10 金币。`expected_gain` 只表示预计到账，`deck_blockers` 只说明限制，均不能作为报价。

满位领奖时，先核对已翻开的牌和限制，腾位并关闭牌组后再核对原组实例、空位及新决策。领取后用 `get_build()` 核实实际入组，不能仅凭 `submitted` 确认成功。详见[从奖励页到实际入组](design.md#从奖励页到实际入组)。

## 离线测量

本次用 0.5.5（`d7ed1e5`）和 0.6.0 分别启动 stdio 服务。两版都只传 `--session` 指向各自的临时目录，`get_state()` 无参数。对照使用相同的模拟快照、游戏回执和本机提取表，未启动游戏。数据只代表所列样本，**整局节省 80% 尚未验证**。

用 `mcp==2.3.0` 和 `o200k_base` 统计返回 token 的中位数，包含当次 `hints`。旧版文本含缩进，旧版正文为紧凑序列化的 `structuredContent`。新版文本与正文相同。只读结构化结果的客户端看最后一列。

| 场景 | 样本数 | 旧版文本 | 旧版正文 | 新版正文 | 较旧版文本 | 较旧版正文 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 大厅领席后 `get_state` | 1 | 19,372 | 14,220 | 7,584 | −60.85% | −46.67% |
| 大厅连续配装，每次保留 52 个候选 | 7 | 19,418 | 14,255 | 4,464 | −77.01% | −68.68% |
| 大厅文字入队 | 1 | 19,404 | 14,246 | 84 | −99.57% | −99.41% |
| 大厅表情入队 | 1 | 19,404 | 14,246 | 82 | −99.58% | −99.42% |
| 普通出牌 | 21 | 6,857 | 4,849 | 3,361 | −50.98% | −30.69% |
| 普通等待 | 21 | 6,779 | 4,792 | 3,305 | −51.25% | −31.03% |
| 出牌，含一条 `visible_change` | 629 | 7,443 | 5,213 | 3,567 | −52.08% | −31.57% |
| 等待，含一条 `visible_change` | 629 | 7,363 | 5,155 | 3,510 | −52.33% | −31.91% |
| 22 张牌的稳定牌组页 | 1 | 5,051 | 3,617 | 2,201 | −56.42% | −39.15% |
| 整理牌组，每轮 3 步合计 | 9 | 11,456 | 8,260 | 5,194 | −54.66% | −37.12% |
| 满位领奖，每轮 6 步合计 | 9 | 17,562 | 12,820 | 9,411 | −46.41% | −26.59% |

- 大厅和战斗各有 15 个模拟表情。两次社交入队的新版正文各 216 字节，含文本和对象的完整 SDK `CallToolResult` 各 642 字节。
- 战斗以 `d7ed1e5` 的 `docs/example-state.json` 为底稿，沿用其中 4 条事件。出牌后共 6 条近期事件、7 张手牌、9 个候选、1 名友方和 2 名敌人。用提交前的 `revision` 调 `wait_for_change` 读取同一帧。另用 629 条归档变化事件逐条替换首条事件，构造 629 对出牌和等待样本。这些合成帧不能代表实战事件频率。
- 整理按 `open_deck → move_card → close_deck`。满位领奖按 `get_state → open_deck → move_card → close_deck → choose_reward → get_build`，末步含 15 张起始牌和 23 张当前牌。`get_build` 的返回文本从 2,313 降到 1,728 token，紧凑正文均为 1,728 token。两条路径均未加补查。9 轮整理共 27 次返回，文本合计从 103,083 降到 46,736 token。9 轮领奖共 54 次返回，从 158,052 降到 84,718 token。
- 队友 `instructions` 从 2,024 降到 420 token，14 项工具清单从 2,956 降到 2,144 token，单独计量。上表不含初始化、请求参数、准备调用和客户端封装。各场景调用频率不同，不能平均降幅推算整局成本。

## 离线回归

C# Release 构建为 0 警告、0 错误。`BridgeContracts` 全部通过，stdio 52 项、本机 HTTP 5 项、知识库 2 项测试均通过。[只读探针](playtest.md#recheck)在模拟房主和队友席位上各连续读取 10 次。

[工坊准备检查](../src/Entry/WorkshopSetup.cs)已覆盖同版本缺失 `companion_compact.py` 的情况。即使版本号相同，缺少该脚本时也要[重新准备](workshop-install.md#从-05x-升级)。
