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


# Number the ordered, permission-filtered offers, never the visible hand or sorted rows.
PREFIX = {
    "play_card": "c", "use_skill": "s", "overclock": "o", "deselect_card": "x",
    "choose_career": "a", "configure_build": "p", "move_card": "m", "decompose_card": "d",
    "choose_reward": "r", "choose_option": "v", "buy": "b", "sell_card": "sell",
    "sell_relic": "sale", "choose_enchant_card": "seal", "choose_encounter": "encounter",
    "equip_relic": "equip", "unequip_relic": "unequip", "eat_food": "food",
    "take_private_card": "pc", "take_private_relic": "pr", "take_shared_card": "tc",
    "take_shared_relic": "tr", "share_card": "sc", "share_relic": "sr",
}


def action_refs(actions):
    counts = Counter()
    unique = {}
    for action in actions:
        kind = action["kind"]
        counts[kind] += 1
        instance = action.get("instance_id")
        if instance is None and "instance_id" not in action and kind not in PREFIX:
            ref = kind
        elif isinstance(instance, str) and instance.strip():
            ref = f"{PREFIX.get(kind, kind)}{counts[kind]}"
        else:
            continue
        key = kind, instance
        unique[key] = (ref, action) if key not in unique else None
    return dict(pair for pair in unique.values() if pair)


def _next(view):
    if view.get("snapshot_status") == "unavailable":
        return "wait"
    if not view["connected"] or view.get("manual") or view.get("debug_control") is False:
        return "stop"
    if "next" in view:
        return view["next"]
    if not view["seat_claimed"]:
        return "claim" if view["seat_available"] else "stop"
    return "act" if view["decision_ready"] and view["decision_id"] else "wait"


def _indexed(items):
    unique = {}
    for slot, item in enumerate(items, 1):
        key = item.get("instance_id")
        if key:
            unique[key] = (slot, item) if key not in unique else None
    return unique


def _without_instance(item):
    return {k: v for k, v in item.items() if k != "instance_id"}


def _face(item, *, retain_instance=False, battle=False):
    row = item.copy()
    if "definition_id" in row:
        row["id"] = row.pop("definition_id")
    if not retain_instance:
        row.pop("instance_id", None)
        row.pop("card_id", None)
    if battle and row.get("seal"):
        row["seal"] = _without_instance(row["seal"])
    if "cost" in row and row.get("required_power") is not None and row["required_power"] == row["cost"]:
        del row["required_power"]
    return row


def _chat(view):
    messages = view.get("messages")
    if not messages or len(messages) < 3:
        return
    speakers = {}
    rows = []
    for message in messages:
        if message.keys() != {"seq", "text", "source", "character_name", "manual_input"}:
            return
        speaker = message["source"], message["character_name"], message["manual_input"]
        key = speakers.setdefault(speaker, str(len(speakers) + 1))
        rows.append(dict(seq=message["seq"], speaker=key, text=message["text"]))
    # Sharing a sender saves space only when there is enough repetition.
    if len(speakers) * 2 <= len(messages):
        view["message_speakers"] = {key: dict(source=source, character_name=name, manual_input=manual)
                                    for (source, name, manual), key in speakers.items()}
        view["messages"] = rows


def _deck(view, refs):
    # Rows are presentation copies. Never collapse distinct copies of the same card.
    cards = {}
    for kind in ("move_card", "decompose_card", "sell_card"):
        for row in view["actions"].get(kind, []):
            instance = refs[row["ref"]]["instance_id"]
            if instance not in cards:
                cards[instance] = row
            elif row.get("id") == cards[instance].get("id"):
                row["same_card_as"] = cards[instance]["ref"]
    if not view.get("deck_blockers"):
        return
    groups = {}
    blocked = []
    for item in view["deck_blockers"]:
        card = cards.get(item["instance_id"])
        if not card:
            blocked.append(item)
            continue
        key = tuple((k, v) for k, v in item.items() if k != "instance_id")
        if key not in groups:
            groups[key] = dict(key, card_refs=[])
            blocked.append(groups[key])
        groups[key]["card_refs"].append(card["ref"])
    view["deck_blockers"] = blocked


