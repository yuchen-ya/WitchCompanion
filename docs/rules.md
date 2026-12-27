# 原版战斗规则与联机约定

依据本机 Steam 版 Build `27595138` 的 `Witch.dll` 静态核对。牌、职业、难度和状态脚本会改变战斗数值。对局中以实时手牌、目标状态、阶段和结算结果为准。脚本组合、特殊资源和联机结算顺序仍需实测。

## 联机选牌与构筑约定

房主决定路线和遭遇。各席自行选择职业、技能搭配、本源和卡包。新局先根据被动、资源、费用和生存需要比较可选包，允许队友选择相同的组合。重连或续档时用 `get_build` 和 `get_history` 复原思路。每次拿牌、选遗物、铭刻、进出商店与整备时都看近期实战中的触发频率、抽牌、费用和防守缺口。保留有价值的低阶联动，换掉低收益过渡牌，给下一组预留容量。未知代价先查关联词条和规则。

本房约定有合法办法就领牌。逐组打开卡牌奖励，翻面后先选想要的实例。备选满时，若主牌能容纳，优先考虑调入有用备选。否则比较可淘汰备选的分解报价、保护条件和余额。只删主牌无法腾出备选位。商店卖牌收钱，普通牌组分解花钱，移牌不收费。每步核对两区实例、容量与余额，返回后认准原组三个实例再领。核实新牌已入组和剩余奖励后继续。

请求过期先查实效，再按新候选重判。没有变化时停手核对，不重复扣款。满位、动画、过期和想精简牌组都不足以跳过。确实无解时说明阻碍、可选处理并保持可接管，只有房主当局明确授权才可跳过。领完及时离开，有 `map_ready` 就主动准备，房主还在铺路线时等待。文字与表情各自排队，送出后继续操作，战斗中只用表情。

## 卡牌费用与能量

连出前核对当前实例的鬼牌标记、重复施放和自伤代价。生命归零或发生复活时先停下，等新决策再核对实际生命和行动权。`submitted_count` 只统计确认提交，`observed_count` 统计已观察到执行的张数。只有对应本席本战的出牌事件才能补认超时回执。暂缺快照时只读等待，不要重发或重新认领。

查战斗伤害时，`damage` 的数值包含护盾。`hit_display` 是远端显示值，不能与同一次命中的本地记录相加。只知道生命差、没有来源证据时保留未知。

选牌、购物和组牌时，先检查 `play_blocked_reason`。标有 `skill_only` 的职业技能缺少原版手牌费用，无法作为普通手牌打出。奖励和商店中的 `display_cost` 保留卡面显示值，实际手牌费用 `cost` 为空。不要把这类牌当作零费牌选入循环。原生职业技能仍按技能按钮、冷却和合法目标使用。

手牌以基础费 `Expend` 乘玩家当前的费用倍率 `CardCost`，取整数后加上该卡的 `TotalExCost`、`ExCost` 和 `OnceExCost`，最低为 0。原版可支付检查用这套计算，实际扣费会先把乘倍率后的基础部分限制为最多 4，再加费用修正。费用显示还有自己的计算，因此遇到高倍率或特殊费用时，牌面、可支付检查与实际扣费可能有差异。正数扣费触发耗能事件，扣后能量为 0 时触发无能量事件。成功出牌会清除牌的一次性费用修正，结束回合也会清除手中牌的一次性修正。

在 MCP 手牌中，`required_power` 是出牌前必须拥有的魔能，`cost` 是按当前状态预计会扣的魔能。以超越次元（`Crowdfundingcard_16`）为例，基础费 18、倍率 1、费用修正合计 −1 时，门槛为 17，预计扣费为 3。此时持有 6 魔能也不会出现普通出牌候选。实际出牌还要满足原版的其他条件，结算后的净变化会受回能等效果影响。

装备超频协议（`relic_35`）后，在魔能不足时尝试用牌会触发 `NoPowerWhenTry`。原版遗物脚本每件先给 1 点魔能，再按本回合该件已触发次数加一的平方造成基础伤害，最后递增计数，回合开始时重置。单件前三次为 1、4、9，与本版本卡面描述不同。实际生命变化受其他效果影响，可能致死。MCP 用 `overclock` 单独提交一次，牌仍在手里，不会自动再出。

