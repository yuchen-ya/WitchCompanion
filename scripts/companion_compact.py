"""Compact a single permission-filtered decision view without changing bridge state."""

from collections import Counter, defaultdict
import re

import knowledge


DISPLAY_TAG = re.compile(r"</?(?:color|size)(?:=[^<>]+)?>", re.IGNORECASE)


def _display(value):
    """Clean game display fields only. Messages, events and receipts never come through here."""
    if isinstance(value, list):
        items = [_display(item) for item in value]
        return value if all(a is b for a, b in zip(items, value)) else items
    if not isinstance(value, dict):
        return value

    result = value
    for key, child in value.items():
        if key == "effect" and isinstance(child, str):
            item = DISPLAY_TAG.sub("", child)
        elif (key == "face" and child == "") or (
                key == "tags" and isinstance(child, list) and child and all(tag == "" for tag in child)):
            if result is value:
                result = value.copy()
            del result[key]
            continue
        else:
            item = _display(child)
        if item is not child:
            if result is value:
                result = value.copy()
            result[key] = item
    return result


def _lobby_action(action, origins, detailed):
    if action["kind"] == "choose_career" and not detailed:
        return {k: v for k, v in action.items() if k not in ("title", "skills")}
    if action["kind"] != "configure_build":
        return action
    slot = action["slot"]
    if slot == "partner" and not detailed and action.get("blessing"):
        return action | {"blessing": {k: v for k, v in action["blessing"].items() if k != "effect"}}
    if slot in ("main", "secondary") and action.get("attribute") in origins:
        origin = origins[action["attribute"]]
        result = action.copy()
        for key in ("name", "effect", "cards", "upper_bound"):
            source = slot + "_cap" if key == "upper_bound" else key
            if key in action and source in origin and action[key] == origin[source]:
                del result[key]
        return result
    return action


def _lobby(view, detailed):
    del view["definitions"]
    seat = view["seat"]
    player = view[seat]
    if not player or not player.get("preparation"):
        return
    preparation = player["preparation"]
    origins = preparation.get("origins", {})
    view["actions"] = [_lobby_action(action, origins, detailed) for action in view["actions"]]
    if not detailed and origins:
        choices = origins.copy()
        for key, origin in origins.items():
            if origin.get("talents"):
                talents = [{k: v for k, v in talent.items() if k != "effect"} for talent in origin["talents"]]
                choices[key] = origin | {"talents": talents}
        view[seat] = player | {"preparation": preparation | {"origins": choices}}


def _definitions(view):
    definitions = view.pop("definitions")
    player = view[view["seat"]] or {}
    live = {(s["definition_id"], s.get("instance_id")) for s in player.get("skills", [])
            if s.get("name") and s.get("effect")}
    # An event, another instance or a skill-only card can need the same template.
    redundant = set()
    if live:
        uses = Counter(knowledge.snapshot_ids(view))
        for skill in player["skills"]:
            if skill.get("name") and skill.get("effect"):
                uses[skill["definition_id"]] -= 1
        for action in view["actions"]:
            if action["kind"] == "use_skill" and (action.get("definition_id"), action.get("instance_id")) in live:
                uses[action["definition_id"]] -= 1
        redundant = {key for key, _ in live if uses[key] == 0}

    result = {}
    for key, item in definitions.items():
        if item["kind"] == "职业技能" and key in redundant:
            if item.get("related_rules"):
                result[key] = {"related_rules": item["related_rules"]}
        elif item["kind"] in ("状态", "遗物", "职业技能"):
            result[key] = {k: v for k, v in item.items()
                           if k in ("name", "kind", "Description", "base_values", "related_rules")
                           or item["kind"] == "状态" and k in ("Type", "Rarity")}
        else:
            result[key] = {"name": item["name"]}
    return result


def _unit(unit, definitions, groups):
    if not unit or not unit.get("statuses"):
        return unit
    statuses = []
    for status in unit["statuses"]:
        result = status.copy()
        if result.get("effect") is None:
            result.pop("effect", None)
        key = status["definition_id"]
        definition = definitions.get(key)
        if definition:
            for field, source in (("name", "name"), ("type", "Type")):
                if source in definition and result.get(field) == definition[source]:
                    result.pop(field, None)
            groups[key].append(result)
        statuses.append(result)
    return unit | {"statuses": statuses}


def _units(view):
    definitions = view["definitions"]
    groups = defaultdict(list)
    for seat in ("host", "companion"):
        view[seat] = _unit(view[seat], definitions, groups)
    for side in ("allies", "enemies"):
        if side in view:
            view[side] = [_unit(unit, definitions, groups) for unit in view[side]]
    for key, statuses in groups.items():
        limit = statuses[0].get("upper_bound")
        if len(statuses) >= 2 and limit is not None and all(s.get("upper_bound") == limit for s in statuses):
            definitions[key] = definitions[key] | {"upper_bound": limit}
            for status in statuses:
                del status["upper_bound"]


def _hand_card(card):
    if not card.get("card_id") or not card.get("instance_id"):
        return card
    physical, _, suffix = card["instance_id"].rpartition("/")
    if (physical and card.get("card_id") == physical and re.fullmatch(r"-?[0-9]{1,10}", suffix)
            and -(2**31) <= int(suffix) < 2**31):
        return {k: v for k, v in card.items() if k != "card_id"}
    return card