def _actions(view, refs, definitions):
    player = view["self"]
    groups = {}
    sources = {}
    if view.get("in_battle") and player:
        for key in ("hand", "skills"):
            if player.get(key) is not None:
                sources[key] = player.pop(key)
                player[key + "_count"] = len(sources[key])
    reward = view.get("card_reward")
    if reward:
        sources["candidates"] = reward["candidates"]
    shop = view.get("shop")
    if shop and "items" in shop:
        sources["items"] = shop["items"]
    indexed = {key: _indexed(items) for key, items in sources.items()}
    matched = defaultdict(set)
    source_for = {"play_card": "hand", "overclock": "hand", "use_skill": "skills",
                  "choose_reward": "candidates", "buy": "items"}
    for ref, action in refs.items():
        kind = action["kind"]
        if len(action) == 1:
            groups.setdefault("other", []).append(ref)
            continue
        row = {k: v for k, v in action.items() if k != "kind"}
        source = source_for.get(kind)
        instance = action.get("instance_id")
        match = indexed.get(source, {}).get(instance)
        if match:
            slot, item = match
            if ((not row.get("definition_id") or row["definition_id"] == item.get("definition_id"))
                    and (source != "items" or row == item)):
                matched[source].add(slot)
                row = item | row
                row["slot"] = slot
                if "cost" in item and item["cost"] != row["cost"]:
                    row["display_cost"] = item["cost"]
        key = row.get("definition_id")
        if key in definitions and not row.get("name"):
            row["name"] = definitions[key]["name"]
        # Leave links to raw instances where another panel field uses those same IDs.
        linked = view.get("selection") or kind in (
            "reorder_relics", "unequip_relic", "equip_relic", "sell_relic", "choose_enchant_card",
        )
        groups.setdefault(kind, []).append(dict(ref=ref, **_face(row, retain_instance=linked, battle=view.get("in_battle"))))
    # Deck has its own instance list. Hand-based selectors still need the hand IDs.
    hand_selection = view.get("selection") not in (None, "Deck")
    inactive = {}
    for key, items in sources.items():
        remaining = [(slot, item) for slot, item in enumerate(items, 1) if slot not in matched[key]]
        if key in ("candidates", "items"):
            panel = "shop" if key == "items" else "card_reward"
            view[panel] = view[panel] | {key: [item for _, item in remaining]}
        elif remaining:
            inactive[key] = [dict(slot=slot, **_face(item, retain_instance=hand_selection, battle=True))
                             for slot, item in remaining]
    if inactive:
        view["inactive"] = inactive
    view["actions"] = groups
    if view.get("phase") == "deck":
        _deck(view, refs)


def _merge_ally(view, other):
    peer = view[other]
    if not peer or not peer.get("instance_id"):
        return
    allies = view.get("allies", [])
    matches = [i for i, ally in enumerate(allies) if ally.get("instance_id") == peer["instance_id"]]
    if len(matches) != 1:
        return
    index = matches[0]
    ally = allies[index]
    if any(ally[k] != peer[k] for k in ally.keys() & peer.keys()):
        return
    view["allies"] = allies.copy()
    view["allies"][index] = ally | peer | {other: True}
    del view[other]


def _share_card_faces(cards):
    """Keep every offer and slot. Only the first identical face carries its details."""
    seen = defaultdict(list)
    for index, card in enumerate(cards):
        if "slot" not in card or "id" not in card:
            continue
        face = {k: v for k, v in card.items() if k not in ("ref", "slot")}
        copies = seen[card["id"]]
        for ref, previous in copies:
            if face == previous:
                cards[index] = dict(ref=card["ref"], slot=card["slot"], same_as=ref)
                break
        else:
            copies.append((card["ref"], face))


