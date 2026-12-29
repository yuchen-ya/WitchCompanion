"""Compact permission-filtered views and compare consecutive public frames."""

from collections import Counter, defaultdict
import re

import knowledge


DISPLAY_TAG = re.compile(r"</?(?:color|size)(?:=[^<>]+)?>", re.IGNORECASE)
UNEQUIP_NOTICE = "卸到个人备用区，重新装备需在营地操作"
CHAOS_RELIC = "relic_63"
PRIVATE_STOCK = {"take_private_card": ("cards", "卡牌"), "take_private_relic": ("relics", "遗物")}

# Receipts describe this call only. Never carry a success, error or raw diagnostic forward.
TRANSIENT = frozenset((
    "raw", "status", "reason", "timed_out", "verification", "receipts", "submitted_count",
    "observed_count", "stopped_at", "not_attempted", "previous_phase", "settling", "request_id",
    "messages", "message_speakers", "hints",
))
MERGED = frozenset((
    "self", "host", "companion", "actions", "definitions", "statuses", "inactive", "card_reward", "shop", "map_nodes",
    "status_fields",
))


def claim_info(frame):
    """The seat can be claimed before the client needs its catalog, board or chat."""
    fields = ("next", "revision", "seat", "connected", "synced", "seat_available", "seat_claimed",
              "debug_control", "phase", "floor", "battle_number", "in_battle", "actions")
    return {k: frame[k] for k in fields if k in frame}


FACE_FIELDS = ("id", "name", "effect", "rarity", "cost", "tags", "seal")


def _known_rules(previous, frame):
    """Keep descriptions, never the previous units' active effects or stacks."""
    if known := previous.get("definitions"):
        frame = dict(frame, definitions=known | frame.get("definitions", {}))
    headers = previous.get("status_fields")
    if not headers or ("statuses" in frame and "status_fields" not in frame):
        return frame
    fields = headers | frame.get("status_fields", {})
    current = frame.get("statuses", {})
    if current:
        columns = fields["definitions"]
        prior = headers.get("definitions", [])
        ordered = prior + [key for key in columns if key not in prior]
        if ordered != columns:
            current = {key: _status_values(dict(zip(columns, values)), ordered)
                       for key, values in current.items()}
            fields["definitions"] = ordered
    frame = dict(frame, status_fields=fields)
    if "statuses" in previous or current:
        frame["statuses"] = previous.get("statuses", {}) | current
    return frame


def _ally_row(unit, player):
    """Copy equal public values once at roster creation, never link future changes."""
    shared = [key for key, value in unit.items() if key in player and player[key] == value]
    if len(shared) < 5 and not ("statuses" in shared and unit["statuses"]):
        return unit
    return dict(from_self=shared, **{k: v for k, v in unit.items() if k not in shared})


