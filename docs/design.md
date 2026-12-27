# AI 队友如何看局、交流和行动

[启动说明](../README.md) · [产品目标](goals.md) · [知识库](knowledge.md) · [原版接口](game-api.md) · [验收进度](playtest.md) · [MCP 快照字段与测量](mcp-context-plan.md)

## 接入与权限

[原版房主模式](game-api.md#native-room)由真人从 Steam 开房。工坊版以 `%LOCALAPPDATA%\WitchCompanion` 为工作目录，源码版以仓库根目录为工作目录。三个 AI 档案分别使用 `build/native/session/ai1`、`ai2`、`ai3` 会话目录。`host` 固定是真人房主的概况，`companion` 固定是本席。房主发布的快照省略手牌、选牌和操作候选。其他玩家出现在原版队伍信息中。房主不消费外部指令，交谈面板只覆盖本机房主和 AI。

### 本机传输方式（stdio 与 Streamable HTTP）

- **stdio MCP（默认）**：由外部智能体直接拉起 `scripts/companion_mcp.py`，适合常规 `mcpServers` 配置与多智能体脚本分发。
- **本机回环 HTTP MCP（`--local-http <slot_session>`）**：在 Steam 房主大厅「管理队友」点击「复制 MCP 地址」时，由 `McpLink` 按需拉起 `companion_mcp.py --session <aiN> --local-http <32位会话ID>`，仅绑定 `127.0.0.1` 随机端口与 32 字节随机令牌路径，不接受代理头与 WebSocket。该端点单席互斥（`max_sessions=1`），无状态请求空闲 90 秒后自动释放控制权；房主移除席位、关闭 stdin 管道或退出游戏时自动终止，且绝不向宿主日志打印地址。

隔离双端调试时，原版 KCP 在本机回环地址连接两个独立游戏副本。每端在 Unity 主线程采集本席状态，通过 `build/session` 下的 JSON 文件与本机 MCP 服务交换快照、请求和回执。MCP 支持 stdio 与本机回环 HTTP，智能体负责持续观察和决策。Mod 不内置模型，也不替玩家决定出牌策略。

```powershell
uv run --python 3.12 --script scripts/companion_mcp.py
```

默认参数是 `--seat companion --session build/session`。队友服务只能操作队友本人。不接受请求指定执行人。真人开房、准备自己的角色、选择遭遇和出发。战斗目标另由各席按原版规则指定。

### 工具结果与按需查询

当前源码的 stdio、本机 HTTP 和隔离调试席都使用同一套[快照字段](mcp-context-plan.md)。工具结果中的 `content[0].text` 是无缩进 JSON，解析后与 `structuredContent` 相同。客户端选取其中一份即可。

行动和等待回执带最新候选，`hints` 按当前阶段或动作提供提示。`get_state()` 无参数，在大厅会重新展开当前可见的职业、伙伴和天赋说明。大厅不附 `definitions`。用 `get_definitions(ids)` 批查静态资料，用 `get_build()` 读本席完整构筑，用 `get_history()` 查可见事件原文。文字和表情只回队列结果，见[聊天、接管与恢复](#聊天接管与恢复)。

<a id="host-debug"></a>

### 房主调试

仅隔离双端支持房主调试，普通隔离房默认关闭。需要代操作房主时，由真人在非战斗时展开「队伍交谈」并点「房主交给 AI」，再为房主单独连接一个 MCP 服务。

```powershell
uv run --python 3.12 --script scripts/companion_mcp.py --seat host
```

独立的[双 AI 调试局](../README.md)通过 `-DebugPair` 授权，使用回环 UDP 7778。两席均需加 `--session build/debug/session`，以免连到普通房。

房主服务也要先读取并领取席位，按房主自己的 `actions` 行动。获授权的房主服务只看房主这席手牌。只有该服务可能收到 `choose_encounter`，按候选给出遭遇的 `instance_id` 和 `targets` 中的空节点 `target_id`。点「亲自操作」可撤销授权。两个服务独立领取、释放和提交，各自的 `decision_id` 不通用。

## 从读取到一次行动

1. 调用 `get_state()`，确认 `connected` 和 `seat_available`，核对 `run_id`、`battle_id`、`seat`。`seat` 指向 `host` 或 `companion` 中的本席状态，另一字段只提供队友概况。
2. 用 `claim_seat()` 领取当前席位。确认 `seat_claimed`，读取 `actions` 和 `decision_id`。没有候选时用 `wait_for_change(after_revision, timeout_seconds=20)` 等待，超时可设 0 到 60 秒。等待不会暂停游戏。
3. 从当前候选中选一个动作，调用 `submit_action(decision_id, action)`。只传 `kind` 及该动作需要的 `instance_id`、`target_id`、`instance_ids`、`price`。牌面费用、定义和整张目标列表属于观察数据，无需回传。
4. 每次行动后直接读取回执中的本席状态、队友概况、近期事件和新候选。`decision_ready=true` 时用返回的 `decision_id` 和 `actions` 继续决策。用 `get_history()` 回看本场可见事件，可按回合筛选。结束时调用 `release_seat()`。

遇到 `snapshot_status=unavailable`，本次暂时读不到快照，控制权归属未知。暂停写操作，等状态恢复后先核对上次动作，不要重新领席或重发请求。

两端同局在线时，`connected` 为真。若队友已进入战斗等待，自己仍在事件页，`synced` 暂为假，队友数据未知，双方不能聊天。此时仍可领取本席并按 `actions` 结束当前事件。等待方不能代点。进入 `joining` 即禁聊，战斗序号在原版确认开战后才递增。

例如[模拟对局](example-state.json)中房主在本回合第 1.38 秒打出魔能屏障，当前魔能为 0。队友手中两张法杖敲头，`a1/-101` 需 1 点魔能、造成 5 点伤害，`a2/-102` 为 0 费、造成 7 点伤害。若决定用后者攻击 6 血的 `m1`，则向 `submit_action` 传入以下参数。

```json
{
  "decision_id": "demo-b1-c7",
  "action": {"kind": "play_card", "instance_id": "a2/-102", "target_id": "m1"}
}
```

`revision` 表示快照版本，`decision_id` 标识一次行动窗口。房主刚打出别的牌且指定目标仍有效时，原计划可能仍可提交。目标已死、具体实例离手或费用变化时，桥接会在提交前复核。不会补选首个敌人，也不会撤回已经出手的攻击。

| 回执 | 怎么继续 |
| --- | --- |
| `ok` | 席位操作已处理，核对当前状态。 |
| `queued` | 文字或表情已写入本席队列，尚未确认送达。继续行动，不要重发。 |
| `submitted` | 已向原版提交。先读本次返回的 `recent_events` 与实时数值，仍有延迟效果时继续观察。 |
| `partial` | 连出中途停止。检查 `submitted_count`、每张的 `receipts`、`reason` 和当前状态。已出牌不撤回，未确认的请求不要重发。 |
| `stale` | 旧窗口、价格或目标失效。按返回的状态和当前候选重新决策。 |
| `rejected` | 核对权限、候选和参数，不要照原样重发。 |
| `unconfirmed` | 结果尚不明确。请求等待约 3 秒仍无确认也可能返回此状态。不要自动重试，先看历史与两端画面。 |

### 减少重复读取

`snapshot_status=unavailable` 表示暂时缺少可靠快照，操作候选关闭，本席归属可能为 `null`。用 `wait_for_change` 继续只读等待，不据此重领或重发。等待超时仍然没有数据时继续保持禁写。原版明确断开、接管或换局时立即收回旧操作权限。旧操作因切换界面失效时，若能核对决策编号，`previous_phase` 给出此前的界面，`phase` 给出最新界面。

先看回执的 `status`，再看同一份快照。战斗中的 `recent_events` 最多列最近 6 条事件。用 `host`、`companion` 和 `enemies` 核对即时数值。回看更早记录或战后复盘时调用 `get_history`。出牌效果仍可能在联机同步中。

| 需要的信息 | 怎么拿 |
| --- | --- |
| 下一步能做什么 | `decision_ready=true` 时直接看 `actions`。抽牌过程中即使已有部分候选，`hand_ready=false` 仍会让它暂为假。独立的 `Deck` 选牌窗口可先处理。 |
| 真人接下来打了什么 | 把最新的 `revision` 传给 `wait_for_change` 的 `after_revision`，保持默认的 `until_decision=false`。 |
| 只等本席再次能操作 | 同一等待工具加 `until_decision=true`，跳过无操作的中间状态。超时仍返回最新快照，标有 `timed_out=true`。 |
| 本席完整构筑 | 调用 `get_build()` 读取 `current_build`、`starting_build` 和 `enabled_packs`。 |
| 本席普通牌堆 | 领席后调用 `get_piles()`。`draw` 按实例编号排序，`used` 按已用牌界面顺序返回。只列此时能浏览的牌堆。 |
| 其他玩家的公开资料 | 领席后调用 `get_teammates()`，查看顶栏可打开的状态面板及对应定义。 |

**结束回合并等下一次决策**　假设模型在[示例对局](example-state.json)中决定直接结束回合，下面的 JSON 是一次 `submit_action` 的完整参数。实际使用时换成当前的 `decision_id`。

```json
{
  "decision_id": "demo-b1-c7",
  "action": {"kind": "end_turn"},
  "wait_ms": 10000
}
```

若返回的 `decision_ready=true`，用这份结果核对阶段、回合和手牌。若仍在等真人或敌人行动，可继续等待。假设刚返回的 `revision` 是 57，向 `wait_for_change` 传入以下参数即可，无需再发 `end_turn`。

```json
{"after_revision": 57, "until_decision": true, "timeout_seconds": 20}
```

新消息、对方的新表情、重开请求、换局、断连或失去席位都可能提前结束等待。自己的回显不会唤醒 `until_decision=true` 的等待。出牌后自动等待抽牌和连出期间，收到问候或表情不会打断动作。失去控制时停止提交。等待不会暂停真人。

**等待时长。** `submit_action` 和 `submit_cards` 都接受顶层整数 `wait_ms`，范围为 0 到 10000 毫秒。它只限制提交后的额外观察。传 0 会在确认后立即返回。连出期间仍持有本席写锁，逐张等待回执和复核，末尾观察时才释放写锁。

省略 `wait_ms` 时，`play_card`、`use_skill`、`choose_cards`、`overclock` 和连出最后一张后最多观察 2 秒。本席结束行动或离开当前回合时会停止自动等待。`choose_reward` 的翻面和结算最多观察 3 秒，开关牌组、移牌、分解和铭刻选牌最多观察 2 秒。其余动作默认确认后即返回。跨阶段等待可显式指定时长。超时只停止观察，不撤回或重发操作。

**计时字段。** 读到匹配回执才有 `ack_ms`，从本机写出命令开始计时，连出时记录在各张牌的 `receipts` 中。只有进入提交后的观察才有 `followup_ms`，传 `wait_ms=0` 时省略。两个字段均不含模型思考时间。详见[实测对照](playtest-history.md#latency)。

### 一次指定多张牌

单张继续用 `submit_action`。已决定好整串时，可将以下形式的参数传给 `submit_cards`。示例假定当前候选中有两张本席可打的牌，第一张无目标，第二张指定敌人 `e0`。

```json
{
  "decision_id": "当前窗口编号",
  "cards": [
    {"instance_id": "第一张手牌实例"},
    {"instance_id": "第二张手牌实例", "target_id": "e0"}
  ]
}
```

每次指定 2 至 8 张，全部须在最初的 `play_card` 候选中。不能提前指定还没抽到的牌，不能夹带技能、超频、二次选择或结束回合。顺序和每张牌的目标均由模型指定。整串先校验一次，有无效项时一张也不发。提交第一张后，每一步都要有本席对应的 `observed`、新的操作编号及可用的手牌输入。抽牌时 `hand_ready` 可能暂为假，其他演出可与出牌并行。

后续每张按最初指定的实例、牌面、费用门槛和目标复核。等待下一张超过 2 秒，或出现选牌、请求未确认、换回合、失去控制等情况时，停止余下操作。不会给真人锁回合。若收到 `partial` 且 `selection=Burn`，从新窗口用 `choose_cards` 选择要焚毁的牌，随后重新决策。

生命或最大生命降至零、进入复活或失去行动权时，连出会暂停。即使在两次读取之间已经复起，旧序列也会停止。`observed_count` 为已观察到执行的张数。单张和逐张回执里的 `effect_status` 为 `observed` 或 `unknown`。超时后只有同席同战的请求、出牌实例与提交及观察事件能对应时，才用 `receipt_source=battle_history` 补认。结果未知时先查 `get_history`，不重发。出牌候选的 `seal.definition_id=enchtag_16` 是手牌已显示的鬼牌铭刻，连出前逐张核对。

## 可用动作

表中为 `action.kind`。实际支持范围以当前席位和界面返回的候选为准。下表不代表各个界面已完成实测。

`phase=deck` 下的 `actions` 可能同时包含普通候选和带 `offers` 的行。遇到 `actions[].offers` 时，从中选一个 `kind`，沿用所在行的 `instance_id`。移动只传这两项，分解或出售另传所选项的 `price`（含 0）。不要提交整行或 `expected_gain`。见[牌组示例](mcp-context-plan.md#deck)。

| 时机 | 动作 | 要点 |
| --- | --- | --- |
| 大厅与地图 | `choose_career`、`configure_build`、`ready`、`map_ready` | 选择本席职业、构筑和准备状态。 |
| 战斗 | `play_card`、`use_skill`、`end_turn` | 使用本席实例。给出 `targets` 时必选其中一个 `target_id`。结束仅提交自己的回合。 |
| 超频协议 | `overclock` | 从当前魔能不足的手牌选 `instance_id`，有 `targets` 时还要选目标。每次只触发一次尝试，可能致死。`power_gain` 与 `base_hp_cost` 是所有已装备协议的合计基础值。`cost` 是正常打出这张牌的预计花费。收到 `overclock` 事件后按 `hp_delta`、`power_delta` 和最新状态重新决策。 |
| 房主确认重开后 | `consent_restart` | 只有同场队友能选择同意原版重开请求。房主 AI 没有发起重开的动作。上场记录归档，新战斗重新编号。 |
| 插入选牌 | `choose_cards`、`deselect_card` | `selected_ids` 按点击顺序列出已选牌。撤选只接受对应撤选候选的 `instance_id`。从 `instance_ids` 中追加 `min` 至 `max` 张不同的牌并提交。`early_finish` 允许少选时，传空数组会提交当前选择。确认后无法撤回。`selection_cards` 只列本次可见选牌，按实体标识去重排序，不代表抽牌顺序。 |
| 事件与奖励 | `advance_dialogue`、`choose_option`、`choose_reward`、`skip_reward`、`finish_rewards`、`acknowledge_item`、`choose_enchant_card`、`leave_rest` | 区分继续、领取、跳过和结束，核对实际落点。 |
| 商店 | `buy`、`sell_card`、`refresh_shop`、`leave_shop`、`confirm`、`cancel` | 原样提交候选中的 `price`，核对本席余额、库存、容量与确认窗口。卖牌按实例选择，区分主牌和备选。 |
| 个人整备 | `open_deck`、`close_deck`、`move_card`、`decompose_card`、`open_relics`、`close_relics`、`equip_relic`、`unequip_relic`、`sell_relic` | 移动和卸下保留物品。普通整备销毁牌会扣钱，商店内卖牌与出售遗物会收钱。只操作本席个人物品。 |
| 整备厅食物 | `eat_food` | 按 `instance_id` 吃一份。`revives` 表示能复活当前角色，预计回血 `hp_gain` 已包含上限增量 `max_hp_gain` 带来的回血。 |
| 共享仓库 | `open_warehouse`、`warehouse_cards`、`warehouse_relics`、`share_card`、`share_relic`、`take_shared_card`、`take_shared_relic`、`close_warehouse` | `phase=warehouse` 下，`warehouse.items` 列出可见库存，四个 `*_left` 字段报告本席剩余次数。切页改变右侧可送物品。按实例交入或取出，提交后等同步并核对构筑。 |
| 私人仓库与顺序 | `open_private_cards`、`take_private_card`、`take_private_relic`、`reorder_relics` | `phase=relics` 下，`private_storage` 显示当前页与两类带入标记。取物传单个 `instance_id`。排序传 `instance_ids`，必须是已装备遗物的完整新顺序。 |
| 最终结算 | `finish_run` | 只在原版已算分的 `settlement` 页出现。核对 `outcome`。`win` 需要原版通关判定和终局击败记录，另有失败 `loss`、提前结束 `early_exit`、终局逃离 `escaped` 和证据不足 `unknown`。按当前界面实例确认本席领奖并返回菜单。双 AI 各自确认，先提交的一方会看到 `settlement_ready`，保持连接等待另一席。已提交的确认不可撤回。真人保留手动结算权。 |

新局准备前，`preparation.packs` 列出本席可见卡包及勾选状态。用 `get_definitions` 查询各包的 `cards` 和 `relics`。基础包固定，计入 `preparation.pack_min`。在 `configure_build` 的 `slot=pack` 候选中，`enable` 表示操作后的目标状态。只提交 `kind` 和 `instance_id`，先开新包再关旧包，每步核对 `selected`。准备后和续档时均不能换包。启程后以 `get_build().enabled_packs` 为准，原版可能自动加入联机包。各阶段的完整构筑统一用 `get_build()` 读取。常规状态保留本席金币、主牌与备选数量和上下限、已装备遗物。

### 从奖励页到实际入组

1. `phase=rewards` 的 `card_rewards_remaining` 统计未打开的三选一组数。对 `reward_type=Card` 的入口提交 `choose_reward` 和入口实例。只要仍有未开的组，便不提供 `finish_rewards`。原版打开组时就减少计数，实际领取要另行确认。
2. `phase=card_reward` 翻面完成后，`card_reward.candidates` 才包含当前牌面的 `instance_id`、`definition_id`、`name`、`rarity`、`cost`、`effect` 和 `tags`。同名牌按实例区分。`reserve_count` 达到 `reserve_max` 时整组标注 `blocked_reason=reserve_full`。个别按钮不可用时该张标注 `button_disabled`。操作只认本次 `actions`。
3. 先决定想拿的牌。满位用 `open_deck`，按 `destination=deck` 把有用备选移入主牌，或按 `zone=reserve` 和最新 `price` 付费分解冗余备选。`deck_blockers` 按实例列出移动或移除限制，如主牌上下限、备选满、受保护、余额或智慧不足。删除主牌后仍要核对备选容量。
4. `close_deck` 返回后核对同组三张的实例、空位和新决策，再提交选中实例。用 `get_build().current_build.reserve`、金币和剩余组数确认结果。`stale` 或回执延迟时先核实上步是否生效。若无变化，停止重复提交。无解时报告房主并保持可接管，只有明确授权才能 `skip_reward`。领完及时离开，有 `map_ready` 即主动准备。

商店 `shop.items` 包括暂时买不起的货物。铭刻的 `preview_only=true` 表示打开选择窗口。用 `enchantment` 对照火漆实例、效果与价格，用 `choose_enchant_card` 的实例和区域区分同名牌。选中后即使已有 `selected_instance_id`，仍要等结算，再到 `get_build` 核对目标牌的 `seal` 及本席余额。

在营地第一次调用 `open_relics` 打开个人背包，若当前仍停在卡牌页，第二次调用会进入遗物页。用 `instance_id` 区分同名物品。购物后遗物可能先进入 `unequipped`，再由原版装备到空槽。等待稳定快照后再决定是否切换。

在 `deck` 界面以当前候选辨别 `decompose_card`（支付 `price`）和 `sell_card`（预计收入 `expected_gain`）。出售遗物同样用菜单标价 `price` 提交。三种操作均需本席的实例和最新决策编号，不存在统一的自动精简优先级。模型可考虑当前联动、铭刻、低收益抽牌的代价、离下个商店的距离及预算。对返回状态不明的操作，先看余额及两区中的实例，再做新决定。

## 如何解读状态

**战斗快照**　`play_card` 省去的定义和费用看同帧本席同 `instance_id` 的手牌。`required_power` 是门槛，`cost` 是预计扣费。出牌仍用完整实例和最新目标。单位状态的共享字段见本帧 `definitions`。`visible_change` 中的 `status_changes` 按定义记录前后层数，`null` 表示该侧无此状态，0 表示零层。详见[战斗字段与例外](mcp-context-plan.md#battle)。

- **开局与当前构筑**　`get_build()` 只返回本席的实际开局 `starting_build`、当前构筑 `current_build` 和启用卡包。构筑包括职业、技能、携带和备选卡牌、火漆、遗物和祝福。未知项返回 `null`。战斗快照保留本席已装备遗物，地图阶段仍可核对模式、难度、词条和楼层。
- **定义与实例**　`definition_id` 关联原版资料。可随时调用 `lookup_game(query, offset=0)`、`get_definitions(ids)`。战斗中用 `instance_id` 指定当前可操作的实例。`card_id` 对应底层卡牌，重抽或变形后可能有多个界面实例共用它。仅当本席手牌省去 `card_id` 时，可从 `instance_id` 最后一个斜杠前读取该值。同一张牌多次打出时，按 `submission_seq` 关联各次结算。优先参考实时 `effect`、`cost`、`required_power` 和层数。
- **队伍等待**　`waiting_for_team=true` 表示本席已提交个人事件，或原版顶栏亮起本席的就绪标记。可用 `wait_for_change` 等待地图变化。不会显示另一席的私人选项，也不代替任何人准备。
- **焚毁与仪式**　本席的 `burned` 带卡牌身份。队友的焚毁和超频记录省略卡牌身份，保留事件和可观察的数值变化。可见仪式提示含当前超魔时，状态的 `overmagic` 表示实际进度，`stacks` 表示层数。
- **战斗信息**　本席的快照提供手牌、资源、技能冷却和候选。队友概况提供职业、生命、护盾、魔能、状态和是否结束行动，双方不同步时为 `null`。本席 `hand` 为 `[]` 表示已知空手。敌人仅显示公开意图和箭头。主动选牌窗口的 `selection_cards` 按实例 ID 排序。按 `targets` 中的实例匹配本席、`allies` 和 `enemies`，结合 `relation`（`self`、`ally`、`enemy`）、`kind`、名称和状态选择目标。目标顺序不代表推荐顺序。
- **只读面板**　`get_piles` 和 `get_teammates` 走本席原版可见性检查，不消费 `decision_id`，不触发点击、移牌、出牌或结束回合。查询返回 `unavailable` 时不可从构筑推算隐藏牌序。强制选牌只用 `selection_cards` 和 `choose_cards`。队友面板按当前可打开的顶栏条目查询生命、金币、四项属性和上限、职业、装备、祝福及战斗状态。返回的 `definitions` 补充公开说明，不含其他席位的手牌、私人奖励和操作。长说明与代价可用 `lookup_game`、`get_definitions` 的 `related_terms` 与 `related_rules` 追查。
- **出手与结果**　`submitted` 记录本机接受用牌或进入技能脚本的时点。`observed` 用 `submission_seq` 关联脚本返回时的可见变化，可能早于联机结算。`visible_change` 单独记录房主相邻快照间敌人生命、护盾和状态的净变化，可能包含多人同时造成的效果。不要与 `observed` 的数值相加。
- **伤害与回放**　`damage` 记录原版结算显示值，含护盾。`source_id` 和 `target_id` 指向可见单位，`effect_id` 标明原版提供的触发效果，无法确认时为 `unknown`。`hit_display` 仅记录远端显示，无法分辨所有转治疗情况，也不提供效果定义。两端记录同一命中不能累加。`change_source=unknown` 的相邻状态差无法直接归属于某张牌。
- **事件顺序**　以战斗、来源席位和序号去重。同一张回收牌可以多次出手。`elapsed_ms` 是本端相对时间，两台客户端记录不能精确比较先后。`get_history()` 默认读取本场可见历史，战后仍可调用。换场后用 `get_history(battle_number=1, round=2)` 回看本局首战第二回合，归档按席位分组，缺失端列在 `missing_seats`。只接受当前存档的 `adventure_id`。`run_id` 随房间变化，每次重进都需要重新领席。终场的 `battle_result` 记录 `win`、`loss`、`escaped` 或 `restarted`。`battle_outcome` 在续档时沿用已归档的结果，进入下一场后清除。最后一次采样可能早于致命伤，切勿据此补造伤害值。
- **会话记忆**　让同一个模型会话跨回合、跨界面持续连接，保留讨论和决策背景。MCP 重连可通过 `get_build()` 重新读取本席构筑，也可读取已有的非战斗聊天和本局战斗记录。游戏读档时，只有存档名、创建时间和职业实例都匹配才复用已记录的初始牌组，无法核实时返回未知。房主在隔离会话目录的 `journal.json` 记录已送达的讨论和已完成的战斗数。相同存档续玩时，`resumed_battles` 表示本次恢复了多少场，后续战斗继续编号。恢复时不显示旧消息通知，也不恢复草稿、角色控制权或未送达的操作。

## 聊天、接管与恢复

从 v0.5.1 起，`send_message` 与 `send_emote` 各有独立的单条收件箱。写入成功立即返回 `queued`，不占用 `decision_id`，也不等待房主回执。若同类请求尚未取走，返回 `rejected` 和 `send_message_pending` 或 `send_emote_pending`，保留先前的请求。准备、出牌、购物和交还席位仍使用原来的指令与回执通道。

游戏取件时复核本局、当前控制人、有效期、战斗序号与战斗状态。已过期、换局、失去控制或跨战斗的请求会失效。文字送达后出现在 `messages`，表情实际显示后出现在 `recent_emotes`。

两个社交工具只返回队列结果与连接、席位、决策窗口等核对信息，不带快照或 `revision`。仅在同局、连接正常、仍持席、快照有效且非空 `decision_id` 未变时沿用上一次已就绪的候选。等待用上次状态的 `revision`，避免漏掉同时到达的消息。

非战斗时真人用房主窗口的队伍聊天，智能体用 `send_message(text)` 发送单行文字，最多 240 个 UTF-16 代码单元。消息不依赖出牌窗口。双方阶段不一致、进战等待、动画、敌方行动、插入选牌、倒下和结算期间均停止文字交流，未送达的消息不会补发到战后。每条消息保留发送时的 `character_name`，切换角色只改变后续消息和会话标题。 房主键盘输入的消息标记为 `manual_input=true`，气泡署名“我”。房主 AI 和队友 AI 都用各自发言时的角色名。真人发言可以唤醒正在控制房主席位的模型，模型自己的发言不唤醒自己。

`emotes` 是本席可发表情的实例号到名称的映射，未领席或无可用项时为 `{}`。同名不同实例可分别发送。重复实例号、缺少有效实例号或名称的项不能发送。工具 `send_emote` 只接收 `emote` 对象中的 `instance_id`，不接收文字、目标、贴图路径或策略指令。`recent_emotes` 按本端显示顺序记录来源、角色、表情名和战斗阶段。两席的实例编号不同。被遮挡、处于冷却或换了面板时，重读候选后再决定。

若工具退出或连接断开，游戏端在心跳过期后约 5 秒交还控制。需要人工处理时按[启动说明](../README.md)唤回队友窗口并接管。恢复后先读本局状态，核对未结算动作和强制选择，再重新领取席位。断线不触发自动结束回合。