原版依据为 `CommonCardItem.UseChecker`、`CommonCardItem.TryUse`、两种卡牌的 `TrueUse`、`ICard.SetCardMsg` 和 `FightUI.TurnBtn`。

## 魔化与生命代价

魔能之心（`card_7`）关联魔化（`buff_eclipse`）。出手前先考虑回合末的致死风险。该状态的清除脚本连续两次请求失去 9999 生命，不能把清除当成安全解法。实际生命和复起看结算。

## 职业技能冷却与特殊费用

技能要求处于玩家阶段、角色能行动、允许出牌，并且该技能已登记的冷却值到 0。附带人气费用的技能还会检查现有人气。该费用等于基础人气加上每次递增值乘以该技能此前的成功扣费次数。脚本成功扣减后会更新人气和下次费用。需要指定对象的技能在选定目标后运行其使用脚本，技能的其他条件和效果由具体脚本决定。

奈奈的可食用厄运（`careercard_2`）在造成伤害前按每种负面状态分别计分。每种取稀有度乘层数后整除 5，最少 1、最多 10，再求和。没有负面状态则为 0。22 层灼烧和 4 层易伤的稀有度均为 2，分别贡献 8 和 1，合计 9。对非自身目标先造成基础 5 点伤害，再移除负面状态并给自己增加厄运魔能。使用技能前留意目标是敌人还是己方。

厄运魔能（`buff_DoomPower`）与当前回合的普通魔能分开记录。层数变化脚本按变化后的总层数增加最大生命值，同时把总层数写回个人资源。首次从 0 变为 9 层时，生命上限增加 9 点。后续依当前实际层数重新核对。

噩梦原型（`Partner_10003`）提供复合厄运（`blessing_40`）。自己给其他对象施加负面状态时，原版检定值超过 80 才会额外叠加同一种状态 1 层。检定受幸运影响，追加层数不会递归触发自身。该祝福不直接改变吞噬时的计分公式。

`careercard_22` 和 `careercard_23` 首次都要 4 点人气，此后每次成功支付分别增加 2 点和 1 点。核对当前 `popularity_cost` 与可用人气。

原版依据为 `SkillItem.TryUse`、`SkillItem.CheckRayToEnemy`、`SkillItem.TrueUse`、`ScriptExecutor.CanAffordIdolPopularity` 和 `ScriptExecutor.TrySpendIdolPopularity`。

## 出牌条件与目标选择

普通出牌要求本地玩家阶段、允许出牌、角色可行动、牌可交互并通过费用及可用性检查。`Unusable` 标签或 `Usable = 0` 会阻止出牌。手牌处于二次选择时按弹窗要求处理。定向牌默认可以选敌人，选自己需要开启 `CanSelf`，具体牌还受 `CanEnemy` 和卡牌脚本限制。选中对象必须启用，敌人及其他非玩家行动单位还要有正数血量。玩家对象可以进入选目标流程，倒下目标能否吃到效果取决于具体效果。应以单位实例核对明确的目标，原版直接用牌路径存在回退到列表首个敌人的情况。

以 `targets` 里的实例对照 `relation`、名称、身份、层数和存活状态，不能按列表位置猜目标。普通攻击指向敌人。友方增益、自身解控和消耗敌人负面状态可以有不同的最优目标。目标消失后重新评估。

原版依据为 `CardItem.HandleSelectModeClick`、`CommonCardItem.TryUse`、`AttackCardItem.CheckRayToEnemy`、`AttackCardItem.IsSelectableTarget`、`AttackCardItem.TrueUse` 和 `SkillItem.IsSelectableTarget`。

## 出牌顺序、连用与延迟结算

一般出牌先触发用牌事件，再扣能量并检查按用牌次数衰减的状态。随后进入牌效果脚本，通常先执行 `PreUseScript`，再按本次使用次数执行 `UseScript`，随后触发 `ActionAfter` 并交给界面演出。一次用牌可以重复运行效果，次数可由角色状态与单牌修正同时改变。`Instant` 标签走时之笼缓冲，标记的效果在对应时机释放，不能只凭 `ActionAfter` 推断伤害已结算。弃牌与效果的先后还会受原版 `LateThrow` 设定影响。预计目标会被队友抢先击倒时，下一张牌出手前应重看目标和可用资源。