class SessionView:
    """The dictionary belongs to one continuous seat baseline. Event numbers are battle-local."""

    def __init__(self):
        self.by_id = defaultdict(list)
        self.count = 0
        self.observed = set()
        self.hints = set()
        self.blessings = {}

    def prepare(self, frame, previous):
        if "hints" in frame:
            frame = frame.copy()
            new = [hint for hint in frame.pop("hints") if hint not in self.hints]
            if new:
                self.hints.update(new)
                frame["hints"] = new
        if not frame.get("in_battle") or frame.get("battle_number") != previous.get("battle_number"):
            self.observed.clear()
        if frame.get("in_battle"):
            frame = self._battle_events(frame)
        return _known_rules(previous, self._without_repeated_names(frame))

    def unavailable_frame(self, previous, frame):
        """The last known board is informational only while a publisher is unreadable."""
        self._remember_observations(frame)
        current = {k: v for k, v in previous.items() if k not in TRANSIENT}
        fields = ("revision", "connected", "synced", "seat_claimed", "snapshot_status", "next",
                  "decision_id", "decision_ready", "actions", "emotes")
        current.update((k, v) for k, v in frame.items() if k in fields or k in TRANSIENT)
        return current

    def _remember_observations(self, frame):
        self.observed.update((r["observation_seq"], r["submission_seq"]) for r in frame.get("receipts", [])
                             if r.get("effect_status") == "observed" and "observation_seq" in r
                             and "submission_seq" in r)

    def _battle_events(self, frame):
        self._remember_observations(frame)
        if frame.get("recent_events") and "raw" not in frame:
            frame = frame.copy()
            events = _battle_events(frame, self.observed)
            if events:
                frame["recent_events"] = events
            else:
                del frame["recent_events"]
        return frame

    def _without_repeated_names(self, frame):
        if "definitions" not in frame:
            return frame
        shown = {(row.get("definition_id"), row.get("name")) for row in frame.get("selection_cards", [])}
        for group in ("play_card", "overclock", "use_skill", "choose_reward", "move_card"):
            shown.update((row.get("id"), row.get("name")) for row in frame["actions"].get(group, []))
        for group in ("hand", "skills"):
            shown.update((row.get("id"), row.get("name")) for row in frame.get("inactive", {}).get(group, []))
        definitions = {}
        for key, item in frame["definitions"].items():
            if item.keys() == {"name"} and ((key, item["name"]) in shown or any(
                    face["name"] == item["name"] for _, face in self.by_id.get(key, ()))):
                continue
            definitions[key] = item
        result = frame.copy()
        if definitions:
            result["definitions"] = definitions
        else:
            del result["definitions"]
        return result

    def _row(self, row, additions, *, skill=False):
        key = row.get("id", row.get("definition_id"))
        if not key or not row.get("effect") or not row.get("name"):
            return row
        # Targets, instance links, availability, cooldown and position are local to the offer.
        face = {"id": key}
        for field in ("name", "effect", "rarity", "tags", "seal"):
            if field in row:
                face[field] = row[field]
        if not skill and "cost" in row:
            face["cost"] = row["cost"]
        local = {k: v for k, v in row.items() if k not in face and k != "definition_id"}
        if "cost" in face and local.get("required_power") == face["cost"]:
            local.pop("required_power", None)
        versions = self.by_id[key]
        for code, known in versions:
            if known == face:
                return dict(f=code, **local)

        self.count += 1
        code = f"f{self.count}"
        # Prefer a known effect even when its cost or other attributes changed.
        compatible = (pair for pair in versions if pair[1].keys() <= face.keys())
        base = max(compatible, key=lambda pair: pair[1]["effect"] == face["effect"], default=None)
        versions.append((code, face))
        if base:
            source, original = base
            entry = dict(like=source, **_changed_fields(original, face, False))
        elif all(key in face for key in FACE_FIELDS[:len(face)]):
            entry = [face[key] for key in FACE_FIELDS[:len(face)]]
        else:
            entry = face
        additions[code] = entry
        return dict(f=code, **local)

    def _deck_rows(self, group, rows, additions):
        if isinstance(rows, dict):
            if group == "decompose_card":
                return rows
            return {ref: self._row(row, additions) for ref, row in rows.items()}
        result = []
        for row in rows:
            if group == "decompose_card" and row.keys() == {"ref", "zone", "price", "same_card_as"}:
                result.append([row["ref"], row["zone"], row["price"], row["same_card_as"]])
                continue
            if group == "move_card" and row.keys() == {"ref", "destination", "id", "name"}:
                identity = next((code for code, face in self.by_id.get(row["id"], ())
                                 if face["name"] == row["name"]), None)
                if identity:
                    result.append([row["ref"], row["destination"], identity])
                    continue
            result.append(self._row(row, additions) if group == "move_card" else row)
        return result

    def _status_effects(self, body, frame):
        # A blessing and the status it creates can have different IDs. Share only literal text.
        player = body.get("self") or {}
        partner = (player.get("preparation") or {}).get("partner") or {}
        blessing = partner.get("blessing")
        if blessing and blessing.get("effect") and blessing.get("definition_id"):
            self.blessings[blessing["definition_id"]] = blessing
        columns = frame.get("status_fields", {}).get("definitions", [])
        if not self.blessings or not body.get("statuses") or "effect" not in columns:
            return
        index = columns.index("effect")
        rules = body["statuses"] = body["statuses"].copy()
        for name, values in rules.items():
            for key, prior in self.blessings.items():
                if name == prior.get("name") and len(values) > index and values[index] == prior["effect"]:
                    rules[name] = values.copy()
                    rules[name][index] = dict(effect_of=key)
                    break

    def _intent_rows(self, unit, additions):
        if not unit.get("visible_intents"):
            return unit
        intents = [self._row(row, additions) for row in unit["visible_intents"]]
        return unit | {"visible_intents": [r["f"] if r.keys() == {"f"} else r for r in intents]}

    def encode(self, body, frame):
        """Encode only rows crossing the wire. Keep the delta baseline fully expanded."""
        result = body.copy()
        additions = {}
        self._status_effects(result, frame)
        if "actions" in body:
            actions = result["actions"] = body["actions"].copy()
            for group in ("play_card", "overclock", "use_skill", "choose_reward"):
                if group in actions:
                    actions[group] = [self._row(row, additions, skill=group == "use_skill") for row in actions[group]]
            for group in ("move_card", "decompose_card"):
                if group in actions:
                    actions[group] = self._deck_rows(group, actions[group], additions)
            cards = actions.get("play_card", [])
            # Shifting an unchanged hand can leave only prev/same_as rows.
            # Keep the same ref lookup as on the full frame when slots permit it.
            if cards and all("slot" in row and row["ref"] == f"c{row['slot']}" for row in cards):
                actions["play_card"] = {
                    row["ref"]: row["f"] if row.keys() == {"ref", "slot", "f"}
                    else {k: v for k, v in row.items() if k not in ("ref", "slot")}
                    for row in cards
                }
        if "inactive" in body:
            inactive = result["inactive"] = body["inactive"].copy()
            for group in ("hand", "skills"):
                if group not in inactive:
                    continue
                rows = [self._row(row, additions, skill=group == "skills") for row in inactive[group]]
                if all(row.keys() == {"slot", "f"} and row["slot"] == n for n, row in enumerate(rows, 1)):
                    rows = [row["f"] for row in rows]
                inactive[group] = rows
        if body.get("selection_cards"):
            rows = [self._row(row, additions) for row in body["selection_cards"]]
            choices = result.get("actions", {}).get("choose_cards", [])
            if (len(choices) == 1 and all(row.keys() == {"instance_id", "f"} for row in rows)
                    and len({row["instance_id"] for row in rows}) == len(rows)
                    and [row["instance_id"] for row in rows] == choices[0].get("instance_ids")):
                # A single ordered mapping supplies the exact legal instance list and each face.
                result["selection_cards"] = {row["instance_id"]: row["f"] for row in rows}
                result["actions"]["choose_cards"] = [{k: v for k, v in choices[0].items() if k != "instance_ids"}]
            else:
                result["selection_cards"] = rows
        if isinstance(body.get("allies"), list) and frame.get("self"):
            result["allies"] = [_ally_row(unit, frame["self"]) for unit in body["allies"]]
        if enemies := body.get("enemies"):
            if isinstance(enemies, dict):
                result["enemies"] = {key: self._intent_rows(unit, additions) for key, unit in enemies.items()}
            else:
                result["enemies"] = [self._intent_rows(unit, additions) for unit in enemies]
        if additions:
            result["faces"] = additions
        return result