def _units(view, definitions):
    other = "host" if view["seat"] == "companion" else "companion"
    _merge_ally(view, other)
    statuses = {k: v for k, v in definitions.items() if v["kind"] == "状态"}
    names = Counter(item["name"] for item in statuses.values())
    labels = {key: item["name"] if names[item["name"]] == 1 else key for key, item in statuses.items()}
    fields = {"Type": "type", "Rarity": "rarity", "Description": "effect", "related_rules": "rules",
              "base_values": "base_values", "upper_bound": "cap"}
    rules = {}
    for key, item in statuses.items():
        entry = {"id": key, **{dst: item[src] for src, dst in fields.items() if src in item}}
        if labels[key] == key:
            entry["name"] = item["name"]
        if str(entry.get("rarity")).isdecimal():
            entry["rarity"] = int(entry["rarity"])
        rules[labels[key]] = entry
    if rules:
        view["statuses"] = rules

    def status_row(status):
        result = status.copy()
        key = result["definition_id"]
        if key in labels:
            result.setdefault("name", statuses[key]["name"])
            if labels[key] == result["name"]:
                del result["definition_id"]
            if result.get("type") == statuses[key].get("Type"):
                result.pop("type", None)
        if result.get("effect") is None:
            result.pop("effect", None)
        if "upper_bound" in result:
            result["cap"] = result.pop("upper_bound")
        if "reduce_per_turn" in result:
            result["decay"] = result.pop("reduce_per_turn")
        return result

    def unit_row(unit):
        if not unit:
            return unit
        row = unit.copy()
        if row.get("instance_id") and row.get("id", row["instance_id"]) == row["instance_id"]:
            row["id"] = row.pop("instance_id")
        if row.get("character_name") == row.get("name"):
            row.pop("character_name", None)
        if row.get("career") and view.get("in_battle"):
            row["career"] = _without_instance(row["career"])
        if row.get("relation") == "enemy" and row.get("kind") == "enemy":
            del row["relation"], row["kind"]
        if row.get("relation") == "self" and row.get("kind") == "player":
            del row["relation"], row["kind"]
        if row.get("statuses"):
            row["statuses"] = [status_row(s) for s in row["statuses"]]
        if row.get("visible_intents"):
            row["visible_intents"] = [_face(intent) for intent in row["visible_intents"]]
        if row.get("status") == "Default":
            del row["status"]
        if row.get("selectable") is True:
            del row["selectable"]
        return row

    for key in ("self", other):
        if key in view:
            view[key] = unit_row(view[key])
    for key in ("allies", "enemies"):
        if key in view:
            view[key] = [unit_row(unit) for unit in view[key]]


def _status_fields(rows, preferred):
    fields = dict.fromkeys(key for row in rows for key in row)
    return [key for key in preferred if key in fields] + [key for key in fields if key not in preferred]


def _status_values(row, fields):
    values = [row.get(key) for key in fields]
    while values and fields[len(values) - 1] not in row:
        values.pop()
    return values


def _status_tables(view):
    """Use the same columns across units. Leave event and history records untouched."""
    units = [view["self"], view.get("host"), view.get("companion"), *view.get("allies", []),
             *view.get("enemies", [])]
    active = [unit for unit in units if unit and unit.get("statuses")]
    headers = {}
    if active:
        rows = (row for unit in active for row in unit["statuses"])
        fields = headers["units"] = _status_fields(rows, ("name", "stacks", "cap", "decay"))
        for unit in active:
            unit["statuses"] = [_status_values(row, fields) for row in unit["statuses"]]
    if rules := view.get("statuses"):
        fields = headers["definitions"] = _status_fields(rules.values(), ("id", "type", "rarity", "effect", "rules"))
        view["statuses"] = {key: _status_values(row, fields) for key, row in rules.items()}
    if headers:
        view["status_fields"] = headers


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


def _hints(view, detailed):
    phase = view.get("phase")
    actions = view["actions"]
    kinds = {action["kind"] for action in actions}
    hints = []
    if phase == "lobby" and (view[view["seat"]] or {}).get("preparation"):
        if detailed:
            hints.append("按主动、被动和费用选伙伴、本源与卡包。档案默认勾选不代表推荐，查包内清单用 get_definitions(details=true)。")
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
            hints.append("选择后核对回执中的实得与备选数量。")
    if view.get("after_blessing_cards"):
        hints.append("可依次指定祝福、acknowledge_item、after_blessing_cards 中的组。仅核对对应祝福展示后开组，选牌另决策。")
    if "close_deck" in kinds:
        hints.append("可连续移牌，再明确指定 close_deck；需要地图准备时另列 map_ready，实际出现才执行。")
    if "choose_cards" in kinds:
        hints.append("从 instance_ids 选 min 至 max 个不同实例，不重复 selected_ids；撤选单独用 deselect_card。")
    if "decompose_card" in kinds:
        hints.append("分解扣钱销毁，无法撤销。核对区域、容量和余额。")
    if view.get("deck_blockers"):
        hints.append("deck_blockers 的 card_refs 只标识受限卡，不能据此报价。无法腾位时报告限制，等待接管。")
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