封装（`timekeeper_12`）牌面写等量抽牌。本版使用脚本排除带 `Froze` 的手牌。没有符合条件的牌就返回，否则逐张焚毁，将效果存入时之笼（`buff_timelock`），请求抽取符合张数加一。实际入手还要看手牌上限与可用牌。

原版依据为 `CommonCardItem.TryUse`、`CommonCardItem.UseCallback`、`CommonCardItem.TrueUse`、`AttackCardItem.TrueUse` 和状态表 `buff_timelock` 的结算脚本。

## 检定骰、阈值、重掷与超过 100

检定骰的基础范围设为 1 到 100。实战点数会加战斗中的当前幸运，并可再被检定事件修正，最终点数可以超过 100。普通随机骰用 `DefaultDice`，可以指定范围且没有幸运加成。关键词说明写的是点数严格大于阈值才成功。通用 `DiceCheck` 实际使用大于等于，理智检定和万法使用这一路径。直接掷骰的牌或遗物可以自定比较方式，例如混乱投枪在 40 成功，法师资格证书的效果则要求严格大于 80。

奖励骰和厄米娅的骰子会多掷一次，取点数较高的结果。结算用回调修正后的点数，演出可能先显示单次掷骰。正好 100 不进入脚本的 `> 100` 分支。超过 100 的追加收益由具体脚本实现。混乱投枪把命中次数从 4 次增至 8 次，法术灵感把抽牌量从 3 张增至 6 张。通用 `DiceCheck` 只传递一次成功或失败，使用该函数的效果不会因此自动追加。职业技能混沌操纵重选的是当前混沌标记的效果。

原版依据为 `Dice.Default`、`Dice.Roll`、`ScriptExecutor.DiceWrapper.Roll`、`ScriptExecutor.DiceWrapper.InternalRoll`、`ScriptExecutor.DiceCheck`，以及关键词 `CheckDice` 和卡牌、遗物脚本 `Crowdfundingcard_29`、`Crowdfundingcard_30`、`Crowdfundingcard_34`、`CrowdFundingRelic_45`、`relic_2`、`careercard_7` 和 `veilcard_11`。

## 唤神、神启与上一张牌

唤神 `Combo` 的通用处理增加 1 层神启，再从抽牌堆找有唤神标签的牌，移到抽牌位置并发起一次抽牌。实际能否入手仍受牌堆和手牌上限影响。神启会增幅部分唤神效果，打出其他牌通常减 1 层。额外效果由卡牌调用 `ComboCheck` 来决定。词条只提到上一张也有唤神，实装在本地 `LastCard` 为空时同样通过，因此首张牌就有机会触发。`LastCard` 在战斗界面初始化时清空，常规回合切换不会重置它。

原版依据为 `CommonCardItem.UseCallback`、`ScriptExecutor.ComboSc`、`ScriptExecutor.ComboCheck`、`ScriptExecutor.PlayerInfo.LastCard`、`FightUI.Init`，以及关键词 `Combo` 和状态 `buff_revelation` 的脚本。

## 素材、万法与法术序列

万法按本回合打出的素材维护 A、B、C、D 序列。素材组合按字母排序匹配，A 后 B 和 B 后 A 都对应授法。如果新打出的素材已在当前序列里，当前序列会重置为该素材。成功产生一张进阶法术后会检定 30，达到 30 可额外制造素材 D「灰色寂灭」。每种配方同回合只发放一次，回合开始清空记录。状态说明写每回合最多添加 10 次、生成牌带焚毁，脚本的计数在发放前以 9 为阈值，并给生成的法术附加的是碎裂 `Fragmented`。判断是否继续堆素材时应查看当前法术序列与实际获得的牌。

原版依据为 `StatusManager.UpdateAllDharmasSpellList`、`StatusManager.GetAllDharmasCardIdBySequence`、`ScriptExecutor.DiceCheck`，以及关键词 `SpellComponents` 和状态 `buff_AllDharmas` 的说明及脚本。

## 手牌去向、消耗与回收

