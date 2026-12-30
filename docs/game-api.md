# 游戏接口核对记录

[项目首页](../README.md) · [技术设计](design.md) · [验收场景](playtest.md)

核对对象为本机 Steam 版（App ID `3709430`）的游戏程序集、界面与配置资源。以 Build `27595138` 为基线，2026-12-28 对照 Build `27728236` 复核。房间 DLC、[随机掉落与私库](playtest.md#ai-drops)另在 Build `27755940` 上核对。

## 0.8.2 兼容性检查

- 复核大厅、战斗、战后奖励、地图、商店、营地、仓库与存档隔离。新版所需的反射成员和按名称注册的钩子均能定位。旧版奖励字段 `BattleRewardsUI.Money` 已移除，0.8.1 起按版本区分。
- 静态比对中，55 个界面路径常量都能在新版资源中找到对应路径或后缀。发现的路径变化集中在图鉴搜索区。226 张数据表中仅有 3 项众筹祝福权重改变，1,132 条知识索引内容一致。这些检查无法验证具体场景中按钮是否已启用。
- 金币回调中断的现场日志指向 `ShopUI.OnRoleTableChanged`。新版在余额写入后访问商店的 `transform`，异常会打断奖励动画和动作回执。`ShopUI.Awake` 与 `DestinyTreeUI.Start` 都可为同一窗口注册回调，原版 `ShopUI.OnDestroy` 只退订一次。Mod 在销毁前额外退订该窗口自己的回调，保留其他监听。日志无法区分具体的商店子类，重复订阅与领金币的组合已做离线模拟，尚未在游戏中复测。

## 查询可用动作时可能触发出牌

**战斗观察和行动预检都不要调用以下路径。** 该版本中，手牌可用时的调用链如下。

```text
RuntimeGameplayAutomationService.GetLegalActions()
  → 枚举战斗界面中的手牌
  → RuntimeBattleAutomationService.CanPlayCardLegally(card)
  → 反射调用 CommonCardItem.TryUse()
  → 检查通过后移牌、扣费、触发事件，并可能将 UseCard 入队
```

`AttackCardItem` 继承 `CommonCardItem`。普通非回收牌可能从 `FightUI.cardItemList` 进入 `WaitCard`。零费牌也可能触发用牌事件。只比较血量或费用不能证明查询安全。

| 原版路径 | 为什么不能直接接给智能体 |
| --- | --- |
| `RuntimeGameplayAutomationService.PerformActionAsync` | 先调用 `GetLegalActions()` 再分派请求，连结束回合也经过这一步。定向攻击分支还会指定敌人索引 0。 |
| `RuntimeBattleAutomationService.PlayCardAsync` | 先调用上述有副作用的检查，再调用 `TrueUse()`。缺失攻击目标时可能改打首个敌人。方法在调用后等两帧就能返回成功，不能证明效果已结算或房主已同步。 |
| `AttackCardItem.TrueUse()` | 出牌时读取 `hitEnemy`，没有有效选择时可能采用首个敌人。只赋值脚本目标仍有打错单位的风险。 |

先做[只读验收 B1](playtest.md#m2)，再对一个明确支持的动作验证原生交互路径。禁止通过试用一张牌再恢复数值来推断可用性，触发事件和联机同步也会受到影响。

本版本 `CommonCardItem.UseChecker` 对魔能不足会提示、播放音效与旁白，触发 `NoPowerWhenTry` 并返回失败。`relic_35` 的原版脚本借此触发超频。读取候选只比较本席 `CurPowerCount`、原版门槛和 `RoleTable.relicList` 中各件的 `ThisCount`。仅在 `overclock` 明确授权后走现有 `TrueUse` 路径一次。普通牌路径还可能改变 `LastCard` 和射线阻挡，攻击牌沿用原版目标与清理逻辑。以同一遗物实例计数递增确认超频，单独记录事件，不计作打出一张牌。

<a id="native-room"></a>

## 四人联机与单进程可行性

核对版本为 Steam Build 27595138。**同一进程可以托管多个玩家的网络对象，现有原版客户端接口只能直接操作一个本地玩家。** 0.3.0 选择真人运行原版，每个 AI 单独运行一个隐藏客户端。

| 环节 | 原版行为 | 实现影响 |
| --- | --- | --- |
| 建房 | `ModeChoiceUI.StartLobby` 请求四人 Steam 大厅，离线时走 `StartLocalHost`。`LobbyManager.OnLobbyCreated` 先切 Steam 传输，再调用 `StartHost`。 | 保留原版模式选择、Steam 连接和邀请。当前只给普通模式的 Steam 房主显示按钮。 |
| 传输 | `GameApp.ConfigureTransport` 给 `MultiplexTransport` 设置单元素数组。Mirror 用传输序号与底层连接号共同映射服务器连接。 | 首次添加 AI 时保留 Steam 在序号 0，追加只监听 127.0.0.1 的 KCP 动态端口。调用该版本私有的 `AddServerCallbacks` 绑定回调，不重启原服务器。升级 Mirror 后须复核。 |
| 入座 | `PlayerManager.OnStartClient` 只在 `isLocalPlayer` 时设置静态实例并请求入座。`CmdJoinLobby` 将玩家绑定到发送连接，`UpdateInfo` 从各连接的 identity 重建名单。 | 单独向名单插入玩家缺少连接和回执。Steam 大厅人数只统计真人，实际合计按 Mirror 连接数限制，最多四人。 |
| 本地状态 | Mirror 的 `NetworkClient.connection`、`localPlayer`、`spawned` 和 `NetworkServer.localConnection` 都是静态字段或属性。`RpcNewGameInit` 覆盖本进程的 `GameRuntimeData.roleTable`。`RoleTable.Instance`、`FightPlayer.Instance` 与 `FightUI` 都指向本地角色或界面。 | 切换角色表无法隔离手牌、技能、事件监听和跨帧选牌。若要单进程完整陪玩，需要另写独立的客户端状态和行动执行路径，不能直接复用本版 UI 驱动。 |
| 准备与推进 | `GameEntryUI.UpdateLobby` 重置准备表。`SetReady` 统计 2P 至 4P。`FightManager` 按连接数等待，`GameServer.CollectRoleTables` 广播收表并按名单人数等待。 | 新人加入时已准备的 AI 重发自己的准备状态。每个 AI 独立提交行动和回合完成。 |
| 存档 | `GameApp` 在线时读取 Steam 身份，`GameRuntimeData` 读取原版 `SaveData.sav`。`ModeChoiceUI.ReturnGame` 选择 `SaveInfo`，`GameServer.StartRole` 按玩家 ID 找回角色。`ReceiveRoleTable` 更新房主本局的角色表。 | 真人保留原版路径和身份。AI 的全局档案各自隔离，联机局内的 AI 角色仍由房主的原版局内存档保存。新建同模式会执行原版 `DeleteExistingSavesForMode`。 |

**验证边界**　离线调用本机 Mirror 的真实回调，先注册一条模拟 Steam 连接，再追加两条模拟 KCP 连接。两种传输共用底层编号 7 时仍分派到不同连接，断开一个 AI 后另外两条连接仍能收消息。该检查没有登录 Steam 或传送网络数据。`tests/BridgeContracts` 验证多人名单、满席和连接中限制、三个 MCP 控制租约、发言归属与房主只读。准备脚本逐份回读 AI 的 `Globals.SavePath`。

**实机范围**　0.3.1 已用一个 Steam 房主和三个本机 AI 完成入房、整备、战斗、失败结算和重新组队。0.3.1 大厅修复版还验证了一次四席续档回到第 2 层地图，以及移除已准备 AI 后用同档案重新加入并准备。2 真人 + 2 AI、3 真人 + 1 AI 和 4 真人无 AI 仍待实测。0.5.3 开局、0.5.4 续档的真人房主和三名 AI 已[通关](playtest.md#steam-clear-054)。0.5.5 完成[订阅包隔离复测](playtest.md#private-055)。

**本机 AI 的 DLC**　0.11.0 在 Steam Build `27755940` 上核对了原版加载顺序。添加队友时，`NativeRoom.Launch` 调用原版 `SteamManager.HasInstalledDlc(DlcContent.AppId)`，核对房主 Steam 身份及本次加载的 `Dlc.GrantedIds`。通过后，[RoomDlc](../src/Entry/RoomDlc.cs) 用一次性 Windows 事件把结果交给这次启动的本机 AI。事件按 DLC、会话、房主、档案和回环端口区分，入房、取消、启动失败或副本退出时关闭。没有信号的副本保留原版离线配置。

副本通过独立存档和离线检查后，在 `GameConfigManager.Init` 加载 Mod 的阶段使用本机原版表构建本次进程的 `DlcContent`。后续由原版执行 `ApplyToLists` 和 `LockedIds.ExceptWith(GrantedIds)`，职业、卡包、准备和续档沿用原版检查。`CardPackUI` 仍按各自档案保存勾选偏好。更改 Steam DLC 状态后要重启游戏并重新添加队友。

<a id="ai-progression"></a>

**离线 AI 的局外进度**　[Seat.Initialize](../src/Entry/Seat.cs) 在主菜单、连接房主前调用 [RoomDlc.UnlockBaseProgression](../src/Entry/RoomDlc.cs)。0.11.1 起只自动解锁原版职业、伙伴、卡包和难度选项，按副本原有的离线 `Dlc.IsBlocked` 排除房间临时授权。`GameEntryUI.ShowCareer` 在 `playCount=0` 时仅列首个职业，因此只将零局 AI 的计数置为 1。真人房主和调试双端不执行这段初始化。

**随机掉落**　原版 `RandomPool` 和 `BlessingChoiceGenerator` 根据档案的 `IsLocked` 过滤候选。0.11.0 的全解锁会把职业技能、战斗合成牌、事件遗物和教程祝福等放进随机池。修复后，初始化逐表遍历原版卡牌、遗物和祝福的默认锁定项，用 `Commands.lockitem` 清除旧解锁标记，再用 `BuySave` 按购买记录恢复「破损表盘」等物品的解锁资格。此过程不会运行购买脚本或重复发货。已有牌组、遗物和祝福实例保持原样，固定奖励仍由原版直接发放。

**卡包勾选**　每席 `CardPackUI` 独立保存勾选。离开大厅时，`OnDestroy` 把本席选择与原有隐藏项写回 `UseCardPack`，根据联机状态增减 `cardpack_13`。普通战后奖励、商店和命运树使用 `CardPackCheck` 按本席启用卡包和 DLC 权限过滤。固定赠送和仓库物品另按各自来源处理。不同卡包组合的[候选数对照](playtest.md#ai-drops)分别列出联机包是否启用。

**旧档整备**　本机 AI 将备选牌移入主牌、装备备用遗物、从私人仓库取物或通过共享仓库存取物品时，沿用虚拟私库对原版物品永久来源的判断。「勾画世界」是职业技能，「弑神武装」「律令：死亡」「流星爆」是战斗合成牌，均不能通过上述操作带入。原版初始牌、固定奖励和永久进化牌仍可带入。事件中的「记忆具现化」会自行消失并换成另一件遗物，不能从虚拟私库领取。

**地图整备保存**　原版 `OutDeckUI.OnDisable` 在地图上发送 `CmdSyncRoleTable`。0.5.4 在房主端 `GameServer.ReceiveRoleTable` 前后检查本房 AI 的主牌和备选实例序列。已有全队同步完成、普通地图打开且原版已将变化写入当前冒险档内存时，调用 `GameSaveManager.Save()`。避免再次调用 `GameServer.SaveGame()` 重置全员收集计数与回调。准备按钮只通知队伍就绪。

**卡面费用**　`ICard` 可将空费用显示为 0，`CommonCardItem` 的正常出牌检查要求 `Expend` 可解析为整数。0.5.4 将缺少数字费用的消耗技能牌标为 `play_blocked_reason=skill_only`。在奖励和商店中保留 `display_cost`，实际 `cost` 为空。正常零费牌、技能按钮、购买和领取资格保持原有规则。

**战斗与过渡阶段**　0.5.5 将生命耗尽、复活和行动权变化纳入连出检查。超时回执按同席同战的提交与生效事件核对。`damage`、`hit_display` 和相邻快照差值分开记录，避免同一命中重复计数。追加奖励、切图和逐字对话期间按原版界面状态限制操作。金币奖励的 `expected_gain` 是本席预计到账，最终以余额为准。详见[接入协议](design.md)。

**已知限制**　Steam 大厅成员数可能与实际空位不一致。AI 离线运行，不共享真人的局外进度或其他 Mod。原版 `CheckMustSameMods` 会对启用的模组列表差异弹窗，必要时显示 AI 窗口查看。原生房主向各 AI 席位发布战况时省略手牌和私有操作候选。MCP 也只提供本席手牌和选牌候选。

## 隔离双端玩家席位

原版出牌接口操作当前客户端的手牌。`Partner` 走召唤物流程。独立队友使用另一个玩家身份。`LobbyManager.StartLocalHost()` 在网络已停止且未切换连接时切到 KCP 并开房。`Commands.connect("127.0.0.1")` 进入本机客户端连接流程。隔离副本已验证双身份、回环监听和同局地图。

启动脚本只在测试副本中移除 `boot.config` 的单实例项、隔离 Unity 玩家设置，并在加载存档前把各自 `Globals.SavePath` 指向副本的 `SaveData`。入口核对席位、会话和存档路径。队友用 `Application.runInBackground` 保持后台更新，按进程 ID 找到本窗口，设置本进程的 `AudioListener.volume`。窗口切换不修改系统音量或原版设置。

## 首版接入点

| 用途 | 接口与限制 |
| --- | --- |
| 加载与观察 | `Witch.Mod.ModConfig` 扫描 `Scripts/Entry.dll` 的静态 `[ModInitialize]` 方法。可用 `AddMethodHookBefore` 和 `AddMethodHookAfter` 读取 `ModHookContext.Target` 与 `Arguments`。 |
| 可见战况 | `FightManager.fightType`、`FightPlayer.Instance.CurPowerCount`、`FightUI.cardItemList`、`FightManager.statuses`、`EnemyManager.enemyList`。单位可读 `StatusManager.InstanceId`、`CurHp`、`MaxHp`、`Defend`，状态和 `actionText` 仅导出界面已公开的内容。 |
| 手牌与目标 | 只读 `canUse`、启用状态、费用、标签、`hasUse`、`CanSelf`、`CanEnemy` 及单位可选性。实际提交定向牌才写入 `hitEnemy` 和脚本目标，调用一次 `TrueUse()`。 |
| 技能 | 按本席 `SkillItem`、`SkillTime`、魔能、人气及已核对的脚本条件筛选。定向技能按目标写入 `hitEnemy`。职业特例仍需逐项验证。 |
| 二次选择 | `FightUI.InIEn` 期间核对 `SelectType`、`SelectedCard`、`SpecialCount` 和确认按钮。只对 `DeckUI.CreateDeckMenuForSelect` 创建的牌堆窗口公开选项，按 ID 重排。选择未完成时不提交普通出牌和结束回合。 |
| 普通牌堆 | `FightUI.CreateDeckMenu` 和 `CreateUsedCardList` 分别来自左下抽牌按钮与已用牌按钮。按需核对当前窗口、按钮和 `UIUtil.CheckClickable`，从 `FightCardManager` 读取相应列表。`DrawCard` 从末端取牌，抽牌堆必须先按实例编号重排。已用牌沿用展示顺序。查询不打开 `DeckUI`，避免执行 `DisplayCard` 初始化和关闭回调。 |
| 队友状态 | `TopStatusItem.OpenBack` 使用 `QueryStatus` 请求目标的 `StatusUIData`。本地顶栏的角色表不完整。只查询实际能点的队友状态按钮，异步返回后复核会话、控制权、战斗场次和可见性。只取状态页可见的生命、金币、四项属性及上限、职业、装备、祝福和战斗状态。 |
| 动作结果 | 将本机 `ActionAfter` 与此次用牌及可见效果关联。`FightUI.NowAnimation` 和 `animationQueue` 只能辅助判断本地演出。验证联机结果还需核对房主画面。 |
| 回合结束 | `FightUI.turnButton` 的有效点击对应本地提交。房主在 `FightManager.CmdAnnounceDone` 按玩家实例去重，收齐后广播 `EndPlayerturn`。用等待提示和阶段变化区分个人提交与全队推进。 |
| 非战斗聊天 | 使用独立的本机消息与房主窗口。自 `ReadyToInit` 进入等待即禁止文字。胜利时 `fightType` 会先变为 `None`，还要等到奖励箱出现或战斗界面关闭。 |
| 原版表情 | 从当前可点的 `EmojiPanelUI` 读取角色已有按钮和 `GifAsset`，核对遮挡与原版冷却后调用 `ShowEmoji`。联机发送由原版完成。用 `DialogueBox.ShowEmoji` 后置回调记录实际展示。没有可用面板时不提供候选。 |
| 事件与地图等待 | `EventUI.TryChangeMap` 关闭本地事件并通知原版。地图准备观察按钮回调是否调用 `MapManager.RequestNextMap`，再等同一 `MapSelectUI.ConfirmNextMap`。本席顶栏 Done 标记仅辅助显示等待。 |
| 状态 | `BuffItem.UpdateTooltip` 可能执行脚本，观察时不调用。用已激活且未清除的 `buffConfig` 获取名称、类型、层数与正数上限、减层量。仅悬停时取原有文本缓存，未悬停用定义解释。 |
| 事件转战斗 | `ReadyToInit` 只表示本席就绪。个人事件出口不同，原版可能改为广播 `MapManager.UserCode_RpcTryChange`，此时清除待入战状态。仅以 `FightInit.Init` 确认新战斗。 |
| 最终结算 | `GameExitUI` 已算分且尚未关闭时，`finish_run` 绑定当前结算页，执行原版最后一次 `NextShow` 对应的 `ReturnAsync`。它负责发奖和离房，销毁界面时保存。双 AI 的已提交确认按本局隔离，释放席位不撤销。`GameExitUI.loss` 明确失败。`BreaksUI.ReturnHome` 也可提前结束，`Fight_Escape` 也会触发 `Win`，因此需同时核对 `MapManager.WinTheGame()` 及原版跳过宝箱的终局关卡实际进入 `Fight_Win.WinLogic`。 |

## 指令到达与状态刷新

空闲时 `CompanionDriver.Update` 约每 120 毫秒采样一次。已联机且由模型控制时，主线程可提前检查本席是否有待处理指令。`StartRoundEnd`、`ActionAfter`、`FightUI.SelectInit`、本席 `CmdAnnounceDone`、牌堆选择窗口开关、手牌恢复可操作和已观察到的演出队列转空也会触发提前采样。每次执行前仍检查当前连接、控制权、决策编号和实际候选。

操作后重新采集本席状态，先发布快照，再写对应请求的回执。技能脚本返回的同一帧可能还没有选牌窗口，此时清掉旧候选并尽快复查。`DeckUI.CreateDeckMenuForSelect` 的创建帧不提供选牌。之后退出按钮是否能通过 `UIUtil.CheckClickable` 可能继续变化。同一牌堆窗口仅 `min` 和 `early_finish` 随之变化时保留决策号，提交时仍核对最新选择数量、卡牌实例及退出按钮。重新开窗、候选顺序改变或已选顺序改变都会关闭旧决策。

Build `27755940` 的 `MapSelectUI.TryContinue` 会检查地图完整性、网络状态和请求间隔。`SelectMap` 通过遮幕和动画检查才会调用 `RequestNextMap`。原版服务器在正常过图和缺失节点或骰子时都会清空准备标记，只有正常推进才广播 `RpcNextMap`。因此请求已发出后禁止重复点击，等对应地图的确认回调再恢复操作。断线及换局清除等待。

收到回执时，联机伤害可能还在同步。验证最终结果要结合 `observed`、房主端的 `visible_change` 和最新数值。参见[回执与等待参数](design.md#减少重复读取)和[延迟实测](playtest-history.md#latency)。

## 本席手牌和公开出手时机

- `FightUI.ProcessCreateCardQueueAsync` 分帧建立手牌。`CommonCardItem.DrawEffect` 和 `AttackCardItem.DrawEffect` 在牌已入手后才重新启用输入。只看建牌队列是否为空，会在中间窗口提交并收到 `stale`。连出下一张时检查本席 `hand_ready`，沿用每张一次的 `DecisionWindow` 和原版出牌路径。0.7.0 的 `act` 要等本席手牌就绪，独立的 `Deck` 选择窗口除外。
- 本席的 `BurnCard{InstanceId}` 可来自 `CardItem.InternalBurning` 或 `ScriptExecutor.BurnCardByData`。只从已触发的 `BurnData.data` 记录牌的身份，不读抽牌顺序。吞噬可能复用动画，不能按动画判断焚毁。可见仪式只在本地化说明有 `{ThisCount}` 占位时读取这一个数字，不调用会运行脚本的 `UpdateTooltip`。

- `TopStatusItem → QueryDeck → OutDeckUIData` 传递携带与备选卡牌。Mod 从本席 `FightUI.cardItemList` 采集手牌，供本席 MCP 读取。职业技能可能把多张手牌变成同一个 `DataConfig`，因此可操作 ID 同时包含 `DataConfig.InstanceID` 和本机卡牌组件实例号。
- `FightManager.fightType` 提供阶段，`Fight_PlayerTurn.StartRound` 和 `StartRoundEnd` 可辅助定位回合开始。无法行动的单位可能跳过部分回调。实际发牌情况和能否操作仍看当前界面。
- `Fight.ActionCommand.UseCard` 主要携带 `cardData`、`isBurning`，来源可从 `ActionCommandBase.From` 取得。两端各自监听本机扣费前的 `Action{InstanceId}` 记录原版已受理的用牌。职业技能记录 `SkillItem.RunScript("UseScript")` 前后的信息。
- `EventCenter` 的 `ActionAfter{InstanceId}` 可配合 `ActionData` 核对当时的可见变化。时之笼等延迟效果仍需继续观察。重用同一张牌会另记序号。双方投票重开会直接收到 `Init`，即使界面没有关闭也划为新战斗。
- `NormalMapManager.WinTheGame()` 只判断楼层。关底的 `Fight_Win` 以及原生结算都要核对。`GameExitUI.loss` 影响清零、通关记录和结算剧情，`ReturnAsync` 只在该值为假时记录通关。假战斗可能通过 `Fight_Loss` 转为逃跑，未实测这条路径后继续获胜时的原版标志。即便战斗记录为胜利，也不能覆盖原版失败结算。
- `FightUI.Yes` 会先设置私有 `selectConfirmed`，协程可能还要等所有手牌动画完成。此时不允许重新确认。`DeckUI.CreateDeckMenuForSelect` 的第 2 个参数是已选列表，原版按点击顺序追加或删除。第 3 个参数是来源集合，不按来源顺序导出。接管后仅补选剩余数量，已选顺序变化使旧决策失效。
- 「悲悯」(`Crowdfundingcard_67`) 的原版 `InitScript` 和 `UseScript` 分别读取当时的目标生命。基础伤害取目标当前生命整除 2，自伤取自身生命上限乘基础伤害后整除目标生命上限（分母至少为 1）。观察阶段只读现有卡面，禁止为了更新预览改写目标或执行脚本。
- 「结构防护」(`SpecialBuff_HJE_AbsoluteShield`) 的 `ClearScript` 会移除 `buff_limitdamage`。最后一层复活后，同一回合仍可能受到伤害。MCP 只提示此例外，保留原版状态原文。

## 选怪、商店与个人构筑

| 需求 | 静态核对结果 |
| --- | --- |
| 房主决定遭遇 | 普通联机下 `MapManager.SelectMapOnServer` 限制非房主选择。`MapSelectUI.TryContinue` 中的准备流程需要按席位验证。战斗目标选择走单独的牌和技能路径。 |
| 奖励入口 | `BattleRewardsUI.RandomSetCard` 和 `RandomAddBless` 都将 `RewardType` 设为 `Bless`。按 `cardIcon` 区分入口，`CardCount` 在进入三选一时递减。原版结束时会把未开组折为金币，因此剩余组数非零时不提供 `finish_rewards`。 |
| 战后金币 | Build `27728236` 的 `SetMoney` 把同一个结算金额用于该行说明和 `CreditBattleMoney`。预计到账只需按余额上限截断，不能再乘倍率或用所有未领金币之和 `pendingMoney`。Build `27595138` 的面板仍有私有字段 `Money`，按基础额和领取时的倍率计算。 |
| 三选一 | `CardChoiceItem.FadeIn` 在翻转结束前设置 `canClick`。等牌面转正、效果文字可见后再读现成文本，避免重新执行 `DataUpdate` 的 `InitScript`。实测 `Front/Icons` 缺失时原版回调未恢复 `ObjectGroup` 的碰撞器，但 `Trigger` 子节点的 `Image` 仍由 `GraphicRaycaster` 命中。按实际 `Button` 的启用与交互状态及备选容量绑定入口。`CardChoiceUI.Select` 将同一 `DataConfig` 加入 `UnCardList` 后延迟关闭。 |
| 初始与当前构筑 | `GameRuntimeData.UseCardPack`、`CardPackCheck` 对应本局卡包及筛选。`SlotMachineManager.BuildInitialLoadout` 存在随机与固定来源。开局生成完成后分席记录 `RoleTable.Career`、`cardList`、`UnCardList`、`relicList`、`WithoutArmedRelicList` 和 `blessingConfigs`。职业表无法单独还原本局套牌。 |
| 购物 | `MapManager.RpcLoadMap` 后本地 `ShopUI.SetShopItems` 设置商品。`ShopItem.TryBuy` 检查金钱和备选区等条件，`ShopUI.Flushed` 涉及刷新花费。按队友本机商品和 `RoleTable.Money` 操作，不能用房主画面的商品次序代选。 |
| 出售卡牌 | 只列本席活动商店的 `SellItem`。查询不调用会写 `ifEquipped` 的 `CanSell`。按当前 `cardList`、`UnCardList` 核对实例及所在区，排除永恒牌、Slot 模式诅咒和会使主牌少于 `CardBottomCount` 的出售。新版使用原版只读的 `ShopCardSale.IsBlocked` 和 `BasePrice`，不在观察时调用 `TrySettle`。成交后核对余额和两区中的实例。 |
| 入库与装备 | 新牌进入 `UnCardList`。遗物先进入 `WithoutArmedRelicList`，随后可能自动穿戴。满槽首次购买出现入库警告时主画布禁止射线，原版弹窗仍在上层画布接收点击。只绑定本席购买触发的同一窗口，确认前重新检查货位、实例、标价、余额及按钮。过场幕布仍阻止交互。 |
| 牌组右键 | `ShowCard` 给出移动和一项移除操作。普通界面 `DecomposeItem` 销毁卡牌，真实费用来自牌槽 `DestroyCost`（20 加本局 ExpensiveCard），需余额足够。商店、命运树或铭刻界面内为 `SellItem`，收款。两者检查最低张数、永恒和 Slot 诅咒，普通模式下移除诅咒还需要智慧达到费用（出售时为 20）。成功即生效，无二次确认。 |
| 出售遗物 | 商店取 `ShopUI.TopRelicPrefab` 同层的装备图标，结合地图、商店顶栏 `RelicItemConfig` 按实例去重，优先使用本席可点击的商店图标。营地个人背包使用 `SafeBoxUI`。仅在行动时打开菜单并核对所属实例和唯一的本地化按钮，稀有度基础价为 70 倍。拒绝按菜单位置猜测，排除仓库列表和他人的装备。 |
| 事件与法术提示 | 读取已开放的事件选项 `KeywordDisplay.text` 到 `tooltip`，不执行选项脚本。万法显示的素材图标来自 `SpellChain`，`spell_chain` 保留原始顺序。第五个图标的 `next_spells` 使用原版只读 `GetAllDharmasNextCardIds`，展示可能结果，实际获得以手牌为准。 |
| 调整牌组与换装 | `TopBarUI.OnhasCardDeckBtn`、`OutDeckUI` 和 `ShowCard.MoveItem` 对应牌组调整。`RelicItemConfig` 对应非战斗装备操作。`SafeBoxUI` 与共享的 `WarehouseUI` 权限不同，个人整备不能顺带操作公共物品。 |

MCP 用当前 `sell_card` 行的 `ref` 和 `price`（含 0）提交，桥接按本窗候选还原原版 `instance_id`。候选的 `zone` 区分 `deck` / `reserve`，有铭刻时附 `seal`。售牌不可撤销。

Build `27728236` 的顶栏遗物和两处售牌菜单均用 `RoleTable.GetSaleProceeds` 计算标价与预计到账。营地个人背包和旧版菜单继续用含幸运的 `MoneyCal` 显示标价，实际到账受金币倍率和余额上限约束。例如同一件遗物可在顶栏显示 70 金，在营地显示 75 金，两处预计都到账 70 金。

出售或卸下遗物时，若菜单归属不符或没有唯一可用的匹配按钮，关闭菜单并返回 `stale/native_state_changed`。已点击却无法确认结果时仍返回 `unconfirmed`，禁止自动重发。

## 整备厅

依据 Steam Build 27595138 的 `Breaks`、`WarehouseUI`、`SafeBoxUI` 预制体与游戏程序集核对。真人房主继续手动操作。每个 AI 使用自己的客户端和档案。

- **食物**　`Breaks/Break-Night/com/eatList` 有六个带按钮的 `FoodItem`。点击调用本地 `EatFood`，倒地先恢复到 1，再按当前生命乘表中 `Hp` 百分比取整加 5，受当前上限限制。随后上限增加 `HPPercent × 2` 点，`RoleTable.MaxSan` 同时补回等量生命。这条按钮路径没有发送 `RpcEatFood`。AI 只点击实际存在的按钮，等待帧末销毁后重新观察。
- **共享仓库**　`BreaksUI.Awake` 重置本席次数。每个整备厅最多交入两张牌和一件遗物，取出一张牌和一件遗物。`WarehouseUI.MoveCheck` 会直接扣次数，预览仅读取计数。提交调用 `WarehouseItem.TryMove`，排除 DLC 限制、永恒牌、跌破主牌下限和备选区已满时取牌。送出走 `RpcSendItem`，取出走 `RpcGetItem`。房主按实例判定库存，同时申请时可能已被其他人取走，提交回执不保证到账。共享牌进备选区，遗物优先装备，满六件后进备用区。
- **私人仓库**　`SafeBoxUI` 本席真实库存与虚拟候选共用 `GetCardInBack`、`GetRelic`，每局各允许带入一件，重开窗口或到达下个普通休息点不会重置。`PutItBack` 会先消耗机会再检查卡牌容量，因此提交前先确认主牌或备选区有空位。卡牌优先入主牌，遗物满六件入备用区。真实库存沿用 `SafeboxSave`。未提供存入和丢弃操作。
- **遗物顺序**　`BlessingRelic.Init` 按 `RoleTable.relicList` 顺序加入遗物，`Apply` 依次执行 `FightScript`。原版同栏拖拽会直接返回，跨栏重新装备会触发集合的新增处理。排序使用 `ObservableCollection.Move` 和对应槽位的 `SetSiblingIndex`，保留原实例和备用区，顶栏走原版属性变化通知。仅接受当前装备的完整排列。

### 本机 AI 的虚拟私库

0.11.0 引入虚拟私库。只有普通模式的本机 AI 在休息室打开个人背包时提供虚拟候选。真人、调试双端和共享仓库不提供虚拟库存。0.11.1 起对真实私库取物、共享仓库存取和[旧档整备](#ai-progression)也检查原版物品是否有永久来源。

- **物品**　[PrivateStock](../src/Entry/PrivateStock.cs) 只筛选原版可用定义，检查物品及所属卡包的 DLC 权限和卡包解锁状态。本局卡包勾选控制掉落，不限制以往可存入的物品。默认锁定的物品仅收录有明确永久来源的初始牌、固定奖励和永久进化目标。职业技能、临时生成物、永恒牌和缺少必要配置的条目排除在外。
- **领取**　按窗口和页签缓存候选 ID。观察时不创建物品或执行物品脚本。提交按 `DecisionWindow` 校验目标并复查权限，仅为所选定义创建一个新实例，按 `ShowHadItems` 初始化 `SafeBoxItem`，通过原版 `PutItBack` 转入本席构筑。虚拟物品不会批量写入 `CardData` 或 `RelicData`。
- **金币**　`BreaksUI.Awake` 将 `SafeBoxGetMoneyCount` 重置为 5。`ChangeMoney` 每次从仓库扣余额的十分之一，至多 200，角色得到其中一半，随后应用 `MoneyMultiplier` 和钱包上限。仅在原版取款按钮可用时提供操作。[CampRules](../src/Entry/CampRules.cs) 在同步调用期间为本席提供足额虚拟余额，逐笔检查次数和钱包增量，在 `finally` 恢复原余额并刷新显示。没有收益时不点击。

在 Build `27755940` 的本机表和游戏程序集上离线模拟 Steam 授权。排除「记忆具现化」后，启用 DLC 时有 22 个职业、21 个可见卡包，私库候选为 315 张牌、164 件遗物。未启用时分别为 18、19、279、154。实机结果还取决于原版数据缓存、窗口、已用次数和容量。[隔离双端实测](playtest.md#ai-drops)只查阅了库存，未领取物品。

## 既有实测与资料

2026-10-19 的毒伤样本从 `StatusManager.Hit` 经 `ApplyDamage` 写入 `CurHp`，治疗样本经 `ApplyHeal` 写入同一属性。曾观察到请求治疗到 182、实际结算到上限 179。向智能体报告 HP 变化时以结算值为准。这些样本未覆盖联机同步或全部伤害来源。

当前[知识库](knowledge.md)使用 `reference/game-data/raw/` 下新提取的配置及中文文本。按 `GameConfigData` 的规则跳过字段说明行，去掉 ID 中的星号，保留表名大小写。`LocalizeEx.Description` 会在运行时填入动态数值。旧根目录的样本未进入索引。常见判定的静态依据见[规则笔记](rules.md)。
