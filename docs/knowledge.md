# 游戏知识库

[项目首页](../README.md) · [交互设计](design.md) · [原版判定与例外](rules.md) · [验收](playtest.md#knowledge)

AI 需要同时知道“这张牌通常做什么”和“我手上的这张现在能打多少”。前者由本机原版资料和判定笔记回答，后者由对局快照回答。[实时队友服务](design.md)在读取对局时按 ID 关联定义。也可以不启动游戏，直接检索资料或关联一份 JSON 快照。

## 现在就能查

首次使用或更新游戏后，先[从本机原版提取资料](#从本机原版重建)。实时队友和只读 MCP 都在启动时读这些表。若启动时提示缺少 `raw/text/career.csv`，请在当前项目中重新提取并重启服务。下列查询在仓库根目录运行，只使用 Python 标准库。

```powershell
python scripts/knowledge.py 赛琳妮
python scripts/knowledge.py 统合之约
python scripts/knowledge.py 检定
python scripts/knowledge.py --ids card_7 timekeeper_12 Crowdfundingcard_74
python scripts/knowledge.py --ids career_1 career_14 careercard_19 onlinecard_2 enemy_10001 buff_toxin
python scripts/knowledge.py --state docs/example-state.json
```

- 搜索按 ID、名称、称号、背面名及效果文字检索，精确名称优先，保留同名候选。例如“统合之约”同时命中卡牌 `luckycard_2` 和卡包 `cardpack_13`，需要按 `kind` 和 ID 选用。每页 8 条，`--offset 8` 取下一页。精确 ID 返回自身及已关联的规则。查询“检定”可以同时看到原版词条与实际比较方式的差异。
- 实时快照的 `statuses` 表保留状态类型、稀有度和已关联的 `rules`。遗物和职业技能的关联规则见 `definitions` 中的 `related_rules`。其他条目的判定可用精确 ID 查询。例如查 `careercard_2`、`buff_DoomPower`、`Partner_10003` 或 `blessing_40` 可回查奈奈的吞噬计分、生命上限变化及负面追加检定。查询 `Crowdfundingcard_16` 可回查超越次元的使用门槛与实际扣费差异。
- `--ids` 按原版大小写批量查定义。`career_*14` 与 `career_14` 指向同一条目。`definitions` 每个定义一份，`missing` 明列未收录的 ID。不能用名称相似的另一张牌替代。
- `--state` 读取[示例对局](example-state.json)这样的 JSON，保留原始 `state`，批查 `definition_id`、已知的 `effect_id`、`status_changes` 的状态 ID，以及动作、不可用行、公开意图、状态表中的 `id`。即使状态已经消失，也能按变化记录查回定义。示例中的数值、时序和可用操作是虚构的。

### 给智能体查询

联机时，按[合并规则](design.md#逐轮合并增量)更新本席快照，先看当前可用的动作和效果。领席后，大厅在 `self.preparation` 提供可见的职业、伙伴和天赋。普通定义、牌面和状态说明跨战复用。基线丢失时调用 `get_state()` 恢复。已有实时名称和效果且无其他引用的本席职业技能只保留关联规则，没有规则时省去该条目。未收录的 ID 见 `missing`。详见[快照字段](mcp-context-plan.md)。

战斗快照只提供本席手牌，近期事件最多 6 条。[示例对局](example-state.json)省去了部分说明文字。三张法杖敲头的操作号是 `actions.play_card` 的键 `c1`、`c2`、`c3`。`c1` 引用 `f1`，`c2` 的 `f2` 继承 `f1` 并覆盖费用和伤害，`c3` 通过 `same_as` 借用 `c2` 的牌面和目标。需要本席完整构筑时调用 `get_build(details=true)`。宽搜默认列命中摘要，按精确 ID 可查判定。批量查询加 `details=true` 展开卡包内容、敌人行动池及关联词条。

[scripts/knowledge_mcp.py](../scripts/knowledge_mcp.py) 是只读 stdio 服务，可由 MCP 客户端直接启动。在项目根目录下的启动命令如下，其他工作目录使用脚本绝对路径。

```powershell
uv run --python 3.12 --script scripts/knowledge_mcp.py
```

| 工具 | 参数示例 | 用法 |
| --- | --- | --- |
| `lookup_game` | `{"query":"检定","offset":0}` | 查名称、ID、关键词或判定。返回 `total` 与 `results`。 |
| `get_definitions` | `{"ids":["card_7","timekeeper_12","Crowdfundingcard_74"],"details":true}` | 一次查多项。在 `related_terms` 读关键词和状态说明，按 `related_rules` 继续查判定。 |

服务启用时在内存构建索引，无需外部向量库或模型密钥。只读本项目内的资料，工具不接收文件路径，也没有游戏操作权限。原版资料或规则更新后重启服务。实时服务 `companion_mcp.py` 已提供同名查询工具，使用它时无需重复启动知识库服务。

### 出牌前核对代价和结算时机

`lookup_game` 和 `get_definitions` 在完整定义中按需提供 `related_terms`，常规快照省略该列表。先看实例的当前费用、效果和标签，再按定义编号查说明。上面的批量查询可一次核对三张牌。

| 定义 | 需要核对的效果 |
| --- | --- |
| 魔能之心 `card_7` | 基础费为 2。魔化 `buff_eclipse` 降低魔能消耗，回合结束时还会两次失去 9999 点生命，可能致死。 |
| 封装 `timekeeper_12` | 核对凝滞、焚毁和时之笼 `buff_timelock`。时之笼在回合结束时结算并清空已储存的效果。 |
| 无瑕水晶花 `Crowdfundingcard_74` | 重生 `buff_rebirth` 至少 30 层才能触发复活。飞升 `keyword_Ascension` 的加强持续本次冒险，每次打出会让这张牌提供的重生层数增加 1。 |

可用 `uv run --python 3.12 --script tests/test_knowledge.py -v` 在本地原版表上验证只读 stdio 查询，无需启动游戏。

## 覆盖范围

本机 Steam Build `27595138`，当前索引共 **1,132 条**，含 1,114 条游戏定义和 18 篇规则与联机约定。数量按定义统计，含形态、特殊条目与可能未解锁的内容。

| 主题 | 已收录 | 需要从本局补充 |
| --- | --- | --- |
| 角色 | 23 条职业记录、32 个职业技能。含主动、被动、技能引用和描述 | 角色身份与形态、可见资源、本席技能和冷却 |
| 构筑 | 22 个卡包、355 张卡、175 件遗物、101 项祝福、61 项火漆 | 启用卡包、实际初选、牌组和备选区、当前装备、火漆和临时修改 |
| 战场 | 56 种敌人、66 种敌人行动、152 项状态、6 条伙伴记录和 4 种伙伴行动 | 存活实例、生命、护盾、层数、目标、可见意图及判定结果 |
| 模式与判定 | 21 项难度、9 项命运、31 个关键词、[17 篇判定笔记与 1 篇联机约定](rules.md) | 本局生效的词条、判定输入、触发顺序和实际结算 |

### 一局中怎么用

1. **接入时了解本席构筑。** 用 `get_build(details=true)` 读取本席开局选择、当前配置和启用卡包。按需要批量查询职业、技能和已有装备的定义。`career_14` 可以查出往昔重现和界限阻绝。用 `details=true` 展开时，`cardpack_13` 的 `cards` 给出统合之约关联的 17 张卡，实际拥有的牌以本席构筑为准。
2. **战斗时按实例判断。** 示例中三张法杖敲头共用 `id=card_1`，基础伤害参数是 5。`c2` 的实际牌面为 0 费、7 点伤害。出牌提交 `ref=c2`，并从该行的 `targets` 中指定目标。最终伤害还要看目标、状态和结算。
3. **看具体怪物。** `enemy_10001` 的 `Hp` 是 40，示例里 `m1` 的 `hp` 只有 6，身上有 2 层 `buff_toxin`。`action_pool` 说明可能的行动，只有 `visible_intents` 能说明目前显示的意图。缺失的意图保持未知，不能从行动池猜一个填入。
4. **遇到判定再查细节。** 查“检定”时，关键词文本写严格大于，通用 `DiceCheck` 在相等时也通过，直接掷骰的具体卡牌可能另有规则。查“唤神”还要看上一次出牌，查“万法”要看当前回合的素材序列。规则笔记列出原版方法与已知差异，特殊组合仍须实测。
5. **战后继续更新。** 买入、替换或选奖励后，先核对回执，需要原始实例时用 `get_build(details=true)` 查看本席 `current_build` 中的实例和区域。开局配置见同一返回中的 `starting_build`。换局或重连时核对当前房间和本席构筑。

## 读懂数据边界

- `Description`、`BackDescription` 等字段是中文模板。`base_values` 只读取原版初始化脚本中同一序号只有一次赋值的常量 `AddDescription` 参数，不执行脚本。`{0}`、`{stack}` 等占位符可能依赖战斗属性。缺值和空白费用都不等于 0。`Expend` 是表中基础费，实际可支付性与扣费见[规则](rules.md)。
- `keywords` 对应卡牌配置的标签。`related_terms` 汇总这些标签及效果文本、标签说明中提及的关键词和状态，按 ID 去重。文本优先匹配较长的名称，也识别 `{buff_oniblood}` 这样的原版引用。同名的关键词和状态分别保留。提及某个状态可能只是在检查条件，不能据此认定它已生效。仅写在脚本中的联动可能查不到，实际结果以对局为准。
- `skills` 指向职业技能。`pack` 和 `cards` 仅表示配置归属，卡包解锁、是否启用、商店和奖励出现条件要看本局。`action_pool` 是原版行动表引用。
- 静态笔记覆盖常见判定，尚未穷举每张卡的脚本和 Mod 组合。新对象查不到时保留可见名称、即时描述和原 ID，报告缺项。对局中以实际可见状态和已观察到的结算为准。

## 从本机原版重建

游戏升级或新工作区缺少原始表时，在项目根目录执行。将 `$game` 改为已安装的游戏目录。提取只读游戏资源，导出路径在项目内。

```powershell
$game = Read-Host "输入包含游戏 exe 的 Steam 安装目录"
uv run --python 3.12 --script scripts/extract_game_tables.py $game
python scripts/knowledge.py --export
```

[提取脚本](../scripts/extract_game_tables.py)用 UnityPy 读取配置和语言资源，保存到 `reference/game-data/raw/`。本次提取 226 张表。旧目录根部的 CSV 样本不参与构建。[索引脚本](../scripts/knowledge.py)仅读取相关配置、配套中文文本和 `docs/rules.md`。按原版跳过表头后的字段说明行，去掉标识中的 `*`，按表名与 ID 关联。职业形态、同名物品和重复手牌不会按中文名称合并。

`--export` 写出 `reference/game-data/knowledge.json`，供本地查看。命令行与 MCP 直接读取原始表和规则，无需先导出。数据目录不入库、不随 Mod 包发布。当前判定笔记对应上述版本，游戏升级后需另行核对，重新提取不会自动更新判定结论。
