"""Join the local snapshots and submit commands only to the seat bound at startup."""

import asyncio
import base64
import json
import logging
import os
from pathlib import Path
import re
import secrets
import time
from typing import Literal, get_args
from uuid import uuid4

from companion_compact import (
    CHAOS_RELIC, PRIVATE_STOCK, action_refs, choice_refs, compact_build, compact_history,
    compact_snapshot, decision_ref, is_private_stock, summarize_private_stock,
)
import knowledge


ActionKind = Literal[
    "choose_career", "configure_build", "ready", "play_card", "overclock", "use_skill", "choose_cards", "deselect_card", "end_turn",
    "buy", "sell_card", "sell_relic", "decompose_card", "refresh_shop", "open_deck", "close_deck", "move_card", "equip_relic",
    "unequip_relic", "choose_reward", "choose_option", "leave_shop", "finish_rewards",
    "map_ready", "confirm", "cancel", "advance_dialogue", "open_relics", "close_relics", "leave_rest",
    "eat_food", "open_private_cards", "take_private_card", "take_private_relic", "reorder_relics",
    "open_warehouse", "close_warehouse", "warehouse_cards", "warehouse_relics",
    "share_card", "share_relic", "take_shared_card", "take_shared_relic",
    "skip_reward", "acknowledge_item", "choose_enchant_card", "finish_run",
]
HostOnlyKind = Literal["choose_encounter"]
CompanionOnlyKind = Literal["consent_restart", "withdraw_private_money"]
BATTLE_ACTIONS = {"play_card", "overclock", "use_skill", "choose_cards", "deselect_card", "end_turn", "consent_restart"}
REMOVAL_PHASES = {
    "sell_card": {"shop", "deck"},
    "sell_relic": {"map", "shop", "relics"},
    "decompose_card": {"deck"},
}
ACK_SECONDS = 3
SNAPSHOT_LIFETIME_MS = 5000
NEXT_CARD_SECONDS = 2
REWARD_SECONDS = 3
PLAYS = {"play_card", "use_skill"}
ADVENTURE_EFFECTS = {"move_card", "choose_reward", "eat_food", "decompose_card", "sell_relic", "withdraw_private_money"}
FOLLOWUP_ACTIONS = {"play_card", "use_skill", "choose_cards", "overclock", "eat_food", "finish_rewards",
                    "buy", "confirm", "cancel", "sell_relic", "take_private_card", "take_private_relic",
                    "withdraw_private_money",
                    "open_deck", "close_deck", "move_card", "decompose_card", "choose_enchant_card", "choose_encounter"}
SOCIAL_REQUESTS = {"send_message", "send_emote"}
INSPECTIONS = {"get_piles": "piles", "get_teammates": "teammates"}
PRIVATE_PANELS = {
    "after_blessing_cards": "blessing",
    "after_card_reward_cards": "card_reward",
    "card_reward": "card_reward", "card_rewards_remaining": "rewards",
    "deck_blockers": "deck", "enchantment": "card_selection",
}
TEAM_FIELDS = (
    "id", "instance_id", "character_name", "career", "hp", "max_hp", "shield", "status", "name", "kind",
    "selectable", "power", "max_power", "ended", "resources", "money", "statuses",
)
PROFILE_FIELDS = ("instance_id", "hp", "max_hp", "money", "attributes", "attribute_limits",
                  "career", "relics", "blessings", "statuses")


def teammate(player):
    if player is None:
        return None
    return {key: player[key] for key in TEAM_FIELDS if key in player}


def available_emotes(buttons):
    # Duplicate IDs cannot identify a single button. Suppress every occurrence.
    available = {}
    seen = set()
    for button in buttons:
        if not isinstance(button, dict):
            continue
        instance = button.get("instance_id")
        if not isinstance(instance, str) or not instance.strip():
            continue
        if instance in seen:
            available.pop(instance, None)
            continue
        seen.add(instance)
        name = button.get("name")
        if isinstance(name, str) and name.strip():
            available[instance] = name
    return available


def emote_id(buttons, *, name=None, instance_id=None):
    if name is None:
        return instance_id if instance_id in buttons else None
    matches = [key for key, label in buttons.items() if label == name]
    return matches[0] if len(matches) == 1 else None


def visible_event(event, source, own_seat):
    if source != own_seat and "request_id" in event:
        event = {k: v for k, v in event.items() if k != "request_id"}
    # An overclock attempt doesn't play its card. Burns can also come from a pile.
    if source != own_seat and event.get("event") in ("overclock", "burned"):
        event = {k: v for k, v in event.items() if k not in ("definition_id", "instance_id", "card_id")}
    return event | {"source": source}


def open_shared(path):
    if os.name != "nt":
        return path.open("rb")
    # Unity replaces snapshots atomically. A normal Windows open denies FILE_SHARE_DELETE.
    import _winapi
    import msvcrt

    share_read_write_delete = 1 | 2 | 4
    for attempt in range(2):
        try:
            handle = _winapi.CreateFile(str(path), _winapi.GENERIC_READ, share_read_write_delete,
                                        0, _winapi.OPEN_EXISTING, 0, 0)
            break
        except PermissionError as error:
            # File.Replace can briefly lock the destination even with delete sharing.
            if attempt or error.winerror != 32:
                raise
            time.sleep(0.002)
    return os.fdopen(msvcrt.open_osfhandle(handle, os.O_RDONLY), "rb")


def read_json(path):
    try:
        with open_shared(path) as stream:
            modified = os.fstat(stream.fileno()).st_mtime
            data = json.load(stream)
    except PermissionError as error:
        # A locked snapshot cannot authorize a command. Recheck on the next poll.
        logging.warning("Cannot read %s: %s", path.name, error)
        return {}, 0
    except (FileNotFoundError, UnicodeDecodeError, json.JSONDecodeError):
        return {}, 0
    return (data, modified) if isinstance(data, dict) else ({}, 0)


def publish(path, data, *, replace):
    temp = path.with_suffix(f".{uuid4().hex}.tmp")
    try:
        try:
            temp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        except OSError as error:
            logging.warning("Cannot prepare %s: %s", path.name, error)
            return False
        if replace:
            temp.replace(path)
        else:
            # Atomic create-if-absent. A second claimant cannot overwrite an unread command.
            os.link(temp, path)
        return True
    finally:
        try:
            temp.unlink(missing_ok=True)
        except OSError as error:
            # Cleanup cannot undo a successful link. Keep waiting for its original receipt.
            logging.warning("Cannot remove %s: %s", temp.name, error)


def find_action(actions, action):
    matches = [a for a in actions if a["kind"] == action["kind"]
               and a.get("instance_id") == action.get("instance_id")]
    return matches[0] if len(matches) == 1 else None


def reward_available(state, action):
    if action["kind"] == "finish_rewards":
        return state.get("phase") == "rewards" and state.get("card_rewards_remaining") == 0
    if state.get("phase") != "card_reward":
        return True
    reward = state.get("card_reward")
    if not reward:
        return False
    if action["kind"] != "choose_reward":
        return True
    return (reward["reserve_count"] < reward["reserve_max"] and not reward.get("blocked_reason")
            and any(card["instance_id"] == action.get("instance_id") and not card.get("blocked_reason")
                    for card in reward["candidates"]))