def _battle_events(frame, observed):
    """Keep hits, teammate plays and ambiguous evidence. Full event order stays in history."""
    units = [frame["self"], *frame.get("allies", []), *frame.get("enemies", [])]
    visible = {u.get("instance_id", u.get("id")): u for u in units if u}

    def already_visible(change):
        unit = visible.get(change.get("instance_id"))
        if not unit or change.keys() - {"instance_id", "hp", "hp_delta", "shield", "shield_delta", "status_changes"}:
            return False
        for field in ("hp", "shield"):
            if field in change or field + "_delta" in change:
                if field not in change or change[field] != unit.get(field):
                    return False
        if change.get("status_changes"):
            if frame.get("status_fields", {}).get("units", [])[:2] != ["name", "stacks"]:
                return False
            rules = frame.get("statuses", {})
            stacks = {rules[s[0]][0]: s[1] for s in unit.get("statuses") or [] if len(s) > 1 and s[0] in rules}
            for key, (_, after) in change["status_changes"].items():
                if key not in stacks or stacks[key] != after:
                    return False
        return True

    result = []
    for event in frame["recent_events"]:
        if (event["event"] == "observed" and event["source"] == frame["seat"]
                and (event["seq"], event.get("submission_seq")) in observed):
            continue
        if (event["event"] == "visible_change" and event.get("changes")
                and all(already_visible(change) for change in event["changes"])):
            continue
        result.append(event)
    return result


def _short_receipts(delta, previous):
    receipts = delta.get("receipts", [])
    if (delta.get("status") != "submitted" or not receipts or "verification" in delta
            or any("receipt_source" in row or row.get("status") != "submitted" for row in receipts)):
        return
    names = {row["ref"]: row["name"] for kind in ("play_card", "use_skill")
             for row in previous["actions"].get(kind, []) if row.get("name")}
    short = []
    for row in receipts:
        item = {k: v for k, v in row.items() if k not in ("step", "status")}
        if item.get("effect_status") == "observed" and "observation_seq" in item:
            del item["effect_status"]
        if "name" in item and names.get(item.get("ref")) == item["name"]:
            del item["name"]
        short.append(item)
    delta["receipts"] = short
    del delta["submitted_count"], delta["observed_count"]