def _hand(view):
    seat = view["seat"]
    player = view[seat]
    if not player or not player.get("hand"):
        return
    hand = player["hand"]
    unique = {}
    for card in hand:
        instance = card.get("instance_id")
        if instance:
            unique[instance] = card if instance not in unique else None
    view[seat] = player | {"hand": [_hand_card(card) for card in hand]}
    actions = []
    for action in view["actions"]:
        card = unique.get(action.get("instance_id"))
        if action["kind"] == "play_card" and card:
            action = action.copy()
            for key in ("definition_id", "cost", "required_power"):
                if action.get(key) is not None and action[key] == card.get(key):
                    del action[key]
        actions.append(action)
    view["actions"] = actions


def _stacks(statuses):
    if statuses is None:
        return None
    result = {}
    for status in statuses:
        key = status.get("definition_id")
        if not key or key in result or type(status.get("stacks")) is not int:
            return None
        result[key] = status["stacks"]
    return result


def _change(change):
    result = change.copy()
    for field in ("hp", "shield"):
        delta = field + "_delta"
        if type(change.get(field)) is int and type(change.get(delta)) is int:
            result.pop(field + "_before", None)
            if change[delta] == 0:
                del result[field], result[delta]
    before = _stacks(change.get("statuses_before"))
    after = _stacks(change.get("statuses"))
    if before is not None and after is not None:
        del result["statuses_before"], result["statuses"]
        changes = {key: [before.get(key), after.get(key)] for key in before | after
                   if before.get(key) != after.get(key)}
        if changes:
            result["status_changes"] = changes
    return result


def _deck(actions):
    groups = defaultdict(list)
    for action in actions:
        if action["kind"] in ("move_card", "sell_card", "decompose_card") and action.get("instance_id"):
            groups[action["instance_id"]].append(action)

    rows = []
    for action in actions:
        instance = action.get("instance_id")
        pair = groups.get(instance, [])
        if (len(pair) != 2 or not pair[0].get("definition_id")
                or pair[0]["definition_id"] != pair[1].get("definition_id")
                or sum(offer["kind"] == "move_card" for offer in pair) != 1):
            rows.append(action)
        elif action is pair[0]:
            offers = [{k: v for k, v in offer.items() if k not in ("instance_id", "definition_id")}
                      for offer in pair]
            rows.append(dict(instance_id=instance, definition_id=action["definition_id"], offers=offers))
        elif action is not pair[1]:
            rows.append(action)
    return rows


def _hints(view, detailed):
    phase = view.get("phase")
    actions = view["actions"]
    kinds = {action["kind"] for action in actions}
    hints = []
    if phase == "lobby" and (view[view["seat"]] or {}).get("preparation"):
        if detailed:
            hints.append("按主动、被动和费用选伙伴、本源与卡包。档案默认勾选不代表推荐，查包内卡牌和遗物用 get_definitions。")
        if "configure_build" in kinds:
            hints.append("基础包计入 pack_min。先开再关，逐步核对本源联动与已选包，配置确认后按 ready 候选准备。")
    if "overclock" in kinds:
        hints.append("超频不出牌，可能致死。每件协议加 1 魔能，基础自伤为各自次数加一的平方之和。核对生命与魔能，勿自动重试。")
    if phase == "rewards" and view.get("card_rewards_remaining"):
        hints.append("逐组打开 Card 奖励，核对剩余组数和实际入组。")
    if reward := view.get("card_reward"):
        if reward["reserve_count"] >= reward["reserve_max"]:
            hints.append("备选满，先 open_deck 将备选移入主牌或付费分解冗余备选。关窗后核对原组、空位和新候选。")
        else:
            hints.append("按当前实例选牌，用 get_build 核实入组。")
    if "decompose_card" in kinds:
        hints.append("分解扣钱销毁，无法撤销。核对区域、容量和余额。")
    if view.get("deck_blockers"):
        hints.append("deck_blockers 只说明限制，不能据此报价。无法腾位时报告限制，等待接管。")
    if kinds & {"sell_card", "sell_relic"}:
        hints.append("出售不可撤销。提交 price，预计到账看 expected_gain，核对构筑和余额。")
    if phase == "warehouse":
        hints.append("共享仓库先沟通，核对剩余次数，勿取队友预留物品。")
    if phase == "relics":
        hints.append("私人仓库取物消耗机会，满槽先卸后装，按触发顺序排列遗物。")
    if phase == "rest":
        hints.append("先检查复活与生命上限收益，吃完重新核对。离开前检查私人仓库和装备。")
    if "enchantment" in view or any(action.get("preview_only") for action in actions):
        hints.append("铭刻预览只打开选牌，选后核对同一实例的 seal 和实付。")
    return hints


def compact_snapshot(snapshot, *, detailed_lobby: bool) -> dict:
    view = snapshot.copy()
    if view.get("run_id") and view.get("adventure_id") == view["run_id"]:
        del view["adventure_id"]
    for seat in ("host", "companion"):
        player = view[seat]
        if player and isinstance(player.get("id"), str) and player["id"] and player["id"] == player.get("instance_id"):
            view[seat] = {k: v for k, v in player.items() if k != "id"}
    hints = _hints(view, detailed_lobby)
    if hints:
        view["hints"] = hints

    if view.get("phase") == "lobby":
        _lobby(view, detailed_lobby)
    else:
        # Keep definition references even for removed statuses and compressed action fields.
        view["definitions"] = _definitions(view)
        _units(view)
        _hand(view)
        view["recent_events"] = [
            event | {"changes": [_change(change) for change in event["changes"]]}
            if event.get("event") == "visible_change" else event
            for event in view["recent_events"]
        ]
        if view.get("phase") == "deck":
            view["actions"] = _deck(view["actions"])

    for field in ("host", "companion", "allies", "enemies", "actions", "selection_cards", "card_reward",
                  "shop", "enchantment"):
        if field in view:
            view[field] = _display(view[field])
    return view