def private_storage_available(state, action):
    stock = is_private_stock(action)
    if not stock and action["kind"] != "withdraw_private_money":
        return True
    panel = state.get("private_storage")
    if state["seat"] != "companion" or state.get("phase") != "relics" or not isinstance(panel, dict):
        return False
    if stock:
        tab, _ = PRIVATE_STOCK[action["kind"]]
        taken = "card_taken" if tab == "cards" else "relic_taken"
        targets = action.get("targets")
        return (panel.get("tab") == tab and panel.get(taken) is False and isinstance(targets, list) and bool(targets)
                and all(isinstance(key, str) and key for key in targets))
    remaining = panel.get("withdrawals_left")
    return ("instance_id" not in action and "targets" not in action
            and type(remaining) is int and type(action.get("uses")) is int and 0 < action["uses"] <= remaining
            and type(action.get("expected_gain")) is int and action["expected_gain"] > 0)


def check_action(actions, action):
    candidate = find_action(actions, action)
    if not candidate:
        return "rejected"
    if candidate.get("price") != action.get("price"):
        return "stale"
    targets = candidate.get("targets")
    if targets is not None:
        if "target_id" not in action:
            return "rejected"
        if action["target_id"] not in targets:
            return "stale"
    elif "target_id" in action:
        return "rejected"
    if action["kind"] == "choose_cards":
        chosen = action.get("instance_ids")
        if (chosen is None or not candidate["min"] <= len(chosen) <= candidate["max"]
                or len(set(chosen)) != len(chosen) or not set(chosen) <= set(candidate["instance_ids"])):
            return "rejected"
    elif action["kind"] == "reorder_relics":
        chosen = action.get("instance_ids")
        current = candidate["instance_ids"]
        if (chosen is None or chosen == current or len(chosen) != len(current)
                or set(chosen) != set(current)):
            return "rejected"
    elif "instance_ids" in action:
        return "rejected"
    return None


def decompositions_fit(state, offers):
    player = state[state["seat"]]
    build = player.get("current_build") or {}
    if not {"deck", "reserve"} <= build.keys() or sum(row["price"] for row in offers) > player.get("money", -1):
        return False
    removing = sum(row.get("zone") == "deck" for row in offers)
    if removing and ("deck_min" not in player or len(build["deck"]) - removing < player["deck_min"]):
        return False
    for offer in offers:
        zone = offer.get("zone")
        if zone not in ("deck", "reserve"):
            return False
        matches = [card for card in build[zone] if card.get("instance_id") == offer["instance_id"]]
        if len(matches) != 1 or any(matches[0].get(key) != offer.get(key) for key in ("definition_id", "seal")):
            return False
    return True


def reward_plan(state, offers):
    for i, row in enumerate(offers):
        if row["kind"] == "acknowledge_item":
            if not i or offers[i - 1].get("reward_type") != "Relic":
                return False
        elif row["kind"] == "finish_rewards":
            # The native close button can discard unclaimed money, relics or blessings.
            return (i == len(offers) - 1 and state.get("card_rewards_remaining") == 0
                    and all(action in offers for action in state["actions"]))
        elif row["kind"] != "choose_reward" or row.get("reward_type") not in ("Money", "Relic"):
            return (i == len(offers) - 1 and row["kind"] == "choose_reward"
                    and row.get("reward_type") in ("Bless", "Card"))
    return True


def resolve_plan(state, steps):
    """Resolve exactly once, against the same ordered offers used for display."""
    if not 1 <= len(steps) <= 8:
        return [], [], "rejected"
    refs = action_refs(state["actions"])
    if state.get("phase") == "deck":
        refs["map_ready"] = {"kind": "map_ready"}
    if state.get("phase") in ("blessing", "rewards"):
        refs["acknowledge_item"] = {"kind": "acknowledge_item"}
    if state.get("phase") in ("blessing", "card_reward"):
        for group in state.get(f"after_{state['phase']}_cards", []):
            refs[group["ref"]] = dict(kind="choose_reward", reward_type="Card", instance_id=group["instance_id"],
                                      text=group["text"])
    plan = []
    offers = []
    for step in steps:
        offer = refs.get(step["ref"])
        if not offer:
            return [], [], "rejected"
        action = {"kind": offer["kind"]}
        if "instance_id" in offer:
            action["instance_id"] = offer["instance_id"]
        for field in ("price", "target"):
            if field in step:
                action["target_id" if field == "target" else field] = step[field]
        if "instance_ids" in step:
            if "instance_ids" not in offer:
                return [], [], "rejected"
            choices = choice_refs(offer)
            if any(ref not in choices for ref in step["instance_ids"]):
                return [], [], "rejected"
            action["instance_ids"] = [choices[ref] for ref in step["instance_ids"]]
        failure = check_action([offer], action)
        if failure:
            return [], [], failure
        plan.append(action)
        offers.append(offer)
    if check_action(state["actions"], plan[0]):
        return [], [], "rejected"
    if len(plan) == 1:
        return plan, offers, None
    kinds = [a["kind"] for a in plan]
    unique = [(a["kind"], a.get("instance_id")) for a in plan if a["kind"] != "acknowledge_item"]
    if len(set(unique)) != len(unique):
        return [], [], "rejected"
    if state.get("in_battle"):
        allowed = (all(kind in PLAYS for kind in kinds[:-1])
                   and (kinds[-1] in PLAYS or offers[-1] == {"kind": "end_turn"}))
    elif state["phase"] == "rest":
        allowed = all(kind == "eat_food" for kind in kinds)
    elif state["phase"] == "deck" and kinds[0] == "decompose_card":
        allowed = all(kind == "decompose_card" for kind in kinds) and decompositions_fit(state, offers)
    elif state["phase"] == "deck":
        count = kinds.count("move_card")
        allowed = kinds[:count] == ["move_card"] * count and kinds[count:] in (
            [], ["close_deck"], ["close_deck", "map_ready"])
    elif state["phase"] == "rewards":
        allowed = reward_plan(state, offers)
    elif state["phase"] == "card_reward":
        allowed = (kinds == ["choose_reward", "choose_reward"]
                   and any(group["ref"] == steps[-1]["ref"] for group in state.get("after_card_reward_cards", [])))
    elif state["phase"] == "blessing":
        allowed = (kinds == ["choose_reward", "acknowledge_item"] or
                   kinds == ["choose_reward", "acknowledge_item", "choose_reward"]
                   and offers[-1].get("reward_type") == "Card")
    else:
        allowed = False
    return (plan, offers, None) if allowed else ([], [], "rejected")