def _status_delta(old, new):
    """Patch rows by unique name only when replacements and appends preserve their order."""
    before = {row[0]: row for row in old}
    after = {row[0]: row for row in new}
    if len(before) != len(old) or len(after) != len(new) or None in before or None in after:
        return new
    order = [name for name in before if name in after] + [name for name in after if name not in before]
    if order != list(after):
        return new
    changed = [row for name, row in after.items() if before.get(name) != row]
    if len(changed) == len(new):
        return new
    patch = {"set": changed} if changed else {}
    if dropped := [name for name in before if name not in after]:
        patch["drop"] = dropped
    return patch


def _changed_fields(old, new, patch_statuses):
    changes = {k: v for k, v in new.items() if k not in old or old[k] != v}
    if patch_statuses and changes.get("statuses") and old.get("statuses"):
        changes["statuses"] = _status_delta(old["statuses"], new["statuses"])
    return changes


def _unit_delta(old, new, patch_statuses):
    # A changed roster or ambiguous identity needs the original list.
    if len(old) != len(new):
        return new
    changes = {}
    seen = set()
    for before, unit in zip(old, new):
        key = unit.get("instance_id", unit.get("id"))
        if (not isinstance(key, str) or not key or key in seen
                or key != before.get("instance_id", before.get("id"))):
            return new
        seen.add(key)
        if before != unit:
            fields = _changed_fields(before, unit, patch_statuses)
            if removed := [name for name in before if name not in unit]:
                fields["removed"] = removed
            changes[key] = fields
    return changes


def _log_delta(old, new):
    # The visible log may slide forward or be rewritten by event coalescing.
    start = next((i for i, row in enumerate(old) if row == new[0]), None)
    if start is None:
        return new
    keep = len(old) - start
    if old[start:] != new[:keep]:
        return new
    return dict(keep=keep, add=new[keep:])


def snapshot_delta(previous, current, *, after_message=0):
    """Compare public fields only. Ordered groups change atomically when refs or positions shift."""
    delta = dict(base=previous["revision"], revision=current["revision"], next=current["next"])
    removed = [key for key in previous if key not in current and key not in TRANSIENT]
    columns = current.get("status_fields", {}).get("units", [])
    prior_columns = previous.get("status_fields", {}).get("units", [])
    common = min(len(columns), len(prior_columns))
    patch_statuses = common > 0 and columns[0] == "name" and columns[:common] == prior_columns[:common]
    for key, value in current.items():
        if key in ("messages", "message_speakers"):
            continue
        if key in TRANSIENT or (key == "decision_id" and current["next"] == "act"):
            delta[key] = value
            continue
        old = previous.get(key)
        if key in previous and old == value:
            continue
        if key in MERGED and isinstance(old, dict) and isinstance(value, dict):
            removed.extend([key, name] for name in old if name not in value)
            changes = _changed_fields(old, value, patch_statuses and key in ("self", "host", "companion"))
            if key == "self" and isinstance(changes.get("preparation"), dict) and isinstance(old.get("preparation"), dict):
                before = old["preparation"]
                after = value["preparation"]
                removed.extend([key, "preparation", name] for name in before if name not in after)
                changes["preparation"] = _changed_fields(before, after, False)
                if not changes["preparation"]:
                    del changes["preparation"]
            if key == "actions":
                for kind in ("move_card", "decompose_card"):
                    if kind not in changes or not old.get(kind):
                        continue
                    rows = changes[kind]
                    if [r["ref"] for r in rows] == [r["ref"] for r in old[kind]]:
                        changes[kind] = {r["ref"]: {k: v for k, v in r.items() if k != "ref"}
                                         for r, prior in zip(rows, old[kind]) if r != prior}
                for kind in ("play_card", "overclock", "eat_food", "choose_encounter"):
                    if kind in changes and old.get(kind):
                        offers = changes[kind] = changes[kind].copy()
                        _share_faces(offers, previous=old[kind])
            if changes:
                delta[key] = changes
        elif key in ("allies", "enemies") and old and previous.get("battle_number") == current.get("battle_number"):
            delta[key] = _unit_delta(old, value, patch_statuses)
        elif key in ("recent_events", "recent_emotes") and old and value:
            delta[key] = _log_delta(old, value)
        else:
            delta[key] = value
    if removed:
        delta["removed"] = removed
    _short_receipts(delta, previous)
    if messages := [m for m in current.get("messages", []) if m["seq"] > after_message]:
        delta["messages"] = messages
        if "message_speakers" in current:
            speakers = current["message_speakers"]
            delta["message_speakers"] = {m["speaker"]: speakers[m["speaker"]] for m in messages}
    return delta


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
            if "cooldown" in value:
                # Unity wraps the cooldown suffix in the same color span as the rule.
                suffix = f"剩余冷却:{value['cooldown']}"
                item = item.rstrip().removesuffix(suffix).rstrip().replace("<br>", "\n")
        elif (key == "face" and child == "") or (
                key == "tags" and isinstance(child, list) and all(tag == "" for tag in child)):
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


