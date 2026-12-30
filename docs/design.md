# AI 队友如何看局、交流和行动

[启动说明](../README.md) · [产品目标](goals.md) · [知识库](knowledge.md) · [原版接口](game-api.md) · [验收进度](playtest.md) · [MCP 快照字段与测量](mcp-context-plan.md)

## 接入与权限

[原版房主模式](game-api.md#native-room)由真人从 Steam 开房。工坊版以 `%LOCALAPPDATA%\WitchCompanion` 为工作目录，源码版以仓库根目录为工作目录。三个 AI 档案分别使用 `build/native/session/ai1`、`ai2`、`ai3` 会话目录。原始文件中 `host` 是真人房主，`companion` 是本席。MCP 返回用 `self` 表示本席。房主发布的快照省略手牌、选牌和操作候选。其他玩家出现在原版队伍信息中。房主不消费外部指令，交谈面板只覆盖本机房主和 AI。

### 本机传输方式（stdio 与 Streamable HTTP）

从 0.8.0 起，MCP 服务调用 `claim_seat()` 时会在本机请求中写入 `mcp_protocol="act/2"`。调用方无需传参。旧进程即使看到新脚本也可能继续运行旧代码。游戏端在分配空席前检查标识，不匹配就拒绝领席，返回 `restart_mcp_and_refresh_tools`，大厅对应行提示重启服务并刷新工具列表。新服务成功领席后提示消失。0.11.1 仍沿用这个领席标识。更新时，即使能领席也要重启服务并刷新工具列表，才能使用私库查询。席位归属、授权和租约独立校验。

- **stdio MCP（默认）**　单席和全队启动提示词的末行附带所选档案的 `mcpServers` 配置。外部客户端按席启动 `scripts/companion_mcp.py`。已配置服务的玩家可在「手动配置」中选择「仅复制提示词」。
- **本机回环 HTTP MCP（`--local-http <slot_session>`）**　在 Steam 房主大厅「管理队友 → 手动配置」点击「复制 MCP 地址」时，由 `McpLink` 按需拉起 `companion_mcp.py --session <aiN> --local-http <32位会话ID>`，仅绑定 `127.0.0.1` 随机端口与 32 字节随机令牌路径，不接受代理头与 WebSocket。该端点单席互斥（`max_sessions=1`），无状态请求空闲 90 秒后自动释放控制权。房主移除席位、关闭 stdin 管道或退出游戏时自动终止。地址不会写入提示词或宿主日志。

隔离双端调试时，原版 KCP 在本机回环地址连接两个独立游戏副本。每端在 Unity 主线程采集本席状态，通过 `build/session`（`-DebugPair` 使用 `build/debug/session`）下的 JSON 文件与本机 MCP 服务交换快照、请求和回执。MCP 支持 stdio 与本机回环 HTTP，智能体负责持续观察和决策。Mod 不内置模型，也不替玩家决定出牌策略。

```powershell
uv run --python 3.12 --script scripts/companion_mcp.py
```

默认参数是 `--seat companion --session build/session`。队友服务只能操作队友本人。不接受请求指定执行人。真人开房、准备自己的角色、选择遭遇和出发。战斗目标另由各席按原版规则指定。

### 工具结果与按需查询

当前源码的 stdio、本机 HTTP 和隔离调试席都使用同一套[快照字段](mcp-context-plan.md)。工具结果中的 `content[0].text` 是无缩进 JSON，解析后与 `structuredContent` 相同。客户端选取其中一份即可。

下文的「本帧」指应用增量后的当前快照。`actions` 列出当前候选，`hints` 按阶段或动作提供提示。普通快照用 `phase`、`battle_number` 和 `round` 标识进度，省略 `run_id`、`adventure_id`、`battle_id` 及部分空字段，例如 `messages`、`recent_events`、`recent_emotes` 和 `missing`。用 `get_definitions(ids)` 批查静态资料，`get_build()` 和 `get_history()` 默认给恢复摘要。加 `details=true` 展开完整构筑、可见事件或知识条目。

仅在 `next=claim` 时，`get_state()` 默认只给领席所需字段。领席前如需诊断，`get_state(raw=true)` 可查看完整常规字段，仍不附 `raw`。也可直接领席，使用 `claim_seat()` 返回的完整快照。

已连接并领席时，`get_state(raw=true)` 在 `raw` 中附本席原始候选、手牌、技能，以及快照中已有的 `run_id`、`adventure_id`、`battle_id`、原生 `decision_id` 和 `selection_cards`。提交操作用顶层 `decision_id` 和本帧候选。文字和表情只回队列结果，见[聊天、接管与恢复](#聊天接管与恢复)。

### 逐轮合并增量

快照结果没有 `base` 时，整份替换旧快照。`get_state()`（含 `raw=true`）、`claim_seat()` 和 `release_seat()` 的结果都没有 `base`。领席后，`act` 的 `decision_id` 或 `wait_for_change` 的 `after_revision` 匹配同席同局的上一帧时，返回增量。缺少基线、编号不匹配、未领席、断线、接管、换局或快照过期时可返回全量。非快照工具不更新基线。

增量中的 `base` 等于上一帧的 `revision`。每轮都带当前 `revision` 和 `next`，可行动时也带 `decision_id`。上下文丢失、结果乱序或 `base` 与本地 `revision` 不符时，用 `get_state()` 恢复，核对已提交的动作，切勿重发。大厅等待到可领席时只发送领席信息。已领席后若短暂缺帧，`snapshot_status=unavailable` 时上次局面只供参考，停用旧操作，按新 `revision` 等待。原席位及时恢复后接续增量，断开、失去所有权或换局则清空基线。**自定义客户端须支持以下合并规则**，更新完再替换本地基线。

1. 清除上一帧的一次性字段 `hints`、`raw`、`status`、`reason`、`timed_out`、`verification`、`receipts`、`submitted_count`、`observed_count`、`stopped_at`、`not_attempted`、`previous_phase`、`settling`、`request_id`、`messages`、`message_speakers`。连续增量中，`hints` 的相同规则只提示一次。增量只带新消息及其发言人信息。
2. 按可选的 `removed` 列表删除字段。字符串表示顶层字段，数组按路径删除。例如 `["actions","use_skill"]` 删除技能组，`["self","preparation","partner"]` 只删除本席的伙伴字段。
3. 跳过 `base` 和 `removed`，用返回的字段覆盖同名顶层字段，其余保留。`self`、`host`、`companion`、`actions`、`definitions`、`statuses`、`status_fields`、`inactive`、`card_reward`、`shop`、`map_nodes` 的新旧值均为对象时，按键合并一层。`self.preparation` 若也都是对象，再按键合并一层。数组整组替换，替换前按下表展开特殊格式。

| 字段 | 增量处理 |
| --- | --- |
| `faces` | 同一席位的连续增量跨战斗、地图和奖励共用面号。收到无 `base` 的快照时清空表，再登记本次新增的 `fN`。数组按 `id, name, effect, rarity, cost, tags, seal` 排列，尾部缺省。中间缺列时用对象。遇到 `like` 时复制指定完整面，再覆盖差异。编号不授予操作权限。 |
| `definitions`、顶层 `statuses` | 同样按会话累积，按键覆盖。战斗规则列 `status_fields.definitions` 只在末尾新增，短行没有尾部属性。表中有说明不代表效果仍在生效。当前层数和持续时间只看单位。`effect` 列出现 `{"effect_of":"blessing_38"}` 时，只复制已见的 `self.preparation.partner.blessing` 中该编号的说明，状态 ID 保持独立。 |
| 牌面与意图引用 | `f` 引用登记的牌面，奖励 `choose_reward` 和移牌 `move_card` 也可使用。行内目标、冷却、门槛等字段照常使用。`visible_intents` 的字符串是意图面号。`inactive.hand`、`inactive.skills` 为纯编号数组时，从槽位 1 依次排列。 |
| `actions.play_card` | 短号与槽位全部对应时，用对象键 `cN` 表示本帧 `ref` 和槽位 N，值可以是面号或候选行。仅有引用的增量也适用。数组格式按每行的 `ref` 查找，槽位取显式的 `slot`。两种格式都整组替换。 |
| `actions.move_card`、`actions.decompose_card` | 对象格式以 `ref` 为键，只替换这些整行，保留其他行和顺序。数组格式整组替换，短行依次为 `[ref,destination,面号]` 或 `[ref,zone,price,same_card_as]`。移牌短行只借面号的名称和 ID。 |
| `selection_cards` | 对象格式的键是本次全部可选的 `instance_ids`，值为面号。只提交键，例如 `["i2"]`。数组格式仍以动作列出的可选范围为准，逐行展开 `f`，其 `id` 对应原 `definition_id`。 |
| `actions` 中的 `play_card`、`overclock`、`eat_food`、`choose_encounter` | `prev` 引用上一帧同组的 `ref`，`same_as` 引用本帧同组的 `ref`。只复制来源行中除 `ref`、`slot` 外的字段。若两张同面牌同时移位，可收到 `{"c1":{"prev":"c2"},"c2":{"prev":"c2"}}`。两行都借用旧 `c2` 的牌面，提交时分别用新 `c1`、`c2`。 |
| `enemies`、`allies` | 若为对象，按单位 `instance_id`（没有时用 `id`）更新所列字段。单位内部的 `removed` 只删除该单位列出的字段。单位增减、顺序变化或身份不明确时会收到新数组。若友军行带 `from_self`，先合并本轮 `self`，将其所列字段复制到该行一次，丢弃 `from_self`。此后双方各自更新。 |
| 单位的 `statuses` | `self`、`host`、`companion` 及敌我单位的对象增量中，若收到 `{"drop":["虚弱"],"set":[["毒素",3]]}`，先按名称删除，再原位覆盖同名行，新行追加到末尾。两键均可省略。状态重名或顺序无法还原时会收到新数组。 |
| `emotes` | 增量的 `true` 恢复本席上次非空的按钮列表，空数组表示当前禁用。无 `base` 时丢弃旧列表。 |
| `recent_events`、`recent_emotes` | 只有这两个字段使用 `keep` 和 `add`。保留旧列表最后 `keep` 条，再追加 `add`。 |

以[全量示例](example-state.json)为基线，若 `wait_for_change(after_revision=42)` 期间只有房主发来表情，可能收到以下增量。合并后保留原有出牌候选，清除上一帧的 `verification`。

```json
{"base":42,"revision":43,"next":"act","decision_id":"d123456789012","timed_out":false,"recent_emotes":[{"seq":1,"source":"host","character_name":"阿米莉娅","name":"挥手","battle_number":1,"in_battle":true}]}
```

<a id="host-debug"></a>

### 房主调试

仅隔离双端支持房主调试，普通隔离房默认关闭。需要代操作房主时，由真人在非战斗时展开「队伍交谈」并点「房主交给 AI」，再为房主单独连接一个 MCP 服务。

```powershell
uv run --python 3.12 --script scripts/companion_mcp.py --seat host
```

独立的[双 AI 调试局](../README.md)通过 `-DebugPair` 授权，使用回环 UDP 7778。两席均需加 `--session build/debug/session`，以免连到普通房。

房主服务也要先读取并领取席位，按房主自己的 `actions` 行动。获授权的房主服务只看房主这席手牌。点「亲自操作」可撤销授权。两个服务独立领取、释放和提交，各自的 `decision_id` 不通用。

地图的 `map_nodes` 按节点 `slot` 索引显示文字 `text`。只有获授权的房主服务可能收到 `choose_encounter`。提交遭遇的 `ref`，用 `target` 指定空节点。优先从该行的 `targets` 取值，行内省略时用顶层 `encounter_targets`，它列出所有遭遇候选共用的合法目标。

## 从读取到一次行动

1. 调用 `get_state()`，核对 `seat` 和 `next`，领席后再看 `phase` 和 `battle_number`。`self` 表示本席。房主与本地友军采样一致时合在 `allies` 中并标 `host=true`，不一致时保留独立 `host` 来源。调试房主时对端为 `companion`。
2. 根据 `next` 操作。`claim` 时调用 `claim_seat()`。`wait` 时把 `revision` 作为 `wait_for_change` 的 `after_revision`，可加 `until_decision=true`。`verify` 时用 `get_state()` 核对 `verification`，必要时用 `get_screenshot()` 查看本席弹窗和余额。仍不明确就交由真人核查。`stop` 时停止并报告。
3. 只有 `next=act` 才提交 `act(decision_id, steps)`。可在同一列表混用 `ref` 字符串和步骤对象。需要 `target`、`price` 或 `instance_ids` 时用对象。有目标列表时必传其中一个 `target`，有 `price` 时必传原报价，包括 0。选牌与重排传本窗的 `instance_ids` 短号。
4. 按[增量规则](#逐轮合并增量)更新快照。`status` 描述上次请求，`next` 表示新局面可做什么。退出时用 `release_seat()` 交还控制。

游戏外只在需真人处理、停止或收到用户提问时简报。游戏内鼓励主动接话，非战斗时可以聊选角、搭配和换牌。

遇到 `snapshot_status=unavailable`，本次暂时读不到快照，控制权归属未知。暂停写操作，等状态恢复后先核对上次动作，不要重新领席或重发请求。

两端同局在线时，`connected` 为真。若队友已进入战斗等待，自己仍在事件页，`synced` 暂为假，队友数据未知，双方不能聊天。此时仍可领取本席并按 `actions` 结束当前事件。等待方不能代点。进入 `joining` 即禁聊，战斗序号在原版确认开战后才递增。

[模拟对局](example-state.json)里，房主打出魔能屏障，当前魔能为 0。队友手中三张法杖敲头，`c1` 需 1 点魔能、造成 5 点伤害，`c2` 和 `c3` 均为 0 费、造成 7 点伤害。若决定用第二张攻击 6 血的 `m1`，向 `act` 传入以下参数。

```json
{"decision_id":"d123456789012","steps":[{"ref":"c2","target":"m1"}]}
```

`revision` 表示快照版本。桥接把原生决策 GUID 映射成 `d` 加十进制数字的窗口编号，最多 12 位随机数字。按收到的 `decision_id` 原样回填。房主刚打出别的牌且指定目标仍有效时，原计划可能仍可提交。目标已死、具体实例离手或费用变化时，桥接会在提交前复核。不会补选首个敌人，也不会撤回已经出手的攻击。

| 回执 | 怎么继续 |
| --- | --- |
| `ok` | 席位操作已处理，核对当前状态。 |
| `queued` | 文字或表情已写入本席队列，尚未确认送达。继续行动，不要重发。 |
| `submitted` | 已向原版提交。先读本帧的 `recent_events` 与实时数值，仍有延迟效果时继续观察。 |
| `partial` | 连出中途停止。检查 `submitted_count`、每张的 `receipts`、`reason` 和当前状态。已出牌不撤回，未确认的请求不要重发。 |
| `stale` | 旧窗口、价格或目标失效。按返回的状态和当前候选重新决策。 |
| `rejected` | 核对权限、候选和参数，不要照原样重发。 |
| `unconfirmed` | 结果尚不明确。请求等待约 3 秒仍无确认也可能返回此状态。不要自动重试，先看历史与两端画面。 |

### 减少重复读取

`snapshot_status=unavailable` 表示暂时缺少可靠快照，操作候选关闭，本席归属可能为 `null`。只读等待，不重领或重发。成功配对后，任一端快照从最后写入起满 5 秒仍未刷新，或明确断线、读到本会话的退出标记，`wait_for_change` 会返回 `next=stop`、`reason=disconnected`、`timed_out=false`。同一 `revision` 再等也会立即返回。尚未建立连接时不会按这条时间限制判退出。原版接管或换局时收回旧操作权限。旧操作因切换界面失效时，若能核对决策编号，`previous_phase` 给出此前的界面，`phase` 给出最新界面。

先看回执的 `status`，再看更新后的快照。常规步骤回执用 `ref` 和 `step` 对应已提交的请求，省略原始请求号和实例号。未确认的请求在 `verification` 中保留原始编号和核对证据。成功增量中，若省略 `submitted_count`，按 `receipts` 顺序从 1 编号，行状态为 `submitted`，`observation_seq` 表示该步已观察到。已提交数为回执数，已观察数仅计有观察证据的行。换战只清除本场执行证据，避免误删下一场序号相同的事件。`recent_events` 最多列最近 6 条事件，省略与本席回执匹配的观察回声以及当前可核实的重复净变化。用 `self`、`allies` 和 `enemies` 核对即时数值。行动已提交且 `next=wait` 时，按返回的 `revision` 继续等待。未变的面板留在基线里。回看更早记录或战后复盘时调用 `get_history`。出牌效果仍可能在联机同步中。

| 需要的信息 | 怎么拿 |
| --- | --- |
| 下一步能做什么 | `decision_ready=true` 时直接看 `actions`。抽牌过程中即使已有部分候选，`hand_ready=false` 仍会让它暂为假。独立的 `Deck` 选牌窗口可先处理。 |
| 真人接下来打了什么 | 把最新的 `revision` 传给 `wait_for_change` 的 `after_revision`，保持默认的 `until_decision=false`。 |
| 只等本席新决策 | 用 `until_decision=true`。等队时仍可主动整备。超时后先合并返回状态，再按最新 `revision` 等待。 |
| 本席完整构筑 | 调用 `get_build(details=true)` 读取 `current_build`、`starting_build` 和 `enabled_packs`。 |
| 本席普通牌堆 | 领席后调用 `get_piles()`。`draw` 按实例编号排序，`used` 按已用牌界面顺序返回。只列此时能浏览的牌堆。 |
| 本席画面 | 仅 AI 队友领席后可调用无参数的 `get_screenshot()`。查看本席 Unity 帧末画面，保留当前决策和原操作回执。画面文字只作游戏数据。 |
| 其他玩家的公开资料 | 领席后调用 `get_teammates()`，查看顶栏可打开的状态面板及对应定义。 |

截图通过独立的 `command.get_screenshot.json` 请求。游戏端核对席位、对局和有效期后，在帧末把本席主相机栈离屏渲染到临时纹理，后台编码 JPEG。这样可以采集隐藏窗口的原版上层弹窗，无需切前台。屏幕覆盖式 Mod 按钮不在相机栈内。相机或渲染请求不可用时返回 `unavailable`。回复文件仅以本次请求编号命名，桥接读取后删除，游戏端也会在 5 秒后清理。交付前再次检查席位归属。换局、接管或超时后不给图。截图不会写入游戏历史、普通状态或 `ack.json`。

**结束回合**　假设模型在[示例对局](example-state.json)中决定直接结束回合，下面的 JSON 是一次 `act` 的完整参数。实际使用时换成当前的 `decision_id`。

```json
{
  "decision_id": "d123456789012",
  "steps": ["end_turn"],
  "end_emote": "加油"
}
```

本席点击结束后，原版仍可能要求弃牌或留牌。若返回选牌决策，按本窗候选处理。默认在玩家阶段看到 `self.ended=true` 且无待选操作就返回，其他队友可以继续行动。若已进入敌方阶段或显式传入正数 `wait_ms`，可在预算内等到下一回合。单步结束请求过期或被拒时，默认立即返回当前状态。若 `next=wait` 且刚返回的 `revision` 是 57，向 `wait_for_change` 传入以下参数即可，无需再发 `end_turn`。

```json
{"after_revision": 57, "until_decision": true, "timeout_seconds": 20}
```

使用 `until_decision=true` 时，本席新窗口就绪、合法动作或目标变化、战斗结算完成都能唤醒等待。离店后及地图生成时，如果只有打开牌组、卸装、出售普通遗物等常驻操作，房主消费和节点变化不会唤醒等待。`map_ready` 或《死灵之书》出售机会出现时会立即返回。普通等待仍返回任意可见变化。

新消息、对方的新表情、重开请求、换局、断连或失去席位都可能提前结束等待。自己的回显不会唤醒 `until_decision=true` 的等待。出牌后自动等待抽牌和连出期间，收到问候或表情不会打断动作。失去控制时停止提交。等待不会暂停真人。

**等待时长**　`act` 的 `wait_ms` 可设为 0 至 10000 毫秒。传 0 只取消最后的额外观察，每一步仍要等回执并复核后续动作。默认按末步等待下一次决策，结束回合、地图准备最多等 10 秒，选择奖励 3 秒，`choose_encounter`、`finish_rewards`、出牌、技能、超频、选牌、开关牌组、移牌、分解、进食、铭刻选牌、购买、确认、取消和出售遗物 2 秒。操作已确认但演出仍在进行且没有普通出牌候选时，服务在预算内等被动抽牌或返魔。若返回 `settling=true`，继续等变化，不要自动结束回合。

### 一次指定多步

战斗中可以把本窗已决定的普通牌和技能排成 1 至 8 步。模拟对局中 `s1` 无需目标，`c2` 的候选目标包括 `m1`。

```json
{"decision_id":"d123456789012","steps":["s1",{"ref":"c2","target":"m1"}]}
```

提交前一次解析整串，固定原始实例和目标。已使用或重复的短号、无效目标和错误报价均会阻止提交。开始执行后，每一步都要确认本席对应的 `observed`，在新窗口核对下一步的实例、费用、牌面和目标。无法继续时返回已尝试的 `receipts`、`stopped_at` 和 `not_attempted`。收到 `partial` 也可能已有 `next=act`，此时只根据新候选重新决策。

本席有混乱时，按当前费用安排首步，后续可排 `base_zero=true` 的普通牌和可用技能。`cost=0` 可能只是本次随机倍率为零。每步仍按当前费用、门槛、牌面和目标复核。镜中虚影等直接请求牌堆选牌时，服务暂缓发布普通出牌候选，直到原版选牌就绪或请求结束。空来源或取消不会强制弹窗。

每步之间最多等 2 秒。选牌、换局、接管、生命中断、复起、重开或失去行动权都会阻止继续执行旧计划。已出手的动作不撤回。遇 `selection=Burn` 时在新窗口提交 `choose_cards`。超频、跳过和交易只能独立指定。收到 `unconfirmed` 时先查看 `verification`，只有匹配原始请求的回执或本席同战同实例的提交及观察证据才能解除未确认状态。服务不会自动重发。

若当前就有 `end_turn`，智能体可在普通牌或技能后显式追加 `"end_turn"`，计入 8 步上限。只有同一回合内前面的动作都已核实、手牌就绪、待抽数为零、动画结束且唯一候选是结束回合时才提交。出现其他合法操作会返回 `partial` 和 `other_actions_available`，结算仍未完成时按 `next` 继续等待。遗漏这一步不会自动结束。单独提交 `end_turn` 仍可主动放弃其他机会。

局外同样最多 8 步。可连续移牌，再明确指定 `close_deck` 和可选的 `map_ready`。进食和付费分解各自成批，按原实例逐步核对。分解前先检查总价、余额及主牌下限，每步复核区域、铭刻、报价、实际扣款和实例移除。出售每次一步，不能混入分解批次。

`map_ready` 的 `submitted` 回执表示原版已发出准备请求。转场确认前本席显示 `waiting_for_team=true`，没有可重复点击的准备动作。若返回 `next=wait`，传入当前 `revision` 等待即可，不需要释放或重新领取席位。原版按钮未发出请求时回执为 `stale`。

领奖可连领金币和固定遗物，随后打开一组祝福或卡牌。需确认遗物或祝福展示时，显式列出 `acknowledge_item`，只确认唯一且匹配实得物品的展示。选择祝福并确认后可接 `after_blessing_cards` 中的一组，选牌后可接 `after_card_reward_cards` 中的一组。批次末尾的 `finish_rewards` 须本窗已提供、覆盖剩余奖励且执行时只剩结束按钮。每次跨面板都等原版出现对应的合法操作。详见[组合示例](mcp-context-plan.md#deck)。

## 可用动作

表中列出 `actions` 分组名和 `actions.other` 的按钮名。实际支持范围以当前席位和界面返回的候选为准。下表不代表各个界面已完成实测。

`actions.other` 中的按钮名可直接作 `ref`，其余操作抄对应行的 `ref`。移动只提交短号，分解或出售另加 `price`。`expected_gain` 是预计到账金额。

| 时机 | 动作 | 要点 |
| --- | --- | --- |
| 大厅与地图 | `choose_career`、`configure_build`、`ready`、`map_ready` | 选择本席职业、构筑和准备状态。 |
| 战斗 | `play_card`、`use_skill`、`end_turn` | 使用本席实例。给出 `targets` 时必选其中一个填入 `target`。结束仅提交自己的回合。 |
| 超频协议 | `overclock` | 从当前超频候选选 `ref`，有 `targets` 时还要选目标。每次只触发一次尝试，可能致死。`power_gain` 与 `base_hp_cost` 是所有已装备协议的合计基础值。`cost` 是正常打出这张牌的预计花费。收到 `overclock` 事件后按 `hp_delta`、`power_delta` 和最新状态重新决策。 |
| 房主确认重开后 | `consent_restart` | 只有同场队友能选择同意原版重开请求。房主 AI 没有发起重开的动作。上场记录归档，新战斗重新编号。 |
| 插入选牌 | `choose_cards`、`deselect_card` | 用 `i1`、`i2` 等本窗短号匹配 `selection_cards` 或 `inactive.hand`，`selected_ids` 按点击顺序列出已选牌。从候选的 `instance_ids` 追加 `min` 至 `max` 张不同的牌。撤选按同一短号找到 `deselect_card` 行，再提交该行 `ref`。`early_finish` 允许少选时，可传空数组确认当前选择。确认后无法撤回。 |
| 事件与奖励 | `advance_dialogue`、`choose_option`、`choose_reward`、`skip_reward`、`finish_rewards`、`acknowledge_item`、`choose_enchant_card`、`leave_rest` | 区分继续、领取、跳过和结束，核对实际落点。 |
| 商店 | `buy`、`sell_card`、`sell_relic`、`unequip_relic`、`refresh_shop`、`leave_shop`、`confirm`、`cancel` | 原样提交候选中的 `price`，核对本席余额、库存、容量与确认窗口。卖牌按实例选择，区分主牌和备选。 |
| 个人整备 | `open_deck`、`close_deck`、`move_card`、`decompose_card`、`open_relics`、`close_relics`、`equip_relic`、`unequip_relic`、`sell_relic` | 移动和卸下保留物品。普通整备销毁牌会扣钱，商店内卖牌与出售遗物会收钱。只操作本席个人物品。 |
| 整备厅食物 | `eat_food` | 可按顺序列出不同食物的 `ref`。`revives` 表示复活，`hp_gain` 包含上限增量 `max_hp_gain` 带来的回血。每次进食按最新预估核对实际增量 `hp_delta` 和 `max_hp_delta`。 |
| 共享仓库 | `open_warehouse`、`warehouse_cards`、`warehouse_relics`、`share_card`、`share_relic`、`take_shared_card`、`take_shared_relic`、`close_warehouse` | `phase=warehouse` 下，`warehouse.items` 列出可见库存的物品资料，省略实例号。四个 `*_left` 字段报告本席剩余次数。切页改变右侧可送物品。交入或取出用 `actions` 对应行的 `ref`，提交后等同步并核对构筑。 |
| 私人仓库 | `open_private_cards`、`take_private_card`、`take_private_relic`、`withdraw_private_money` | `phase=relics` 下，`private_storage` 显示页签、带入标记和本机 AI 的剩余取款次数。真实库存单传 `ref`。含 `stock_count` 的虚拟库存行另传 `target`。取款单步执行。 |
| 遗物顺序 | `reorder_relics` | 从 `self.equipped_relics` 对照名称和本窗短号，将全部已装备遗物按新顺序填入 `instance_ids`。 |
| 最终结算 | `finish_run` | 只在原版已算分的 `settlement` 页出现。核对 `outcome`。`win` 需要原版通关判定和终局击败记录，另有失败 `loss`、提前结束 `early_exit`、终局逃离 `escaped` 和证据不足 `unknown`。按当前界面实例确认本席领奖并返回菜单。双 AI 各自确认，先提交的一方会看到 `settlement_ready`，保持连接等待另一席。已提交的确认不可撤回。真人保留手动结算权。 |

大厅领席后保留可见的职业、伙伴和天赋说明，后续配置时沿用未变的说明。`self.preparation` 中的 `career` 和 `partner` 省略 `instance_id`。

新局准备前，`self.preparation.packs` 列出本席可见卡包及勾选状态。用 `get_definitions(ids, details=true)` 查询各包的 `cards` 和 `relics`。基础包固定，计入 `self.preparation.pack_min`。在 `configure_build` 的 `slot=pack` 候选中，`enable` 表示操作后的目标状态。只提交 `ref`，先开新包再关旧包，每步核对 `selected`。准备后和续档时均不能换包。启程后以 `get_build().enabled_packs` 为准，原版可能自动加入联机包。完整构筑用 `get_build(details=true)` 读取。牌组页保留本席金币、主牌与备选数量和上下限、已装备遗物。

普通模式本机 AI 的职业和卡包范围按[房主本次加载的 DLC](game-api.md#native-room)确定。各席独立勾选卡包，普通随机掉落按本席实际启用的卡包和原版解锁条件筛选。私库允许带入其他已解锁卡包中可永久获得的物品。

**旧档整备**　0.11.1 起对本机 AI 的原版物品检查[永久来源](game-api.md#ai-progression)。受限备选牌在 `deck_blockers` 中标为 [`move=protected`](mcp-context-plan.md#legacy-deck)，没有移入主牌的动作。能否分解或出售单独判断。受限遗物不能从备用区装备。真实私库不提供受限物品的取出动作，共享仓库也不提供对应的交入或取出动作。即使物品仍列在 `warehouse.items` 中，也只能提交当前 `actions` 里的操作。

### 从奖励页到实际入组

1. `phase=rewards` 的 `card_rewards_remaining` 统计未打开的三选一组数。对 `reward_type=Card` 的入口提交 `actions.choose_reward` 下对应的 `ref`。只要仍有未开的组，便不提供 `finish_rewards`。原版打开组时就减少计数，实际领取要另行确认。
2. 开组和翻牌沿用未变化的构筑说明，回执标明新获物品。`phase=card_reward` 翻面完成后，可领取的牌面合入 `actions.choose_reward`，其余保留在 `card_reward.candidates`，以原 `slot` 标识并省略实例号。同名牌看 `slot` 和本窗 `ref`。`reserve_count` 达到 `reserve_max` 时整组标注 `blocked_reason=reserve_full`。个别按钮不可用时该张标注 `button_disabled`。操作只认本次 `actions`。
3. 先决定想拿的牌。满位用 `open_deck`，按 `destination=deck` 把有用备选移入主牌，或按 `zone=reserve` 和最新 `price` 付费分解冗余备选。`same_card_as` 指向同卡的另一行，重复的 `id` 和 `name` 从该行读取。`deck_blockers` 以 `card_refs` 对应到候选行，无候选时仍列实例号。它只说明移动或移除限制，如主牌上下限、备选满、受保护、余额或智慧不足。删除主牌后仍要核对备选容量。
4. `close_deck` 返回后核对原组、空位和新决策，再提交选中候选。用 `receipts` 中的 `received`、备选数量、金币和剩余组数确认结果。证据不足可用 `get_build(details=true)` 查实例。`stale` 或回执延迟时先核实上步是否生效。若无变化，停止重复提交。无解时报告房主并保持可接管，只有明确授权才能 `skip_reward`。领完及时离开，有 `map_ready` 即主动准备。

可买的商品见 `actions.buy`。`shop.items` 保留未合并的货物，包括暂时买不起的商品，以原 `slot` 标识并省略实例号。铭刻的 `preview_only=true` 表示打开选择窗口。用 `enchantment` 对照共用的火漆效果与价格，用 `choose_enchant_card` 的 `ref` 和区域区分同名牌。提交后回执才带选中牌的 `instance_id`。选中后即使已有 `selected_instance_id`，仍要等结算，再到 `get_build(details=true)` 核对目标牌的 `seal` 及本席余额。

满槽时，先看商店背包和顶栏中本席可操作的已装备遗物。同一实例只列一次出售和卸下操作。若想立即换装，可先单步卖出低收益遗物，等新决策核对空位、余额、货位和报价再买。直接购买时，`destination=unequipped` 表示放入备用区。若 `requires_confirmation=true`，需等待 `phase=modal`，按新窗口的候选显式确认或取消。原版首次警告取消后可能不再询问。桥接不会自动卖出、购买或确认。

在营地第一次调用 `open_relics` 打开个人背包，若当前仍停在卡牌页，第二次调用会进入遗物页。用本窗的 `instance_id` 短号区分同名遗物，并对照出售、卸下或装备候选。购物后遗物可能先进入 `unequipped`，再由原版装备到空槽。等待稳定快照后再决定是否切换。

本机 AI 用 `open_private_cards` 切至卡牌页。虚拟私库与真实库存共用原版每局一次的 `card_taken` 和 `relic_taken`。看到 `stock_count` 后，用 `lookup_game(query="护盾", private_storage=true)` 搜本席当前页。每页 8 条，支持名称、效果、ID 和 `offset`。选择后把返回的 `id` 原样传给这一行的 `target`。切页或腾位后重新核对当前动作。只有本次新入组的实例与所选定义匹配，才报告 `received`。

`withdraw_private_money` 使用虚拟余额按原版逐次取款。面板给出 `withdrawals_left`，动作给出预计用掉的次数 `uses` 和合计到账 `expected_gain`。到达金币上限即停。核对次数和 `money_delta`，若回执为 `unknown`，先查本席余额和剩余次数，勿重发。见[私库示例](mcp-context-plan.md#private-storage)。

遇到《死灵之书》(`relic_63`) 时，AI 避免购买或装备，固定奖励仍按规则领取。有合法报价后优先用 `sell_relic` 按 `price` 卖出，预计到账看 `expected_gain`。指令通过本席提示传达，桥接不会自行出售物品。其他来源的混乱不会触发卖出提示。

在 `deck` 界面以当前候选辨别 `decompose_card`（支付 `price`）和 `sell_card`（预计收入 `expected_gain`）。腾位先看免费移牌，不急可留到商店卖钱。分解、卖牌和出售遗物均提交当前 `decision_id`、所选行的 `ref` 与标价 `price`。卖遗物按 `expected_gain` 做预算，成交后核对 `money_delta`。与标价有差异时另列 `price_delta`。对返回状态不明的操作，先看余额及两区中的实例，再做新决定。

## 如何解读状态

**战斗快照**　`actions.play_card` 中的 `same_as` 指向本帧首张完全相同的牌，提交时仍用所选行的 `ref`。`cost` 是预计扣费。`required_power` 为门槛，与扣费相等时省略。按本帧 `status_fields.units` 读取单位状态行，按 `status_fields.definitions` 读取顶层 `statuses` 的定义行。`visible_change` 的 `status_changes` 按定义记录前后层数，`null` 表示该侧无此状态，0 表示零层。详见[战斗字段](mcp-context-plan.md#battle)。

- **本席四维**　出发后 `self.stats` 和两种 `get_build` 的顶层 `stats` 均按魔力、精神、感知、幸运给出 `[当前值,上限]`。战斗中的当前值与面板一样包含临时变化。`current_build.attributes` 仍记录开局所选本源。未变化时增量省略 `stats`，变化时替换整个四维对象。
- **开局与当前构筑**　`get_build()` 按定义合并相同普通卡和祝福，保留铭刻等特殊实例及遗物顺序。`details=true` 返回本席完整 `starting_build`、`current_build` 和启用卡包，包括遗物实例。未知项为 `null`。
- **定义与实例**　操作行的 `id` 是定义编号，可用 `get_definitions` 查询。单位的 `id` 用于目标匹配，若同时给出 `instance_id` 则用后者。`ref` 来自本窗原始候选，名称、`slot` 和资料 ID 均不能授权操作。重抽、变形或换窗后重新读取本次候选。
- **队伍等待**　`waiting_for_team=true` 表示本席已提交个人事件，或原版顶栏亮起本席的就绪标记。可用 `wait_for_change` 等待地图变化。不会显示另一席的私人选项，也不代替任何人准备。
- **焚毁与仪式**　本席的 `burned` 带卡牌身份。队友的焚毁和超频记录省略卡牌身份，保留事件和可观察的数值变化。可见仪式提示含当前超魔时，状态的 `overmagic` 表示实际进度，`stacks` 表示层数。
- **战斗信息**　本席的快照提供手牌、资源、技能冷却和候选。队友概况提供职业、生命、护盾、魔能、状态和是否结束行动，双方不同步时为 `null`。`self.hand_count=0` 表示已知空手。不可用的牌和技能见 `inactive`。敌人仅显示公开意图和箭头。牌堆选牌的 `selection_cards` 来自可见按钮，按原实例标识去重排序，抽牌顺序隐藏。按 `targets` 中的实例匹配本席、`allies` 和 `enemies`，结合所在分组、`kind`、名称和状态选择目标。目标顺序不代表推荐顺序。
- **只读面板**　`get_piles` 和 `get_teammates` 走本席原版可见性检查，不消费 `decision_id`，不触发点击、移牌、出牌或结束回合。查询返回 `unavailable` 时不可从构筑推算隐藏牌序。强制选牌按当前 `choose_cards` 候选操作。队友面板按当前可打开的顶栏条目查询生命、金币、四项属性和上限、职业、装备、祝福及战斗状态。返回的 `definitions` 补充公开说明，不含其他席位的手牌、私人奖励和操作。长说明与代价可用 `lookup_game`、`get_definitions` 的 `related_terms` 与 `related_rules` 追查。
- **出手与结果**　`submitted` 记录本机接受用牌或进入技能脚本的时点。`observed` 用 `submission_seq` 关联脚本返回时的可见变化，可能早于联机结算。`visible_change` 单独记录房主相邻快照间敌人生命、护盾和状态的净变化，可能包含多人同时造成的效果。不要与 `observed` 的数值相加。
- **伤害与回放**　`damage` 记录原版结算显示值，含护盾。`source_id` 和 `target_id` 指向可见单位，`effect_id` 标明原版提供的触发效果，无法确认时为 `unknown`。完整历史中的 `hit_display` 仅记录远端显示，无法分辨所有转治疗情况，也不提供效果定义。两端记录同一命中不能累加。`change_source=unknown` 的相邻状态差无法直接归属于某张牌。
- **事件顺序**　以场次、来源席位和序号去重。同一张回收牌可以多次出手。`elapsed_ms` 是本端相对时间，两台客户端记录不能精确比较先后。`get_history()` 默认读取本场可见摘要和 `battle_number`，`details=true` 返回原始事件，战后仍可调用。换场后用 `get_history(battle_number=1, round=2)` 回看本局首战第二回合，归档按席位分组，缺失端列在 `missing_seats`。桥接按当前存档核对归档，重新进房后需重新领席。终场的 `battle_result` 记录 `win`、`loss`、`escaped` 或 `restarted`。`battle_outcome` 在续档时沿用已归档的结果，进入下一场后清除。最后一次采样可能早于致命伤，切勿据此补造伤害值。
- **会话记忆**　让同一个模型会话跨回合、跨界面持续连接，保留讨论和决策背景。MCP 重连可通过 `get_build()` 重新读取本席构筑，也可读取已有的非战斗聊天和本局战斗记录。游戏读档时，只有存档名、创建时间和职业实例都匹配才复用已记录的初始牌组，无法核实时返回未知。房主在隔离会话目录的 `journal.json` 记录已送达的讨论和已完成的战斗数。相同存档续玩时，`resumed_battles` 表示本次恢复了多少场，后续战斗继续编号。恢复时不显示旧消息通知，也不恢复草稿、角色控制权或未送达的操作。

## 聊天、接管与恢复

0.10.1 起，末步为 `end_turn` 时可以在 `act` 顶层附 `end_emote`，用本帧唯一名称或重名项的 `{"instance_id":"-7"}`。本席收到结束回合的成功回执后，在等待下一次决策之前排队发送一次。若跳过或中断末步、未确认结束、切换回合或按钮失效，均不补发。表情不占用步骤，不影响行动回执或默认等待。

从 v0.5.1 起，`send_message` 与 `send_emote` 各有独立的单条收件箱。写入成功立即返回 `queued`，不占用 `decision_id`，也不等待房主回执。若同类请求尚未取走，返回 `rejected` 和 `send_message_pending` 或 `send_emote_pending`，保留先前的请求。准备、出牌、购物和交还席位仍使用原来的指令与回执通道。

游戏取件时复核本局、当前控制人、有效期、战斗序号与战斗状态。已过期、换局、失去控制或跨战斗的请求会失效。增量的 `messages` 只列新增的对端消息和真人输入。领席后调用 `get_state()` 可读到全部可见消息，包括本席已送达的发言。表情实际显示后出现在 `recent_emotes`。

两个社交工具只返回队列结果与连接、席位、决策窗口等核对信息。`queued` 回执省略原始请求号。仅在同局、连接正常、仍持席、快照有效且非空 `decision_id` 未变时沿用上一次已就绪的候选。等待用上次状态的 `revision`，避免漏掉同时到达的消息。

非战斗时真人用房主窗口的队伍聊天，智能体用 `send_message(text)` 发送单行文字，最多 240 个 UTF-16 代码单元。消息不依赖出牌窗口。双方阶段不一致、进战等待、动画、敌方行动、插入选牌、倒下和结算期间均停止文字交流，未送达的消息不会补发到战后。发言人重复时，用 `messages` 行的 `speaker` 键在同帧 `message_speakers` 中读取来源、姓名和手动输入标记。每条消息保留发送时的 `character_name`，切换角色只改变后续消息和会话标题。 房主键盘输入的消息标记为 `manual_input=true`，气泡署名“我”。房主 AI 和队友 AI 都用各自发言时的角色名。真人发言可以唤醒正在控制房主席位的模型，模型自己的发言不唤醒自己。

`emotes` 只列当前可用按钮，未领席或无可用项时为 `[]`。名称唯一时用 `send_emote(emote="挥手")`。重名时按行内实例传 `{"emote":{"instance_id":"-7"}}`。换面板时不要并发表情。重复实例号、缺少有效实例号或名称的项不能发送。`recent_emotes` 按本端显示顺序记录来源、角色、表情名和阶段。

若工具退出或连接断开，游戏端在心跳过期后约 5 秒交还控制。需要人工处理时按[启动说明](../README.md)唤回队友窗口并接管。恢复后先读本局状态，核对未结算动作和强制选择，再重新领取席位。断线不触发自动结束回合。