def adventure_evidence(prior, state, action):
    """Use changes in this seat's build only. A missing offer alone proves no gain."""
    before, after = prior[prior["seat"]], state[state["seat"]]
    result = {"effect_status": "unknown"}
    if (not before or not after or state.get("run_id") != prior["run_id"] or not state["seat_claimed"]
            or not state["connected"] or state.get("battle_id") != prior.get("battle_id")):
        return result
    kind = action["kind"]
    offer = find_action(prior["actions"], action)
    stock = is_private_stock(action)
    if (stock or kind == "withdraw_private_money") and prior.get("adventure_id") != state.get("adventure_id"):
        return result
    if kind == "withdraw_private_money":
        remaining = (state.get("private_storage") or {}).get("withdrawals_left")
        previous = prior["private_storage"].get("withdrawals_left")
        if (type(remaining) is int and remaining >= 0 and previous - remaining == offer["uses"]
                and "money" in before and "money" in after
                and after["money"] - before["money"] == offer["expected_gain"]):
            result.update(money_delta=offer["expected_gain"], effect_status="observed")
        return result
    if kind == "sell_relic":
        if "expected_gain" in offer:
            result["expected_gain"] = offer["expected_gain"]
        if "money" not in before or "money" not in after or prior.get("adventure_id") != state.get("adventure_id"):
            return result
        # A wallet change alone is not evidence that the quoted instance was sold.
        old = before.get("current_build") or {}
        new = after.get("current_build") or {}
        instance = action["instance_id"]
        source = offer.get("zone")
        if source not in old or not any(item.get("instance_id") == instance for item in old[source]):
            return result
        for zone in ("relics", "unequipped"):
            if zone not in new or any(item.get("instance_id") == instance for item in new[zone]):
                return result
        gain = after["money"] - before["money"]
        result["money_delta"] = gain
        if gain != action["price"]:
            result["price_delta"] = gain - action["price"]
        if gain == offer.get("expected_gain"):
            result["effect_status"] = "observed"
        return result
    if kind == "eat_food":
        # Food healing is quoted again after every meal. Use the offer actually clicked.
        if (state.get("phase") != "rest" or not state["decision_ready"] or state.get("animating")
                or any(row.get("instance_id") == action["instance_id"] for row in state["actions"])
                or not all(key in before and key in after for key in ("hp", "max_hp"))):
            return result
        result.update(hp_delta=after["hp"] - before["hp"], max_hp_delta=after["max_hp"] - before["max_hp"])
        if result["hp_delta"] == offer.get("hp_gain") and result["max_hp_delta"] == offer.get("max_hp_gain"):
            result["effect_status"] = "observed"
        return result
    for field in ("money", "deck_count", "reserve_count"):
        if field in after:
            result[field] = after[field]
    zone = offer.get("destination")
    if kind == "choose_reward":
        if prior["phase"] == "card_reward":
            zone = "reserve"
        elif prior["phase"] == "blessing":
            zone = "blessings"
        elif offer.get("reward_type") == "Money":
            if "expected_gain" in offer and "money" in before and "money" in after:
                result["money_delta"] = after["money"] - before["money"]
                if result["money_delta"] == offer["expected_gain"]:
                    result["effect_status"] = "observed"
            return result
        elif offer.get("reward_type") in ("Card", "Bless"):
            if state["phase"] == {"Card": "card_reward", "Bless": "blessing"}[offer["reward_type"]]:
                result.update(effect_status="observed", opened=state["phase"])
            return result
    old = before.get("current_build") or {}
    new = after.get("current_build") or {}
    if kind == "decompose_card":
        if "money" not in before or "money" not in after or not decompositions_fit(prior, [offer]):
            return result
        result["money_delta"] = after["money"] - before["money"]
        if result["money_delta"] != -action["price"]:
            return result
        for area in ("deck", "reserve"):
            if area not in new or any(card.get("instance_id") == action["instance_id"] for card in new[area]):
                return result
            if len(new[area]) != len(old[area]) - (area == offer["zone"]):
                return result
        result["effect_status"] = "observed"
        return result
    if not zone or zone not in old or zone not in new:
        return result
    added = [item for item in new[zone] if item not in old[zone]]
    if len(new[zone]) != len(old[zone]) + 1 or len(added) != 1:
        return result
    item = added[0]
    definition = action["target_id"] if stock else offer.get("definition_id", item.get("definition_id"))
    if not item.get("instance_id") or item.get("definition_id") != definition:
        return result
    if stock:
        areas = ("deck", "reserve") if kind == "take_private_card" else ("relics", "unequipped")
        if any(existing.get("instance_id") == item["instance_id"] for area in areas for existing in old.get(area, [])):
            return result
    elif (kind == "move_card" or zone == "reserve") and item["instance_id"] != action["instance_id"]:
        return result
    if kind == "move_card":
        source = "deck" if zone == "reserve" else "reserve"
        if source not in old or source not in new or item not in old[source] or item in new[source]:
            return result
    result.update(effect_status="observed", destination=zone, received=item)
    return result


def passive_map_action(action):
    if action["kind"] == "sell_relic":
        return action.get("definition_id") != CHAOS_RELIC
    return action["kind"] in ("open_deck", "unequip_relic")