def _lobby_action(action, origins):
    if action["kind"] != "configure_build":
        return action
    slot = action["slot"]
    if slot in ("main", "secondary") and action.get("attribute") in origins:
        origin = origins[action["attribute"]]
        result = action.copy()
        for key in ("name", "effect", "cards", "upper_bound"):
            source = slot + "_cap" if key == "upper_bound" else key
            if key in action and source in origin and action[key] == origin[source]:
                del result[key]
        return result
    return action


def _lobby(view):
    seat = view["seat"]
    player = view[seat]
    if not player or not player.get("preparation"):
        return
    # Career selection regenerates an instance even when its public data is identical.
    preparation = player["preparation"].copy()
    for key in ("career", "partner"):
        if preparation.get(key):
            preparation[key] = _without_instance(preparation[key])
    view[seat] = player | {"preparation": preparation}
    origins = preparation.get("origins", {})
    view["actions"] = [_lobby_action(action, origins) for action in view["actions"]]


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


def is_private_stock(action):
    return action["kind"] in PRIVATE_STOCK and action.get("instance_id") == "stock"


def summarize_private_stock(action):
    if not is_private_stock(action):
        return action
    return {k: v for k, v in action.items() if k != "targets"} | {"stock_count": len(action["targets"])}


def choice_refs(offer):
    """Only the ordered choices in this decision can be submitted."""
    return {f"i{i}": instance for i, instance in enumerate(offer["instance_ids"], 1)}


def decision_ref(decision, number):
    """Give native GUID windows a short public name. Already short names need no alias."""
    return f"d{number}" if decision and len(decision) == 32 else decision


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


def _face(item):
    row = item.copy()
    if "definition_id" in row:
        row["id"] = row.pop("definition_id")
    row.pop("instance_id", None)
    row.pop("card_id", None)
    if isinstance(row.get("seal"), dict):
        row["seal"] = _without_instance(row["seal"])
    if "cost" in row and row.get("required_power") is not None and row["required_power"] == row["cost"]:
        del row["required_power"]
    if "cooldown" in row and row.get("popularity_cost") is None:
        row.pop("popularity_cost", None)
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
                for key in ("name", "id"):
                    if row.get(key) == cards[instance].get(key):
                        row.pop(key, None)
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
    # Hand selection, deck selection and relic ordering are separate windows.
    # Number available choices first, independently of hand and UI order.
    links = {}
    choice = refs.get("choose_cards") or refs.get("reorder_relics")
    if choice:
        links = {instance: ref for ref, instance in choice_refs(choice).items()}

    def link(instance):
        return links.setdefault(instance, f"i{len(links) + 1}")

    def linked_item(item):
        row = _without_instance(item)
        instance = row.pop("card_id", item.get("instance_id"))
        if instance in links:
            row["instance_id"] = links[instance]
        if row.get("seal"):
            row["seal"] = _without_instance(row["seal"])
        return row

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
        row = {k: v for k, v in summarize_private_stock(action).items() if k != "kind"}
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
        face = _face(row)
        if view.get("phase") == "modal" and kind in ("confirm", "cancel"):
            if "confirmation" in view and face.get("text") == view["confirmation"]:
                face.pop("text", None)
            if "item" in face:
                face["item"] = _without_instance(face["item"])
        if kind == "choose_reward" and (row.get("reward_type"), row.get("text"), row.get("description")) in (
            ("Card", "卡牌", "选择卡牌"), ("Bless", "祝福", "选择你的道路")
        ):
            del face["text"], face["description"]
        if kind == "unequip_relic" and face.get("text") == UNEQUIP_NOTICE:
            del face["text"]
        if kind == "choose_enchant_card" and row.get("seal") and "enchantment" in view:
            # The pending seal is shared by every card on the same preview panel.
            if all(view["enchantment"].get(k) == v for k, v in row["seal"].items()):
                del face["seal"]
        if "instance_ids" in row:
            face["instance_ids"] = [links[i] for i in row["instance_ids"]]
            if "selected_ids" in row:
                face["selected_ids"] = [link(i) for i in row["selected_ids"]]
        elif kind == "deselect_card":
            # Deck choices identify physical cards, but a click targets a UI row.
            face["instance_id"] = link(row["card_id"] if view["selection"] == "Deck" else instance)
        elif kind in ("unequip_relic", "equip_relic", "sell_relic", "share_relic"):
            face["instance_id"] = link(instance)
        groups.setdefault(kind, []).append(dict(ref=ref, **face))
    encounters = groups.get("choose_encounter", [])
    if len(encounters) > 1 and encounters[0].get("targets"):
        targets = encounters[0]["targets"]
        if all(row.get("targets") == targets for row in encounters):
            view["encounter_targets"] = targets
            for row in encounters:
                del row["targets"]
    if player and player.get("equipped_relics"):
        player["equipped_relics"] = [linked_item(item) for item in player["equipped_relics"]]
    if "selection_cards" in view:
        view["selection_cards"] = [linked_item(item) for item in view["selection_cards"]]
    # Deck has its own instance list. Hand-based selectors still need the hand IDs.
    hand_selection = view.get("selection") not in (None, "Deck")
    inactive = {}
    for key, items in sources.items():
        remaining = [(slot, item) for slot, item in enumerate(items, 1) if slot not in matched[key]]
        if key in ("candidates", "items"):
            panel = "shop" if key == "items" else "card_reward"
            view[panel] = view[panel] | {key: [dict(slot=slot, **_without_instance(item)) for slot, item in remaining]}
        elif remaining:
            inactive[key] = []
            for slot, item in remaining:
                face = _face(item)
                if key == "hand" and hand_selection and item.get("instance_id") in links:
                    face["instance_id"] = links[item["instance_id"]]
                inactive[key].append(dict(slot=slot, **face))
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