def _events(events):
    observed = {(e["source"], e["submission_seq"]) for e in events
                if e.get("event") == "observed" and "submission_seq" in e}
    result = []
    for event in events:
        kind = event.get("event")
        if kind == "submitted" and (event["source"], event["seq"]) in observed:
            continue
        # Replayed UI hits are neither authoritative damage nor a second hit.
        if kind == "hit_display":
            continue
        omit = {"elapsed_ms", "stage", "change_source", "evidence"}
        if kind in ("observed", "burned", "overclock") and event.get("definition_id"):
            omit.update(("card_id", "instance_id"))
        row = {k: v for k, v in event.items() if k not in omit}
        if kind == "visible_change":
            row["changes"] = [_change(change) for change in event["changes"]]
        elif row.get("changes") == []:
            del row["changes"]
        result.append(row)
    return result


def _definitions(view, definitions):
    # Keep rules and missing live effects, plus names needed by events, seals and builds.
    referenced = set(knowledge.snapshot_ids(view))
    skills = view["actions"].get("use_skill", []) + view.get("inactive", {}).get("skills", [])
    if skills:
        referenced.difference_update(s.get("id") for s in skills if s.get("effect") and s.get("name"))
        referenced.update(s.get("id") for s in skills if not s.get("effect"))
    inline = {enemy.get("definition_id") for enemy in view.get("enemies", []) if enemy.get("name")}
    if view.get("in_battle"):
        for unit in [view["self"], *view.get("allies", [])]:
            if unit and unit.get("career") and unit.get("name"):
                inline.add(unit["career"].get("definition_id"))
    result = {}
    for key, item in definitions.items():
        if item["kind"] == "状态":
            continue
        fields = set()
        if key in referenced and key not in inline:
            fields.add("name")
        if item["kind"] in ("职业技能", "遗物", "火漆"):
            fields.add("related_rules")
            if key in referenced:
                fields.update(("kind", "Description", "base_values"))
        row = {k: v for k, v in item.items() if k in fields}
        if row:
            result[key] = row
    view["definitions"] = result


def _receipt(receipt):
    if receipt.get("status") == "unconfirmed" or receipt.get("effect_status") == "unknown":
        return receipt
    omit = {"ack_ms", "followup_ms"}
    if receipt.get("name") and receipt.get("kind") in ("play_card", "use_skill"):
        omit.update(("instance_id", "definition_id"))
        if receipt.get("ref"):
            omit.add("kind")
    return {k: v for k, v in receipt.items() if k not in omit and v is not None}