焚毁卡牌与敌方的灼烧（`buff_burn`）各自结算。灵感交换（`universalcard_20`）会要求选择焚毁的手牌。看到 `Burn` 窗口时按 `min`、`max` 选牌，实际焚毁以 `burned` 事件为准。降临者（`buff_ritualbloodsacrifice`）使手牌获得焚毁词条，每焚毁一张牌，超魔增加 1，达到 10 时获得 444 层超凡并结束仪式。其他效果也可能影响超魔，优先看状态的实时 `overmagic`。

普通用过的牌进入弃牌堆。`Burnout` 在使用时消耗，`Fragmented`、`Annihilation` 或 `NeedRemove` 还会尝试从角色牌组移除对应牌。`Recycle` 牌一般仍可留在手中再次使用。`Ouroboros` 牌通常回到抽牌堆，而其他移牌效果可以改写这个去向。弃牌与消耗有各自的脚本和事件。需弃牌或消耗的选择中，`Froze` 牌受到限制，按当前弹窗中的合格牌选择。

原版依据为 `CommonCardItem.TryUse`、`CommonCardItem.UseCallback`、`CommonCardItem.ReturnToDrawPile`、`CardItem.InternalThrow`、`CardItem.InternalBurning` 和 `CardItem.HandleSelectModeClick`。

## 普通伤害、真实伤害与护盾

普通伤害通常取决于出手方的伤害倍率、加值和目标的受伤修正。真实伤害采用单独倍率，持续伤害 `Dot` 在 `ScriptExecutor.Damage` 的通用路径直接传入脚本给的数值。是否绕过护盾由对应伤害类型的配置决定。可被护盾抵挡的伤害会先扣护盾，剩余部分扣血。全额抵挡仍消耗护盾，只扣护盾的分支不触发掉血分支的 `Hurt`。部分单位的效果还会对失血量设置上限。护盾数值至少为 0，获得量可能随增益和来源改变。

原版依据为 `ScriptExecutor.Damage`、`StatusManager.DamageCalculate`、`StatusManager.UnDamageCalucate`、`StatusManager.Hit`、`StatusManager.DefenceCalculate`、`StatusManager.Defend` 和 `CustomDamageType.ApplyDamage`。

## 增减益层数与触发时机

同一单位再次获得同 ID 状态时，通常在原有层数上增减，并应用状态配置的层数上限。降到 0 时通常清除，允许零层的状态可继续存在。按回合、按出牌、按受击减少的层数分别由状态配置控制。按受击减少的检查在命中结算后进行，护盾挡住全部伤害时仍可能发生。状态可以注册回合开始、出牌、受伤、变化等事件，什么时候触发及触发几次要看状态自己的脚本。判断状态是否还有作用时，应同时看当前层数与触发条件。

原版依据为 `BuffBarUI.AddBuff`、`BuffBarUI.CheckAllBuff`、`BuffItemConfig.Level`、`BuffItemConfig.DurationCheck`、`BuffItem.BuffProcess`、`CommonCardItem.TryUse`、`StatusManager.Hit` 和 `FightUI.TurnBtn`。

## 生命值、理智与治疗

战斗内以 `CurHp` 和 `MaxHp` 表示当前及最大生命。本地玩家血量同步到角色的理智。治疗通常先应用 `HealMultiplier`，再写回血量。超过上限的部分触发溢出治疗事件，若目标有溢出转盾效果，可按其转化率加盾。伤害数字、请求治疗量和最终血量差可能不同，规划生存和收尾时应核对血量及护盾的实际变化。脚本直接改血与走受伤或治疗管线会触发不同事件。

原版依据为 `StatusManager.CurHp`、`StatusManager.Heal`、`CustomDamageType.ApplyHeal`、`ScriptExecutor.ChangeHp` 和 `ScriptExecutor.PureChangeHp`。

## 回合开始、能量恢复与抽牌

角色正常进入玩家回合时，低于上限的能量补到上限，已有超额能量可以保留。回合开始事件之后，按当时的 `RoundCard` 请求抽牌，实际抽取受手牌上限和牌堆可用量限制。抽牌堆不足时，游戏可将弃牌堆洗回；抽牌从牌堆末端取。无法行动或已经倒下的角色会走跳过或结束流程。同一回合前后的护盾应以快照为准，通用回合逻辑中的全体清盾调用还受调试开关控制，具体效果也可主动清盾。