def _share_faces(offers, *, previous=None):
    """Reuse only an exact face. The current ref and slot always come from the new offer."""
    seen = defaultdict(list)

    def face(row):
        return {k: v for k, v in row.items() if k not in ("ref", "slot")}

    if previous is not None:
        for row in previous:
            if "same_as" not in row:
                seen[row.get("id", row.get("text"))].append((row["ref"], face(row)))
    borrowed = {}
    for index, row in enumerate(offers):
        if "same_as" in row:
            # Point copies directly at the previous face, never through another reference.
            if row["same_as"] in borrowed:
                offers[index] = dict(ref=row["ref"], slot=row["slot"], prev=borrowed[row["same_as"]])
            continue
        if previous is None and ("slot" not in row or "id" not in row):
            continue
        fields = face(row)
        copies = seen[row.get("id", row.get("text"))]
        for ref, original in copies:
            if fields == original:
                short = {k: row[k] for k in ("ref", "slot") if k in row}
                short["prev" if previous is not None else "same_as"] = ref
                offers[index] = short
                if previous is not None:
                    borrowed[row["ref"]] = ref
                break
        else:
            if previous is None:
                copies.append((row["ref"], fields))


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
        if not view.get("in_battle") and not view.get("lobby"):
            row.pop("id", None)
        if row.get("instance_id") and row.get("id", row["instance_id"]) == row["instance_id"]:
            row["id"] = row.pop("instance_id")
        if row.get("character_name") == row.get("name"):
            row.pop("character_name", None)
        if row.get("career"):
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