class CompanionBridge:
    def __init__(self, directory: Path, index, seat="companion"):
        self.directory = directory
        self.index = index
        self.client_id = uuid4().hex
        self.seat = seat
        self.allowed = get_args(ActionKind) + get_args(HostOnlyKind if seat == "host" else CompanionOnlyKind)
        self.other = "companion" if seat == "host" else "host"
        self.command = directory / ("host.request.json" if seat == "host" else "command.json")
        self.heartbeat = directory / ("host.heartbeat.json" if seat == "host" else "heartbeat.json")
        self.response = directory / ("host.response.json" if seat == "host" else "ack.json")
        self.next_heartbeat = 0
        self.revision = 0
        self.state = {}
        self.history = {}
        self.spent = set()
        self.session = None
        self.quit_file = None
        self.stopped = False
        self.pair_expires_ms = None
        self.run = None
        self.observed_run = None
        self.decision_revision = 0
        self.social_revision = 0
        self.last_message = self.last_emote = None
        self.last_decision = None
        self.last_frame = None
        self.window_number = None
        self.window_key = None
        self.pending = None
        self.busy = asyncio.Lock()
        self.screenshot_lock = asyncio.Lock()
        self.plan_lock = asyncio.Lock()

    def read_seat(self, seat):
        data, modified = read_json(self.directory / f"{seat}.json")
        if (abs(time.time() - modified) * 1000 >= SNAPSHOT_LIFETIME_MS or data.get("seat") != seat
                or not isinstance(data.get("run_id"), str) or not data["run_id"]
                or not isinstance(data.get("in_battle"), bool)):
            return {}, None
        for name in ("events", "actions", "messages", "recent_emotes"):
            entries = data.get(name, [])
            if not isinstance(entries, list) or not all(isinstance(entry, dict) for entry in entries):
                return {}, None
        if not all(type(event.get("seq")) is int for event in data.get("events", [])):
            return {}, None
        if seat == self.seat and "card_reward" in data:
            reward = data["card_reward"]
            if (not isinstance(reward, dict) or type(reward.get("reserve_count")) is not int
                    or type(reward.get("reserve_max")) is not int or not isinstance(reward.get("candidates"), list)
                    or not all(isinstance(card, dict) and isinstance(card.get("instance_id"), str)
                               and card["instance_id"] for card in reward["candidates"])):
                return {}, None
        return data, int(modified * 1000)

    def refresh(self):
        host, host_time = self.read_seat("host")
        companion, companion_time = self.read_seat("companion")
        local, peer = (host, companion) if self.seat == "host" else (companion, host)
        authorized = local.get("manual") is False and (self.seat != "host" or local.get("debug_control") is True)
        # An unreadable file is not a release. Only a fresh local snapshot can
        # revoke this client's lease. Without a fresh pair it expires naturally.
        self.released = bool(local) and (
            local.get("connected") is not True or not authorized or local.get("owner") != self.client_id
        )
        # Missing data cannot establish loss of ownership. An explicit disconnect
        # or local takeover is conclusive even when the other file is unavailable.
        unavailable = not (host and companion) and not self.released and peer.get("connected") is not False
        if local.get("connected") is not True or (peer and (
                peer.get("run_id") != local.get("run_id") or peer.get("session_id") != local.get("session_id"))):
            local = {}
        paired = bool(local) and peer.get("connected") is True
        if paired:
            session = local.get("session_id")
            if session != self.session:
                self.last_frame = None
                self.session = session
                self.stopped = False
                self.quit_file = None
                if isinstance(session, str) and re.fullmatch(r"[0-9a-fA-F]{32}", session):
                    self.quit_file = self.directory / f"host-{session}.quit"
            # Use the older publisher's deadline, never the time of a failed read.
            self.pair_expires_ms = min(host_time, companion_time) + SNAPSHOT_LIFETIME_MS
        elif self.pair_expires_ms is not None and (
                host.get("connected") is False or companion.get("connected") is False):
            self.pair_expires_ms = 0
        if self.quit_file and self.quit_file.exists():
            self.stopped = True
        disconnected = self.stopped or (
            not paired and self.pair_expires_ms is not None and time.time() * 1000 >= self.pair_expires_ms
        )
        if disconnected:
            local = {}
            paired = False
            if self.stopped:
                self.released = True
        run = local.get("run_id")
        battle = local.get("battle_id")
        if self.released or disconnected or (run and run != self.run):
            self.last_frame = None
        if run and run != self.run:
            self.spent.clear()
            self.pending = None
            self.last_message = self.last_emote = None
            self.run = run
        if run != self.state.get("run_id") or battle != self.state.get("battle_id"):
            self.history.clear()

        synced = paired and local["in_battle"] == peer["in_battle"] and peer.get("battle_id") == battle
        claimed = authorized and local.get("owner") == self.client_id
        state = {key: local[key] for key in (
            "run_id", "adventure_id", "resumed_battles", "battle_id", "battle_number",
            "phase", "in_battle", "round", "stage", "mode", "floor",
            "difficulty", "modifiers", "enabled_packs", "enemies", "shop", "rewards", "warehouse", "private_storage",
            "manual", "animating", "selection", "selection_cards", "allies", "dialogue", "options", "confirmation",
            "lobby", "companion_ready", "waiting_for_team", "battle_outcome", "outcome", "settlement_ready", "recent_emotes",
        ) if key in local}
        # On resume the peer reports level 0 until the first RpcNextMap.
        # Only the host loads the run's saved map position.
        if synced and "floor" in host:
            state["floor"] = host["floor"]
        state.update(seat=self.seat, connected=paired, synced=synced, seat_claimed=claimed,
                     host_status=host.get("status"), companion_status=companion.get("status"),
                     room_open=host.get("room_open"), seat_available=paired and authorized and not local.get("owner"),
                     decision_id=None, actions=[])
        if disconnected:
            state["reason"] = "disconnected"
        elif unavailable:
            state["snapshot_status"] = "unavailable"
            if not local:
                state["seat_claimed"] = None
        player = local.get("player")
        if self.seat == "host":
            state["debug_control"] = local.get("debug_control") is True
            if not state["debug_control"]:
                player = teammate(player)
                for field in ("selection", "selection_cards", "shop", "rewards", "private_storage", "options",
                              "dialogue", "confirmation", "enabled_packs"):
                    state.pop(field, None)
        if state.get("debug_control") is not False and not state.get("in_battle"):
            for field, phase in PRIVATE_PANELS.items():
                if field == "card_reward" and state.get("animating"):
                    continue
                if state.get("phase") == phase and field in local:
                    state[field] = local[field]
        for key in ("after_blessing_cards", "after_card_reward_cards"):
            if key in state:
                state[key] = [dict(card, ref=f"reward_card{i}") for i, card in enumerate(state[key], 1)]
        state[self.seat] = player
        state[self.other] = teammate(peer.get("player")) if synced else None
        buttons = local.get("emotes")
        state["emotes"] = available_emotes(buttons) if paired and claimed and isinstance(buttons, list) else {}
        if synced and battle and host.get("restart_requested") is True:
            state["restart_requested"] = True
        self.host_updated_ms = host_time if state["host"] is not None else None
        self.companion_updated_ms = companion_time if state["companion"] is not None else None
        self.messages = host.get("messages", []) if synced and not local["in_battle"] else None
        if self.messages is not None:
            # The host can type while the debug model controls that same seat.
            state["messages"] = [m for m in self.messages if m.get("source") == self.other or m.get("manual_input")]

        # Each file carries the complete battle log. Preserve first-seen order across polls.
        for source in ((host, companion) if synced else (local,)):
            for event in source.get("events", []):
                self.history.setdefault((source["seat"], event["seq"]), event)
        # Apply permissions at read time, including after a debug host returns control.
        self.private_seat = None if state.get("debug_control") is False else self.seat
        recent = list(self.history.items())[-6:] if local.get("in_battle") else []
        state["recent_events"] = [visible_event(e, side, self.private_seat) for (side, _), e in recent]
        decision = local.get("decision_id")
        # An event can move one seat into battle setup before the other seat
        # closes its dialogue. Keep local decisions independent of shared views.
        if paired and claimed and isinstance(decision, str) and decision and decision not in self.spent:
            state["decision_id"] = decision
            if self.window_key != (run, decision):
                self.window_key = (run, decision)
                self.window_number = secrets.randbelow(10**12)
            state["actions"] = [
                entry for entry in local.get("actions", [])
                if entry.get("kind") in self.allowed
                and (entry["kind"] in BATTLE_ACTIONS) == local["in_battle"]
                and reward_available(state, entry)
                and private_storage_available(state, entry)
                and (entry["kind"] != "deselect_card" or (
                    local.get("selection") in ("Deck", "Retain", "Throw", "Burn", "CardToAction")
                    and entry.get("selection_type") == local["selection"]
                    and isinstance(entry.get("instance_id"), str) and entry["instance_id"]
                    and (local["selection"] != "Deck" or (
                        isinstance(entry.get("card_id"), str) and entry["card_id"]
                    ))
                ))
                and (entry["kind"] not in REMOVAL_PHASES or (
                    local.get("phase") in REMOVAL_PHASES[entry["kind"]]
                    and isinstance(entry.get("instance_id"), str) and entry["instance_id"]
                    and type(entry.get("price")) is int and entry["price"] >= 0
                ))
                and (entry["kind"] != "consent_restart" or (
                    synced and battle and host.get("restart_requested") is True
                ))
            ]
        # Cards are enabled one at a time when drawing. The original deck
        # selector is independent of the hand and can already accept input.
        state["decision_ready"] = bool(state["actions"]) and (
            not state["in_battle"] or state.get("selection") == "Deck"
            or (state[self.seat] or {}).get("hand_ready") is not False
        )
        if state != self.state:
            # The top bar stays usable while the host shops or fills the map.
            # Keep its offers legal without treating them as a reason to wake.
            if not state["decision_ready"] or (
                    state.get("phase") in ("map", "adventure") and all(map(passive_map_action, state["actions"]))):
                self.decision_revision = 0
            # A native window can keep its ID while targets change or a hand finishes drawing.
            elif (not self.decision_revision or state["decision_id"] != self.state["decision_id"]
                  or state["actions"] != self.state["actions"]
                  or (state["in_battle"] and self.state.get("animating") and not state.get("animating"))):
                self.decision_revision = self.revision + 1
            # A temporarily absent snapshot must not make an old greeting look new.
            if state.get("messages") and state["messages"][-1] != self.last_message:
                self.last_message = state["messages"][-1]
                self.social_revision = self.revision + 1
            incoming = next((e for e in reversed(state.get("recent_emotes", []))
                             if e.get("source") == self.other), None)
            if incoming and incoming != self.last_emote:
                self.last_emote = incoming
                self.social_revision = self.revision + 1
            self.state = state
            self.revision += 1

    def _decision_ref(self):
        return decision_ref(self.state["decision_id"], self.window_number)

    def view(self, *, raw=False):
        self.refresh()
        result = self._snapshot(full_chat=True)
        if raw and self.state["seat_claimed"] and self.state["connected"]:
            player = self.state[self.seat] or {}
            actions = [summarize_private_stock(action) for action in self.state["actions"]]
            result["raw"] = dict(actions=actions, hand=player.get("hand"), skills=player.get("skills"))
            for key in ("run_id", "adventure_id", "battle_id", "decision_id", "selection_cards"):
                if key in self.state:
                    result["raw"][key] = self.state[key]
        return result

    def _snapshot(self, *, full_chat=False, **result):
        # Keep full builds for explicit lookup, not every draw and action receipt.
        snapshot = self.state | result
        snapshot["decision_id"] = self._decision_ref()
        if self.state.get("snapshot_status") != "unavailable":
            if self.released:
                self.pending = None
            elif self.pending and self.state["seat_claimed"]:
                start, before, receipt = self.pending
                self._verify(start, before, receipt)
                snapshot["verification"] = receipt.copy()
                if receipt["status"] == "unconfirmed":
                    snapshot["next"] = "verify"
                else:
                    self.pending = None
            if self.observed_run and self.state.get("run_id") and self.state["run_id"] != self.observed_run:
                snapshot["next"] = "stop"
                snapshot["reason"] = "run_changed"
        if self.state[self.seat] is not None:
            player = self.state[self.seat].copy()
            player.pop("starting_build", None)
            build = player.pop("current_build", None)
            if build and build.get("relics"):
                player["equipped_relics"] = build["relics"]
            snapshot.pop("enabled_packs", None)
            snapshot[self.seat] = player
        ids = (key for key in knowledge.snapshot_ids(snapshot) if isinstance(key, str))
        refs = knowledge.get_definitions(self.index, ids)
        snapshot.update(revision=self.revision, host_updated_ms=self.host_updated_ms,
                        companion_updated_ms=self.companion_updated_ms, **refs)
        # Explicit reads restore the conversation. Routine turns only need incoming or manual messages.
        if full_chat and self.messages is not None:
            snapshot["messages"] = self.messages
        snapshot = compact_snapshot(snapshot)
        # Only a returned decision view establishes which run the caller has read.
        if self.state.get("snapshot_status") != "unavailable":
            self.observed_run = self.state.get("run_id")
        if snapshot.get("decision_id"):
            self.last_decision = (snapshot["decision_id"], self.state.get("phase"))
        return snapshot

    def get_build(self, *, details=False):
        self.refresh()
        player = self.state[self.seat] or {}
        build = dict(run_id=self.state.get("run_id"), seat=self.seat,
                     current_build=player.get("current_build"), starting_build=player.get("starting_build"),
                     enabled_packs=self.state.get("enabled_packs"))
        if "stats" in player:
            build["stats"] = player["stats"]
        return build if details else compact_build(build, self.index)

    def lookup_private_storage(self, query, offset, *, details):
        self.refresh()
        if self.state["seat_claimed"] and self.state["decision_ready"] and not self.pending:
            for action in action_refs(self.state["actions"]).values():
                if is_private_stock(action):
                    _, kind = PRIVATE_STOCK[action["kind"]]
                    return knowledge.lookup_private_stock(self.index, action["targets"], kind, query, offset, details=details)
        return {"total": 0, "results": []}

    async def get_screenshot(self):
        if self.seat != "companion":
            return dict(status="rejected", reason="companion_only")
        if self.screenshot_lock.locked():
            return dict(status="rejected", reason="screenshot_pending")
        async with self.screenshot_lock:
            self.refresh()
            return await self._request("get_screenshot", None)

    async def _read_screenshot(self, command, inbox):
        # Keep the original action receipt intact, especially during verify.
        request_id = command["request_id"]
        response = self.directory / f"screenshot-{request_id}.json"
        session = self.session
        try:
            while time.time() * 1000 < command["expires_ms"]:
                image, _ = read_json(response)
                if not image:
                    await asyncio.sleep(0.025)
                    continue
                self.refresh()
                if (not self.state["connected"] or not self.state["seat_claimed"] or session != self.session
                        or self.state.get("run_id") != command["run_id"] or self.client_id != command["client_id"]
                        or image.get("request_id") != request_id):
                    return dict(status="stale")
                jpeg = image.get("jpeg")
                if (image.get("status") != "ok" or not isinstance(jpeg, str)
                        or any(type(image.get(k)) is not int or not 0 < image[k] <= 1600 for k in ("width", "height"))):
                    return dict(status="unavailable")
                try:
                    data = base64.b64decode(jpeg, validate=True)
                except ValueError:
                    return dict(status="unavailable")
                if not data.startswith(b"\xff\xd8\xff") or not data.endswith(b"\xff\xd9"):
                    return dict(status="unavailable")
                return dict(status="ok", width=image["width"], height=image["height"], jpeg=jpeg)
            return dict(status="unavailable", reason="screenshot_timeout")
        finally:
            try:
                response.unlink(missing_ok=True)
                if read_json(inbox)[0].get("request_id") == request_id:
                    inbox.unlink(missing_ok=True)
            except OSError as error:
                logging.warning("Cannot remove temporary screenshot files: %s", error)

    async def inspect_game(self, kind):
        # Read the original panels only on demand, without spending a decision.
        if self.busy.locked():
            return dict(status="rejected", reason="command_pending")
        async with self.busy:
            self.refresh()
            start = self.state
            if kind == "get_piles" and not start.get("in_battle"):
                return dict(status="unavailable")
            result = await self._request(kind, None)
            if result["status"] != "ok":
                return result
            self.refresh()
            if not self.state["seat_claimed"] or not self.state["connected"] or any(
                    start.get(key) != self.state.get(key) for key in ("run_id", "battle_id", "in_battle")):
                return dict(status="stale")
            if kind == "get_teammates":
                result["teammates"] = [{k: player[k] for k in PROFILE_FIELDS if k in player}
                                       for player in result["teammates"]]
            return result | knowledge.get_definitions(self.index, knowledge.snapshot_ids(result))

    def _wake_for_decision(self, run, after_revision):
        state = self.state
        return (self.decision_revision > after_revision or self.social_revision > after_revision
                or not state["connected"] or not state["seat_claimed"]
                or state.get("run_id") != run or state.get("restart_requested"))

    async def wait(self, after_revision, timeout_seconds, until_decision=False):
        deadline = time.monotonic() + timeout_seconds
        run = self.observed_run
        while True:
            self.refresh()
            changed = self.revision != after_revision
            if self.state.get("reason") == "disconnected":
                return self._snapshot(timed_out=False)
            if (changed and self.state.get("snapshot_status") != "unavailable"
                    and (not until_decision or self._wake_for_decision(run, after_revision))):
                return self._snapshot(timed_out=False)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return self._snapshot(timed_out=True)
            await asyncio.sleep(min(0.04, remaining))

    def get_history(self, round=None, battle_number=None, *, details=False, source=None, seq=None):
        history = self._history(round, battle_number)
        if source is not None or seq is not None:
            history["events"] = [e for e in history["events"] if (source is None or e["source"] == source)
                                 and (seq is None or e["seq"] == seq)]
            return history
        if details:
            return history
        if "status" in history:
            return dict(status=history["status"], events=[])
        return compact_history(history, self.index)

    def _history(self, round, battle_number):
        self.refresh()
        run = self.state.get("run_id")
        current = self.state.get("battle_number", 0)
        if battle_number is None or battle_number == current:
            return {"run_id": run, "battle_id": self.state.get("battle_id"), "battle_number": current,
                    "events": [visible_event(e, side, self.private_seat) for (side, _), e in self.history.items()
                               if round is None or e.get("round") == round]}

        # Never let the model supply a filename or select a different run.
        if not run or not 1 <= battle_number < current:
            return {"run_id": run, "status": "unavailable", "events": []}
        adventure = self.state.get("adventure_id", run)
        battle = f"{adventure}-{battle_number}"
        events, missing = [], []
        for side in ("host", "companion"):
            data, _ = read_json(self.directory / f"battle-{battle_number}-{side}.json")
            if (data.get("adventure_id", data.get("run_id")) != adventure
                    or data.get("battle_id") != battle or data.get("seat") != side
                    or not isinstance(data.get("events"), list) or not all(isinstance(e, dict) for e in data["events"])):
                missing.append(side)
                continue
            events.extend(visible_event(e, side, self.private_seat) for e in data["events"]
                          if round is None or e.get("round") == round)
        return {"run_id": run, "battle_id": battle, "battle_number": battle_number,
                "events": events, "missing_seats": missing}

    def clear_heartbeat(self):
        heartbeat, _ = read_json(self.heartbeat)
        if heartbeat.get("client_id") == self.client_id:
            try:
                self.heartbeat.unlink(missing_ok=True)
            except PermissionError as error:
                logging.warning("Cannot remove heartbeat, letting it expire: %s", error)
        self.next_heartbeat = 0

    async def observe(self):
        while True:
            self.refresh()
            if self.state["seat_claimed"] and self.state["connected"]:
                if time.monotonic() >= self.next_heartbeat:
                    try:
                        publish(self.heartbeat, {"client_id": self.client_id, "run_id": self.state["run_id"]},
                                replace=True)
                    except (FileNotFoundError, PermissionError) as error:
                        logging.warning("Cannot renew seat lease: %s", error)
                    self.next_heartbeat = time.monotonic() + 1
            elif self.next_heartbeat and (self.released or self.state.get("reason") == "disconnected"):
                self.clear_heartbeat()
            await asyncio.sleep(0.1)

    async def request(self, kind, **params):
        if kind in SOCIAL_REQUESTS:
            self.refresh()
            receipt = await self._request(kind, None, **params)
            self.refresh()
            # A concurrent action or message can change the window while we queue.
            # Leave the caller's last observed run and wait revision untouched.
            same_run = self.observed_run == self.state.get("run_id")
            receipt.update(seat=self.seat, connected=self.state["connected"], seat_claimed=self.state["seat_claimed"],
                           decision_id=self._decision_ref() if same_run else None)
            if "snapshot_status" in self.state:
                receipt["snapshot_status"] = self.state["snapshot_status"]
            return receipt
        if self.busy.locked():
            self.refresh()
            return self._snapshot(status="rejected", reason="command_pending")
        async with self.busy:
            self.refresh()
            receipt = await self._request(kind, None, **params)
            self.refresh()
            return self._snapshot(**receipt)

    async def _followup(self, start, kind, wait_ms):
        # Observe outside the writer lock. A released seat or a new choice
        # interrupts waiting, but a drawing hand is not a new choice yet.
        return_on_own_finish = kind == "end_turn" and wait_ms is None
        if wait_ms is None:
            if kind in ("end_turn", "map_ready"):
                wait_ms = 10000
            elif kind == "choose_reward":
                wait_ms = REWARD_SECONDS * 1000
            else:
                wait_ms = NEXT_CARD_SECONDS * 1000 if kind in FOLLOWUP_ACTIONS else 0
        if not wait_ms:
            return {}
        begin = time.perf_counter()
        deadline = begin + wait_ms / 1000
        while True:
            state = self.state
            settling = False
            if state.get("snapshot_status") != "unavailable":
                if (not state["connected"] or not state["seat_claimed"] or state.get("run_id") != start["run_id"]
                        or state.get("restart_requested")):
                    break
                if state.get("selection") and state["decision_ready"]:
                    break
                if start.get("in_battle"):
                    if not state.get("in_battle") or state.get("battle_id") != start.get("battle_id"):
                        break
                    player = state[self.seat] or {}
                    if self._card_player_stop() in ("health_critical", "resurrecting"):
                        break
                    # The button can open a forced discard before CmdAnnounceDone.
                    # Once our seat has finished, don't wait on teammates by default.
                    if (return_on_own_finish and state.get("stage") == "player"
                            and player.get("ended") and not state.get("selection")):
                        break
                    if kind != "end_turn" and (player.get("ended") or state.get("stage") != "player"
                                               or state.get("round") != start.get("round")):
                        break
                if state["decision_ready"]:
                    settling = (kind in PLAYS and state.get("animating") is True
                                and not any(a["kind"] == "play_card" for a in state["actions"]))
                    if not settling and (kind != "end_turn" or state.get("round") != start.get("round")):
                        break
            remaining = deadline - time.perf_counter()
            if remaining <= 0:
                break
            await asyncio.sleep(min(0.02, remaining))
            self.refresh()
        result = dict(followup_ms=round((time.perf_counter() - begin) * 1000, 2))
        if settling:
            result.update(settling=True, next="wait")
        return result

    def _card_player_stop(self):
        if self.state.get("selection"):
            return "selection_required"
        player = self.state[self.seat] or {}
        if any(type(player.get(key)) is int and player[key] <= 0 for key in ("hp", "max_hp")):
            return "health_critical"
        if player.get("resurrecting") is True:
            return "resurrecting"
        if (player.get("ended") or player.get("action_ready") is False
                or player.get("status") not in (None, "Default")):
            return "action_unavailable"
        return None

    def _card_sequence_stop(self, start):
        state = self.state
        if state.get("snapshot_status") == "unavailable":
            return "snapshot_unavailable"
        if (not state["seat_claimed"] or not state["synced"] or not state.get("in_battle")
                or state.get("stage") != "player" or state.get("restart_requested")
                or type(state.get("round")) is not int or state["round"] <= 0
                or not isinstance(state.get("battle_id"), str) or not state["battle_id"]
                or any(state.get(key) != start.get(key) for key in ("run_id", "battle_id", "round"))):
            return "battle_interrupted"
        return self._card_player_stop()

    def _local_event_seq(self):
        return max((seq for seat, seq in self.history if seat == self.seat), default=0)

    def _observe_card(self, start, before, instance_id, receipt):
        # Sequence numbers are local to the publishing seat and battle.
        events = []
        if start.get("battle_id") and all(self.state.get(key) == start.get(key) for key in ("run_id", "battle_id")):
            events = [e for (seat, seq), e in self.history.items() if seat == self.seat and seq > before]
        submissions = [e for e in events if e.get("event") == "submitted"]
        matches = [e for e in submissions if e.get("kind") == receipt["kind"] and e.get("instance_id") == instance_id
                   and e.get("round") == start.get("round") and e.get("request_id") == receipt["request_id"]
                   and ("targets" not in e or e["targets"] == [receipt.get("target_id")])]
        submission = matches[0] if len(matches) == 1 else None
        if submission:
            receipt["submission_seq"] = submission["seq"]
            observation = next((e for e in events if e.get("event") == "observed" and e.get("kind") == receipt["kind"]
                                and e.get("instance_id") == instance_id and e.get("submission_seq") == submission["seq"]
                                and e.get("round") == start.get("round") and e["seq"] > submission["seq"]), None)
            if observation:
                if receipt["status"] == "unconfirmed":
                    receipt.update(status="submitted", reason=None, receipt_source="battle_history")
                receipt.update(effect_status="observed", observation_seq=observation["seq"])
        receipt.setdefault("effect_status", "unknown")
        return events, bool(submissions) and (len(submissions) != 1 or submission is None)

    async def _wait_next_card(self, start, before, receipt, next_play, original):
        # Only the local ActionAfter paired to this particular play opens the
        # next step. A teammate's events and an older draw of the card cannot.
        deadline = time.monotonic() + NEXT_CARD_SECONDS
        while True:
            events, unexpected = self._observe_card(start, before, receipt["instance_id"], receipt)
            reason = self._card_sequence_stop(start)
            if reason:
                return reason
            interruption = next((e.get("reason") for e in events if e.get("event") == "health_interrupted"
                                 and e.get("reason") in ("health_critical", "resurrecting")), None)
            if interruption:
                return interruption
            if unexpected:
                return "unexpected_submission"
            state = self.state
            player = state[self.seat] or {}
            actions = state["actions"]
            settling = False
            if next_play["kind"] == "end_turn":
                # A passive draw or refund can reopen a choice after ActionAfter.
                if state["decision_ready"] and actions != [original]:
                    return "other_actions_available"
                pending = player.get("pending_cards")
                settling = state.get("animating") is not False or type(pending) is not int or pending != 0
            if (state["decision_id"] and player.get("hand_ready") is True and not settling
                    and receipt["effect_status"] == "observed"):
                if check_action(actions, next_play):
                    return "action_not_offered"
                current = find_action(actions, next_play)
                if any(original.get(k) != current.get(k) for k in (original.keys() | current.keys()) - {"targets"}):
                    return "card_changed"
                # DrawEffect enables each new card separately, replacing the
                # decision each time. Other battle animations need not finish.
                return None
            if time.monotonic() >= deadline:
                return "turn_not_settled" if settling else "next_card_timeout"
            await asyncio.sleep(0.012)
            self.refresh()

    def _verify(self, start, before, receipt):
        if receipt["status"] == "unconfirmed":
            ack, _ = read_json(self.response)
            if ack.get("request_id") == receipt["request_id"] and ack.get("status") in ("stale", "rejected", "submitted"):
                receipt.update(status=ack["status"], reason=ack.get("reason"), receipt_source="late_ack")
        if receipt["kind"] in PLAYS and receipt["status"] in ("submitted", "unconfirmed"):
            self._observe_card(start, before, receipt["instance_id"], receipt)

    async def _wait_adventure(self, start, prior, previous, action, remaining):
        timeout = REWARD_SECONDS if previous["kind"] == "choose_reward" else NEXT_CARD_SECONDS
        deadline = time.monotonic() + timeout
        kind = action["kind"]
        offer = remaining[0]
        phase = {"map_ready": "map", "acknowledge_item": "item", "choose_reward": "rewards",
                 "finish_rewards": "rewards", "eat_food": "rest"}.get(kind, "deck")
        while True:
            state = self.state
            if state.get("snapshot_status") == "unavailable":
                return "snapshot_unavailable"
            if (not state["seat_claimed"] or not state["connected"] or state.get("in_battle")
                    or any(state.get(k) != start.get(k) for k in ("run_id", "battle_id", "floor", "adventure_id"))):
                return "adventure_interrupted"
            if state["decision_ready"] and not state.get("animating"):
                if previous["kind"] in ADVENTURE_EFFECTS:
                    previous.update(adventure_evidence(prior, state, previous))
                    if previous["effect_status"] != "observed":
                        return "effect_unknown"
                actions = state["actions"]
                if state["phase"] != phase or check_action(actions, action):
                    return "action_not_offered"
                current = find_action(actions, action)
                if kind == "eat_food":
                    stable = (offer.keys() | current.keys()) - {"hp_gain", "revives"}
                    if (any(current.get(k) != offer.get(k) for k in stable)
                            or type(current.get("hp_gain")) is not int or current.get("revives")):
                        return "offer_changed"
                elif kind == "decompose_card":
                    if current != offer or not decompositions_fit(state, remaining):
                        return "offer_changed"
                elif any(current.get(k) != v for k, v in offer.items()):
                    return "offer_changed"
                if kind == "finish_rewards" and len(actions) != 1:
                    return "rewards_remaining"
                if kind == "acknowledge_item":
                    name = self.index.get(previous["received"].get("definition_id"), {}).get("name")
                    if len(actions) != 1 or not name or current.get("text", "").partition("\n")[0].strip() != name:
                        return "unexpected_item"
                if kind == "move_card":
                    player = state[self.seat]
                    zone = current["destination"]
                    if player[zone + "_count"] >= player[zone + "_max"]:
                        return "capacity_changed"
                return None
            if time.monotonic() >= deadline:
                return "next_action_timeout"
            await asyncio.sleep(0.02)
            self.refresh()

    async def _end_emote(self, start, choice):
        # Bind to the button in the original decision, then recheck after the turn acknowledgement.
        current = self.state
        button = emote_id(start["emotes"], **choice)
        if (button is None or not current.get("in_battle") or start.get("round") is None
                or any(start.get(k) != current.get(k) for k in ("run_id", "battle_id", "round"))
                or current["emotes"].get(button) != start["emotes"][button]):
            return "skipped"
        result = await self._request("send_emote", None, instance_id=button, round=start["round"])
        return result["status"]

    async def act(self, decision_id, steps, wait_ms=None, *, end_emote=None):
        receipts = []

        def failed(status, reason, **extra):
            return self._snapshot(status=status, reason=reason, receipts=receipts,
                                  submitted_count=0, observed_count=0, **extra)

        self.refresh()
        if self.plan_lock.locked() or self.busy.locked():
            return failed("rejected", "command_pending")
        async with self.plan_lock:
            start = self.state
            if start.get("snapshot_status") == "unavailable":
                return failed("rejected", "snapshot_unavailable")
            if not start["seat_claimed"]:
                return failed("rejected", "seat_not_claimed")
            if not decision_id or self._decision_ref() != decision_id:
                extra = {}
                if (self.last_decision and self.last_decision[0] == decision_id and start.get("phase")
                        and start["phase"] != self.last_decision[1]):
                    extra["previous_phase"] = self.last_decision[1]
                return failed("stale", "decision_closed", **extra)
            if self.pending:
                return failed("rejected", "verification_required")
            if not start["decision_ready"]:
                return failed("rejected", "decision_not_ready")
            plan, offers, failure = resolve_plan(start, steps)
            if failure:
                return failed(failure, "action_not_offered")

            def identify(i):
                action = plan[i]
                info = dict(action, ref=steps[i]["ref"], step=i + 1)
                if action["kind"] in PLAYS:
                    key = "hand" if action["kind"] == "play_card" else "skills"
                    names = [row.get("name") for row in (start[self.seat].get(key) or [])
                             if row.get("instance_id") == action["instance_id"]]
                    if len(names) == 1 and names[0]:
                        info["name"] = names[0]
                return info

            if start.get("in_battle") and len(plan) > 1:
                reason = self._card_sequence_stop(start)
                if reason:
                    return failed("rejected", reason)
            reason = None
            for i, action in enumerate(plan):
                prior = self.state
                kind = action["kind"]
                before = self._local_event_seq() if kind in PLAYS else 0
                if self.busy.locked():
                    reason = "command_pending"
                    break
                async with self.busy:
                    response = await self._request(decision_id=prior["decision_id"], **action)
                self.refresh()
                if "request_id" not in response:
                    if not receipts:
                        return failed(response["status"], response["reason"])
                    reason = response["reason"]
                    break
                receipt = identify(i) | response
                receipts.append(receipt)
                self._verify(prior, before, receipt)
                if receipt["status"] != "submitted":
                    reason = receipt.get("reason") or receipt["status"]
                    if receipt["status"] == "unconfirmed":
                        self.pending = prior, before, receipt
                    break
                if kind == "end_turn" and end_emote is not None:
                    receipt["end_emote"] = await self._end_emote(start, end_emote)
                if i + 1 == len(plan):
                    break
                if kind in PLAYS:
                    reason = await self._wait_next_card(prior, before, receipt, plan[i + 1], offers[i + 1])
                else:
                    reason = await self._wait_adventure(start, prior, receipt, plan[i + 1], offers[i + 1:])
                if reason:
                    break

        # Do not repeat a rejected step. Only wait for the next usable frame.
        followup = {}
        if reason == "turn_not_settled":
            followup.update(settling=True, next="wait")
        elif not reason or reason == "selection_required" or receipts[-1]["status"] in ("stale", "rejected"):
            # A rejected finish leaves this round open. Only a preceding play
            # needs time to settle when the caller did not request a wait.
            followup_kind = kind
            if reason and kind == "end_turn":
                followup_kind = receipts[-2]["kind"] if len(receipts) > 1 else None
            followup = await self._followup(prior, followup_kind, wait_ms)
        if len(receipts) == i + 1 and kind in PLAYS and receipt["status"] == "submitted":
            self._observe_card(prior, before, receipt["instance_id"], receipt)
            if not reason and self.state.get("selection"):
                reason = "selection_required"
        if (len(receipts) == i + 1 and receipt["status"] == "submitted"
                and (kind in ADVENTURE_EFFECTS or is_private_stock(action)) and "effect_status" not in receipt):
            receipt.update(adventure_evidence(prior, self.state, action))
        submitted = sum(r["status"] == "submitted" for r in receipts)
        status = "submitted" if submitted == len(plan) else "partial" if submitted else receipts[-1]["status"]
        if status != "submitted":
            followup.update(stopped_at=submitted + 1,
                            not_attempted=[identify(i) for i in range(len(receipts), len(plan))])
        return self._snapshot(status=status, reason=reason, receipts=receipts, submitted_count=submitted,
                              observed_count=sum(r.get("effect_status") == "observed" for r in receipts), **followup)

    async def _request(self, kind, decision_id, **params):
        state = self.state
        if state.get("snapshot_status") == "unavailable":
            return dict(status="rejected", reason="snapshot_unavailable")
        if self.seat == "host" and not state["debug_control"]:
            return dict(status="rejected", reason="host_debug_disabled")
        if not state["connected"] and kind != "release_seat":
            return dict(status="rejected", reason="seats_not_synced")
        if not state.get("run_id") or self.observed_run != state["run_id"]:
            return dict(status="stale", reason="read_current_run")
        if kind == "claim_seat":
            if not state["seat_available"]:
                return dict(status="rejected", reason="seat_unavailable")
        elif not state["seat_claimed"]:
            return dict(status="rejected", reason="seat_not_claimed")
        elif kind == "send_emote":
            button = emote_id(state["emotes"], name=params.pop("name", None), instance_id=params.get("instance_id"))
            if button is None:
                return dict(status="stale", reason="emote_unavailable")
            params["instance_id"] = button
        elif kind == "send_message":
            text = params["text"]
            if state["in_battle"] or not state["synced"]:
                return dict(status="rejected", reason="battle")
            if not text.strip() or not text.isprintable() or len(text.encode("utf-16-le")) > 480:
                return dict(status="rejected", reason="invalid_text")
        elif kind not in ("release_seat", "get_screenshot") and kind not in INSPECTIONS:
            if not decision_id or decision_id != state["decision_id"]:
                return dict(status="stale", reason="decision_closed")
            failure = check_action(state["actions"], dict(kind=kind, **params))
            if failure:
                return dict(status=failure, reason="action_not_offered")
            if kind in PLAYS and (reason := self._card_player_stop()):
                return dict(status="rejected", reason=reason)

        request_id = uuid4().hex
        command = dict(request_id=request_id, client_id=self.client_id, run_id=state["run_id"],
                       kind=kind, decision_id=decision_id, expires_ms=int((time.time() + ACK_SECONDS) * 1000),
                       **params)
        # Side channels never own a decision or touch the action receipt.
        social = kind in SOCIAL_REQUESTS
        try:
            if social or kind == "get_screenshot":
                command.update(battle_number=state.get("battle_number", 0), in_battle=state["in_battle"])
                inbox = self.command.with_suffix(f".{kind}.json")
                written = await asyncio.to_thread(publish, inbox, command, replace=False)
            else:
                written = publish(self.command, command, replace=False)
            if not written:
                return dict(status="rejected", reason="command_io_error")
        except FileExistsError:
            return dict(status="rejected", reason=f"{kind}_pending" if social else "command_pending")
        except (FileNotFoundError, PermissionError) as error:
            logging.warning("Cannot create command link: %s", error)
            return dict(status="rejected", reason="command_io_error")
        except OSError as error:
            logging.warning("Command publication interrupted: %s", error)
            if decision_id:
                self.spent.add(decision_id)
            return dict(request_id=request_id, status="unconfirmed", reason="command_io_error")
        if social:
            return dict(status="queued")
        if kind == "get_screenshot":
            return await self._read_screenshot(command, inbox)
        if decision_id:
            self.spent.add(decision_id)
        published = time.perf_counter()
        deadline = published + ACK_SECONDS
        while time.perf_counter() < deadline:
            ack, _ = read_json(self.response)
            if kind in INSPECTIONS and ack.get("request_id") == request_id:
                if ack.get("status") == "unavailable":
                    return dict(status="unavailable")
                if ack.get("status") == "ok":
                    field = INSPECTIONS[kind]
                    return {"status": "ok", field: ack[field]}
            if ack.get("request_id") == request_id and ack.get("status") in (
                    "ok", "submitted", "stale", "rejected", "unconfirmed"):
                if kind == "release_seat" and ack.get("status") == "ok":
                    self.clear_heartbeat()
                return dict(request_id=request_id, status=ack["status"], reason=ack.get("reason"),
                            ack_ms=round((time.perf_counter() - published) * 1000, 2))
            await asyncio.sleep(0.006 if time.perf_counter() - published < 0.15 else 0.04)
        return dict(request_id=request_id, status="unconfirmed", reason="ack_timeout")