原版依据为 `Fight_PlayerTurn.Init`、`FightPlayer.DoAction`、`FightUI.CreateCardItem`、`FightCardManager.RandomIndex`、`FightCardManager.DrawCard` 和 `Commands.DebugClearAllShields`。

## 回合结束、弃牌与保留

点击结束回合后，原版先停普通出牌，等待各类选择和待创建手牌处理完成，再触发回合结束效果。带 `Nihility` 的牌在结束入口消耗。通常剩余牌会被弃掉，带 `Retain` 标签的牌可以留下。角色有额外保留张数时会进入选择，确认后选中的牌和自带保留标签的牌都能留下。弃牌和保留处理结束后才提交个人完成状态。

原版依据为 `FightUI.onChangeTurnBtn`、`FightUI.TurnBtn`、`FightUI.RemoveAllCardsAfterBurn` 和 `FightUI.Wait`。

## 联机回合与战果同步

玩家阶段各席位处理自己的手牌。每个人先完成本地回合流程，房主按玩家实例去重收齐后，广播玩家阶段结束。个人完成和全队进入下一阶段是两个时点。敌人和召唤物等按行动队列及对应阶段推进。房主准备行动意图并同步给客户端。涉及其他玩家的效果可能经联机事件转送，应按最新的阶段、双方可见状态和已结算结果安排下一步。

原版依据为 `FightPlayer.DoAction`、`FightManager.CmdAnnounceDone` 的服务端实现、`FightManager.EndPlayerturn`、`FightManager.DOAllAction`、`FightManager.ChangeUnit` 和 `ScriptExecutor.TrySendOnlineEvent`。

## 敌人意图、行动顺序与打断

每轮的敌方或召唤物意图来自其行动牌，行动张数、冷却和脚本会改变候选项。显示中的行动和目标取自当前意图，实际执行时仍会取用牌并运行目标及效果脚本。倒下或无法行动会跳过或中断该单位剩余行动。已选的目标如果变化，先核对敌人当前意图及存活状态再安排挡伤、打断或收尾。最后一名敌人被确认击倒时，游戏会先检查是否还有下一名轮战敌人，再尝试进入胜利结算。

原版依据为 `FightManager.DOAllAction`、`OtherObj.DoAction`、`OtherObj.ActionJudge`、`ObjectAction.ActionShow`、`ObjectAction.ActionExecute`、`ObjectCard.UseCard` 和 `StatusManager.EnemyDead`。

## 倒下、全队失败与复起

无瑕水晶花（`Crowdfundingcard_74`）每次使用请求抽一张，增加 1 加当前飞升次数的重生，然后递增本次冒险的飞升计数。通过 `keyword_Ascension` 与 `buff_rebirth` 核对成长和复起条件。获得重生层数不保证马上复起。

当前或最大生命降至 0 或更低时进入倒下判定。引擎先检查可用复活次数，再检查至少 30 层的 `buff_rebirth`。成功复活会按最大生命的一定比例恢复并退出倒下状态。仍倒下的本地玩家在玩家阶段会进入结束流程。联机战斗中，服务端确认队列中的所有玩家均倒下、生命条件成立且均未处于复活过程后，才进入失败结算。

墓碑功能开启时，玩家阶段倒下的玩家可能带有尚未消耗的墓碑复活标记。队列中的玩家在玩家阶段对该目标造成符合条件的命中时，结算可把伤害转成恢复，累计到最大生命后消耗标记并复起。标记按玩家记录，消耗后同一战斗中无法再次标记。普通治疗增加血量，复起仍需对应机制确认。联机中应查看倒下状态、阶段与实际结算，特定卡牌及跨客户端的复起组合需要实测。

原版依据为 `StatusManager.CheckDead`、`StatusManager.TryResurrectFromLiveCount`、`StatusManager.TryResurrectFromRebirthBuff`、`StatusManager.Resurrection`、`StatusManager.TryMarkFirstDeadRevive`、`FightManager.CheckDeadOnServer`、`FightManager.CanTriggerFirstDeadRevive` 和 `CustomDamageType.ApplyDamage`。