def _hints(view):
    phase = view.get("phase")
    actions = view["actions"]
    kinds = {action["kind"] for action in actions}
    hints = []
    if phase == "lobby" and (view[view["seat"]] or {}).get("preparation"):
        hints.append("按主动、被动和费用选伙伴、本源与卡包。档案默认勾选不代表推荐，查包内清单用 get_definitions(details=true)。")
        if "configure_build" in kinds:
            hints.append("基础包计入 pack_min。先开再关，逐步核对本源联动与已选包，配置确认后按 ready 候选准备。")
    if "overclock" in kinds:
        hints.append("超频不出牌，可能致死。每件协议加 1 魔能，基础自伤为各自次数加一的平方之和。核对生命与魔能，勿自动重试。")
    if "play_card" in kinds and view["decision_ready"] and any(
            a["kind"] == "play_card" and a.get("definition_id") == "Crowdfundingcard_67" for a in actions):
        hints.append("悲悯卡面可能沿用旧预览。出牌时按所选目标重算，基础伤害 D=目标当前生命//2，基础自伤=自身生命上限×D//max(1,目标生命上限)。")
    if view.get("in_battle") and any(
            buff["definition_id"] == "SpecialBuff_HJE_AbsoluteShield"
            for enemy in view.get("enemies", []) for buff in enemy.get("statuses") or []):
        hints.append("结构防护最后一层复活时会移除限伤，本回合仍可能受伤。")
    if kinds & {"play_card", "use_skill"} and any(
            buff["definition_id"] == "buff_chaos" for buff in view[view["seat"]].get("statuses") or []):
        hints.append("混乱下首步按现费，后续只排基础零费牌（base_zero=true）和可用技能。现费为 0 不保证基础零费，仍逐步核对。")
    if phase == "rewards" and any(a.get("reward_type") in ("Money", "Relic") for a in actions):
        hints.append("金币、固定遗物可连领，遗物展示可显式接 acknowledge_item。末步可开祝福或卡组，领尽可指定 finish_rewards。")
    if phase == "rewards" and view.get("card_rewards_remaining"):
        hints.append("逐组打开 Card 奖励，核对剩余组数和实际入组。")
    if reward := view.get("card_reward"):
        if reward["reserve_count"] >= reward["reserve_max"]:
            hints.append("备选满，先 open_deck 看能否免费移入主牌，仍需腾位再付费分解冗余备选。关窗后核对原组、空位和新候选。")
        else:
            hints.append("选择后核对回执中的实得与备选数量。")
            if view.get("after_card_reward_cards"):
                hints.append("选牌后可接 after_card_reward_cards 中一组，翻面后另选。")
    if view.get("after_blessing_cards"):
        hints.append("可依次指定祝福、acknowledge_item、after_blessing_cards 中的组。仅核对对应祝福展示后开组，选牌另决策。")
    if "close_deck" in kinds:
        hints.append("可连续移牌，再明确指定 close_deck；需要地图准备时另列 map_ready，实际出现才执行。")
    if "choose_cards" in kinds:
        hints.append("instance_ids 提交 min 到 max 个不同短号，排除 selected_ids。")
    if "decompose_card" in kinds:
        hints.append("分解扣钱，不急可留到商店卖钱。批量分解不同卡逐张附原 price，核对余额和主牌下限。")
    if view.get("deck_blockers"):
        hints.append("deck_blockers 的 card_refs 只标识受限卡，不能据此报价。无法腾位时报告限制，等待接管。")
    if kinds & {"sell_card", "sell_relic"}:
        hints.append("单步出售不可撤回。提交 price，预算按 expected_gain。")
    if phase == "shop" and any(a["kind"] == "buy" and a.get("destination") == "unequipped" for a in actions):
        hints.append("遗物满槽，直接买入备用区。可先卖弱装，核对空位再买。")
    if phase == "modal" and "confirm" in kinds:
        hints.append("尚未扣款。确认需附 price。取消后再买可能不再询问。")
    if not view.get("in_battle"):
        book = {a["kind"] for a in actions if a.get("definition_id") == CHAOS_RELIC}
        if "sell_relic" in book:
            hints.append("优先用 sell_relic 单步卖出《死灵之书》(relic_63) 换钱，避免开战混乱。")
        elif book:
            hints.append("《死灵之书》(relic_63) 开战施加混乱。避免购买或装备，固定奖励照领，之后优先卖出。")
    if any(a["kind"] == "unequip_relic" and a.get("text") == UNEQUIP_NOTICE for a in actions):
        hints.append("卸下的遗物存入个人备用区，需在营地重装。")
    if phase == "warehouse":
        hints.append("共享仓库先沟通，核对剩余次数，勿取队友预留物品。")
    if phase == "relics":
        hints.append("私人仓库取物消耗机会，满槽先卸后装，按触发顺序排列遗物。")
        if any(map(is_private_stock, actions)):
            hints.append("用 lookup_game(private_storage=true) 查本页可取物品，把选中的 id 填入对应库存动作的 target。")
        if "withdraw_private_money" in kinds:
            hints.append("一次取款用完剩余次数或达到金币上限，核对实际到账。")
    if phase == "rest":
        hints.append("可按序连吃不同食物，核对复活、回血和上限收益。离开前用 open_relics 检查私库的牌、遗物和取款机会。")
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
        omit = {"elapsed_ms", "stage", "change_source", "evidence", "request_id"}
        if kind in ("submitted", "observed", "burned", "overclock") and event.get("definition_id"):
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
    if result:
        view["definitions"] = result