def compact_snapshot(snapshot, *, detailed_lobby: bool) -> dict:
    view = snapshot.copy()
    if view.get("run_id") and view.get("adventure_id") == view["run_id"]:
        del view["adventure_id"]
    view["next"] = _next(view)
    refs = action_refs(view["actions"]) if view["next"] == "act" else {}
    if view["next"] == "act" and not refs:
        view.update(next="stop", reason="invalid_offers")
    view["decision_ready"] = view["next"] == "act"
    hints = _hints(view, detailed_lobby)
    if hints:
        view["hints"] = hints
    definitions = view.pop("definitions")
    if view.get("phase") == "lobby":
        _lobby(view, detailed_lobby)
        if refs:
            refs = action_refs(view["actions"])
    view["self"] = view.pop(view["seat"])
    _chat(view)
    _units(view, definitions)
    _actions(view, refs, definitions)
    view["recent_events"] = _events(view["recent_events"])
    for key in ("receipts", "not_attempted"):
        if key in view:
            view[key] = [_receipt(r) for r in view[key]]
    if view.get("phase") != "lobby":
        _definitions(view, definitions)
    if "recent_emotes" in view:
        view["recent_emotes"] = [e for e in view["recent_emotes"]
                                 if e.get("battle_number", view.get("battle_number")) == view.get("battle_number")]
    buttons = view["emotes"]
    names = Counter(buttons.values())
    view["emotes"] = [name if names[name] == 1 else dict(instance_id=instance, name=name)
                      for instance, name in buttons.items()]
    for field in ("self", "host", "companion", "allies", "enemies", "actions", "inactive",
                  "selection_cards", "card_reward", "shop", "enchantment"):
        if field in view:
            view[field] = _display(view[field])
    if view["seat_claimed"] and view["connected"]:
        for key in ("host_status", "companion_status", "host_updated_ms", "companion_updated_ms", "room_open"):
            view.pop(key, None)
    if view.get("in_battle"):
        _status_tables(view)
        _share_card_faces(view["actions"].get("play_card", []))
        for key in ("ack_ms", "followup_ms", "resumed_battles"):
            view.pop(key, None)
        if view["self"]:
            relics = view["self"].get("equipped_relics")
            if relics:
                view["self"]["equipped_relics"] = [_without_instance(item) for item in relics]
            for key in ("deck_min", "deck_max", "reserve_max"):
                view["self"].pop(key, None)
        if view.get("manual") is False:
            del view["manual"]
        if view.get("adventure_id") and view.get("battle_id") == f'{view["adventure_id"]}-{view.get("battle_number")}':
            del view["adventure_id"]
        if view.get("reason") is None:
            view.pop("reason", None)
    first = ("next", "decision_id", "decision_ready", "revision", "seat", "connected", "synced", "seat_claimed",
             "phase", "round", "stage", "animating", "settling", "status", "reason", "verification", "receipts",
             "submitted_count", "observed_count", "stopped_at", "not_attempted", "selection", "status_fields", "self", "actions",
             "inactive", "selection_cards", "card_reward", "enemies", "allies", "recent_events", "statuses")
    return {k: view[k] for k in first if k in view} | view


def compact_build(body, index=None):
    """Group only plain, interchangeable copies. Keep sealed/transformed instances and relic order."""
    index = index or {}
    result = {k: v for k, v in body.items() if k != "starting_build"}
    build = body.get("current_build")
    if build is None:
        return result
    current = build.copy()
    for key in ("deck", "reserve", "blessings"):
        if key not in current:
            continue
        counts = {}
        items = []
        for item in current[key]:
            if set(item) - {"definition_id", "instance_id"}:
                items.append(item)
                continue
            definition = item["definition_id"]
            if definition not in counts:
                counts[definition] = dict(definition_id=definition, count=0)
                items.append(counts[definition])
            counts[definition]["count"] += 1
        current[key] = items
    result["current_build"] = current
    definitions = {}
    for key in dict.fromkeys(knowledge.snapshot_ids(result)):
        if key in index:
            entry = index[key]
            fields = ("name",) if entry["kind"] == "卡包" else (
                "name", "Description", "BackDescription", "Expend", "base_values", "related_rules")
            definitions[key] = {k: entry[k] for k in fields if k in entry}
    result["definitions"] = definitions
    return result


def compact_history(body, index=None):
    """Summarize only visible records. Submission numbers are scoped to the publishing seat."""
    index = index or {}
    events = body["events"]
    result = {k: v for k, v in body.items() if k != "events"}
    rounds = {}
    submitted = {}
    observed = set()
    important = []
    for event in events:
        kind = event.get("event")
        if kind in ("battle_result", "health_interrupted", "overclock"):
            important.append(event)
        if kind not in ("submitted", "observed", "burned"):
            continue
        side = event["source"]
        group = rounds.setdefault((event.get("round"), side),
                                  dict(round=event.get("round"), source=side, submitted=0, observed=0, cards=Counter()))
        if kind == "submitted":
            group["submitted"] += 1
            submitted[side, event["seq"]] = event
        elif kind == "observed":
            group["observed"] += 1
            if "submission_seq" in event:
                observed.add((side, event["submission_seq"]))
            key = event.get("definition_id")
            if key:
                group["cards"][key] += 1
        else:
            group["burned"] = group.get("burned", 0) + 1
    result.update(rounds=list(rounds.values()), important=important,
                  unmatched=[e for key, e in submitted.items() if key not in observed])
    result["names"] = {key: index[key]["name"] for group in rounds.values() for key in group["cards"] if key in index}
    return result