def _receipt(receipt, view):
    verification = view.get("verification")
    if verification and receipt.get("request_id") == verification["request_id"]:
        # The full evidence is already in verification, including the original instance.
        return {k: v for k, v in receipt.items() if k in ("ref", "step", "status", "effect_status")}
    if receipt.get("status") == "unconfirmed" or (
            view.get("snapshot_status") == "unavailable" and "request_id" in receipt
            and receipt.get("effect_status") != "observed"):
        return receipt
    omit = {"ack_ms", "followup_ms", "instance_id", "instance_ids"}
    # Only the chosen enchantment needs an instance for comparison with the later build.
    if receipt.get("kind") == "choose_enchant_card" and receipt.get("status") == "submitted":
        omit.remove("instance_id")
    if "receipt_source" not in receipt:
        omit.add("request_id")
    if receipt.get("name") and receipt.get("kind") in ("play_card", "use_skill"):
        omit.add("definition_id")
        if receipt.get("ref"):
            omit.add("kind")
    if receipt.get("ref") == receipt.get("kind"):
        omit.add("kind")
    row = {k: v for k, v in receipt.items() if k not in omit and v is not None}
    if "received" in row:
        row["received"] = _without_instance(row["received"])
        if row["received"].get("seal"):
            row["received"]["seal"] = _without_instance(row["received"]["seal"])
    return row


def compact_snapshot(snapshot) -> dict:
    view = snapshot.copy()
    for key in ("run_id", "adventure_id", "battle_id", "ack_ms", "followup_ms"):
        view.pop(key, None)
    if view.get("status") != "unconfirmed":
        view.pop("request_id", None)
    if view.get("reason") is None:
        view.pop("reason", None)
    if view.get("manual") is False:
        del view["manual"]
    if view.get("warehouse", {}).get("items"):
        items = [_without_instance(item) for item in view["warehouse"]["items"]]
        view["warehouse"] = view["warehouse"] | {"items": items}
    for key in ("modifiers", "after_blessing_cards", "after_card_reward_cards"):
        if view.get(key):
            view[key] = [_without_instance(item) for item in view[key]]
    view["next"] = _next(view)
    refs = action_refs(view["actions"]) if view["next"] == "act" else {}
    if view["next"] == "act" and not refs:
        view.update(next="stop", reason="invalid_offers")
    view["decision_ready"] = view["next"] == "act"
    hints = _hints(view)
    if hints:
        view["hints"] = hints
    definitions = view.pop("definitions")
    if view.get("phase") == "lobby":
        _lobby(view)
        if refs:
            refs = action_refs(view["actions"])
    if view.get("phase") == "map" and view.get("options"):
        options = view["options"]
        if all(row.keys() == {"slot", "text"} for row in options):
            nodes = {row["slot"]: row["text"] for row in options}
            if len(nodes) == len(options):
                view["map_nodes"] = nodes
                del view["options"]
    view["self"] = view.pop(view["seat"])
    _chat(view)
    _units(view, definitions)
    _actions(view, refs, definitions)
    view["recent_events"] = _events(view["recent_events"])
    for key in ("receipts", "not_attempted"):
        if key in view:
            view[key] = [_receipt(r, view) for r in view[key]]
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
        for key in ("host_status", "companion_status", "host_updated_ms", "companion_updated_ms", "room_open", "seat_available"):
            view.pop(key, None)
    for key in ("messages", "recent_events", "recent_emotes", "missing", "modifiers"):
        if view.get(key) == []:
            del view[key]
    if view.get("phase") != "lobby":
        _definitions(view, definitions)
    if view.get("in_battle"):
        _status_tables(view)
        _share_faces(view["actions"].get("play_card", []))
        view.pop("resumed_battles", None)
        if view["self"]:
            for key in ("deck_min", "deck_max", "reserve_max"):
                view["self"].pop(key, None)
    first = ("next", "decision_id", "decision_ready", "revision", "seat", "connected", "synced", "seat_claimed",
             "phase", "round", "stage", "animating", "settling", "status", "reason", "verification", "receipts",
             "submitted_count", "observed_count", "stopped_at", "not_attempted", "selection", "status_fields", "self", "actions",
             "inactive", "selection_cards", "card_reward", "enemies", "allies", "recent_events", "statuses")
    return {k: view[k] for k in first if k in view} | view


def compact_build(body, index=None):
    """Group only plain, interchangeable copies. Keep sealed/transformed instances and relic order."""
    index = index or {}
    result = {k: v for k, v in body.items() if k not in ("starting_build", "run_id")}
    build = body.get("current_build")
    if build is None:
        return result
    current = build.copy()
    if current.get("career"):
        current["career"] = _without_instance(current["career"])
    for key in ("relics", "unequipped"):
        if key in current:
            current[key] = [_without_instance(item) for item in current[key]]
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
    result = {k: v for k, v in body.items() if k not in ("events", "run_id", "battle_id")}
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
    result.update(rounds=list(rounds.values()), important=_events(important),
                  unmatched=_events([e for key, e in submitted.items() if key not in observed]))
    result["names"] = {key: index[key]["name"] for group in rounds.values() for key in group["cards"] if key in index}
    return result
