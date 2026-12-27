"""Join the local snapshots and submit commands only to the seat bound at startup."""

import asyncio
import json
import logging
import os
from pathlib import Path
import time
from typing import Literal, get_args
from uuid import uuid4

from companion_compact import compact_snapshot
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
CompanionOnlyKind = Literal["consent_restart"]
BATTLE_ACTIONS = {"play_card", "overclock", "use_skill", "choose_cards", "deselect_card", "end_turn", "consent_restart"}
REMOVAL_PHASES = {
    "sell_card": {"shop", "deck"},
    "sell_relic": {"map", "shop", "relics"},
    "decompose_card": {"deck"},
}
ACK_SECONDS = 3
NEXT_CARD_SECONDS = 2
FOLLOWUP_ACTIONS = {"play_card", "use_skill", "choose_cards", "overclock",
                    "open_deck", "close_deck", "move_card", "decompose_card", "choose_enchant_card"}
SOCIAL_REQUESTS = {"send_message", "send_emote"}
INSPECTIONS = {"get_piles": "piles", "get_teammates": "teammates"}
PRIVATE_PANELS = {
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
    return next((a for a in actions if a["kind"] == action["kind"]
                 and a.get("instance_id") == action.get("instance_id")), None)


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
        self.run = None
        self.observed_run = None
        self.social_revision = 0
        self.last_message = self.last_emote = None
        self.last_decision = None
        self.busy = asyncio.Lock()

    def read_seat(self, seat):
        data, modified = read_json(self.directory / f"{seat}.json")
        if (abs(time.time() - modified) > 5 or data.get("seat") != seat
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
        run = local.get("run_id")
        battle = local.get("battle_id")
        if run and run != self.run:
            self.spent.clear()
            self.last_message = self.last_emote = None
            self.run = run
        if run != self.state.get("run_id") or battle != self.state.get("battle_id"):
            self.history.clear()

        paired = bool(local) and peer.get("connected") is True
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
        if unavailable:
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
            state["actions"] = [
                entry for entry in local.get("actions", [])
                if entry.get("kind") in self.allowed
                and (entry["kind"] in BATTLE_ACTIONS) == local["in_battle"]
                and reward_available(state, entry)
                and (entry["kind"] != "deselect_card" or (
                    local.get("selection") in ("Deck", "Retain", "Throw", "Burn", "CardToAction")
                    and entry.get("selection_type") == local["selection"]
                    and isinstance(entry.get("instance_id"), str) and entry["instance_id"]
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

    def view(self):
        self.refresh()
        return self._snapshot(detailed_lobby=True)

    def _snapshot(self, *, detailed_lobby=False, **result):
        # Keep full builds for explicit lookup, not every draw and action receipt.
        snapshot = self.state.copy()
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
                        companion_updated_ms=self.companion_updated_ms, **refs, **result)
        if self.messages is not None:
            snapshot["messages"] = self.messages
        snapshot = compact_snapshot(snapshot, detailed_lobby=detailed_lobby)
        # Only a returned decision view establishes which run the caller has read.
        self.observed_run = self.state.get("run_id")
        if self.state.get("decision_id"):
            self.last_decision = (self.state["decision_id"], self.state.get("phase"))
        return snapshot

    def get_build(self):
        self.refresh()
        player = self.state[self.seat] or {}
        return dict(run_id=self.state.get("run_id"), seat=self.seat,
                    current_build=player.get("current_build"), starting_build=player.get("starting_build"),
                    enabled_packs=self.state.get("enabled_packs"))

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

    def _wake_for_decision(self, run):
        state = self.state
        return (state["decision_ready"] or not state["connected"] or not state["seat_claimed"]
                or state.get("run_id") != run or state.get("restart_requested"))

    async def wait(self, after_revision, timeout_seconds, until_decision=False):
        deadline = time.monotonic() + timeout_seconds
        run = self.observed_run
        while True:
            self.refresh()
            changed = self.revision != after_revision
            if (changed and self.state.get("snapshot_status") != "unavailable"
                    and (not until_decision or self._wake_for_decision(run) or self.social_revision > after_revision)):
                return self._snapshot(timed_out=False)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return self._snapshot(timed_out=True)
            await asyncio.sleep(min(0.04, remaining))

    def get_history(self, round, battle_number=None):
        self.refresh()
        run = self.state.get("run_id")
        current = self.state.get("battle_number", 0)
        if battle_number is None or battle_number == current:
            return {"run_id": run, "battle_id": self.state.get("battle_id"),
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
        return {"run_id": run, "battle_id": battle, "events": events, "missing_seats": missing}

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
            elif self.next_heartbeat and self.released:
                self.clear_heartbeat()
            await asyncio.sleep(0.1)

    async def request(self, kind, decision_id=None, wait_ms=None, **params):
        if kind in SOCIAL_REQUESTS:
            self.refresh()
            receipt = await self._request(kind, None, **params)
            self.refresh()
            # A concurrent action or message can change the window while we queue.
            # Leave the caller's last observed run and wait revision untouched.
            receipt.update(run_id=self.state.get("run_id"), seat=self.seat, connected=self.state["connected"],
                           seat_claimed=self.state["seat_claimed"], decision_id=self.state["decision_id"])
            if "snapshot_status" in self.state:
                receipt["snapshot_status"] = self.state["snapshot_status"]
            return receipt
        if self.busy.locked():
            self.refresh()
            return self._snapshot(detailed_lobby=kind == "claim_seat", status="rejected", reason="command_pending")
        async with self.busy:
            self.refresh()
            start = self.state
            before = self._local_event_seq() if kind == "play_card" else 0
            receipt = await self._request(kind, decision_id, **params)
        if receipt["status"] == "submitted" and decision_id:
            receipt.update(await self._followup(start, kind, wait_ms))
        else:
            self.refresh()
        if receipt["status"] == "stale" and self.last_decision and self.last_decision[0] == decision_id:
            if self.state.get("phase") != self.last_decision[1] and self.state.get("phase"):
                receipt["previous_phase"] = self.last_decision[1]
        if kind == "play_card" and receipt["status"] in ("submitted", "unconfirmed"):
            self._observe_card(start, before, params["instance_id"], receipt)
            if self._card_sequence_stop(start) == "selection_required":
                receipt["reason"] = "selection_required"
        detailed = kind == "claim_seat" or (kind == "choose_career" and receipt["status"] == "submitted")
        return self._snapshot(detailed_lobby=detailed, **receipt)

    async def _followup(self, start, kind, wait_ms):
        # The command is already final. Only observe here, outside the writer
        # lock, so a client can still release the seat while waiting.
        automatic = wait_ms is None
        if automatic:
            # The three reward faces finish fading in after more than two seconds.
            wait_ms = NEXT_CARD_SECONDS * 1000 if kind in FOLLOWUP_ACTIONS else 0
            if kind == "choose_reward":
                wait_ms = 3000
        if not wait_ms:
            self.refresh()
            return {}
        begin = time.perf_counter()
        deadline = begin + wait_ms / 1000
        while True:
            self.refresh()
            if self.state.get("snapshot_status") == "unavailable":
                remaining = deadline - time.perf_counter()
                if remaining <= 0:
                    break
                await asyncio.sleep(min(0.02, remaining))
                continue
            if self._wake_for_decision(start.get("run_id")):
                break
            # Some cards end this seat's turn while the teammate keeps playing.
            if automatic and start.get("in_battle") and (self.state.get("stage") != "player"
                              or self.state.get("battle_id") != start.get("battle_id")
                              or self.state.get("round") != start.get("round")
                              or (self.state[self.seat] or {}).get("ended")):
                break
            remaining = deadline - time.perf_counter()
            if remaining <= 0:
                break
            await asyncio.sleep(min(0.02, remaining))
        return dict(followup_ms=round((time.perf_counter() - begin) * 1000, 2))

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
        matches = [e for e in submissions if e.get("kind") == "play_card" and e.get("instance_id") == instance_id
                   and e.get("round") == start.get("round") and e.get("request_id") == receipt["request_id"]]
        submission = matches[0] if len(matches) == 1 else None
        if submission:
            receipt["submission_seq"] = submission["seq"]
            observation = next((e for e in events if e.get("event") == "observed" and e.get("kind") == "play_card"
                                and e.get("instance_id") == instance_id and e.get("submission_seq") == submission["seq"]
                                and e["seq"] > submission["seq"]), None)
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
            decision = self.state["decision_id"]
            if decision:
                actions = self.state["actions"]
                if check_action(actions, next_play):
                    return "action_not_offered"
                current = find_action(actions, next_play)
                if any(original.get(k) != current.get(k) for k in ("definition_id", "face", "cost", "required_power")):
                    return "card_changed"
                # DrawEffect enables each new card separately, replacing the
                # decision each time. Other battle animations need not finish.
                if self.state[self.seat].get("hand_ready") is True and receipt["effect_status"] == "observed":
                    return None
            if time.monotonic() >= deadline:
                return "next_card_timeout"
            await asyncio.sleep(0.012)
            self.refresh()

    async def submit_cards(self, decision_id, cards, wait_ms=None):
        receipts = []
        submitted = 0

        def counts():
            return dict(receipts=receipts, submitted_count=submitted,
                        observed_count=sum(r.get("effect_status") == "observed" for r in receipts))

        def result(status, reason=None):
            self.refresh()
            return self._snapshot(status=status, reason=reason, **counts())

        if self.busy.locked():
            return result("rejected", "command_pending")
        async with self.busy:
            self.refresh()
            start = self.state
            if start.get("snapshot_status") == "unavailable":
                return result("rejected", "snapshot_unavailable")
            if not decision_id or start["decision_id"] != decision_id:
                return result("stale", "decision_closed")
            reason = self._card_sequence_stop(start)
            if reason:
                return result("rejected", "battle_unavailable" if reason == "battle_interrupted" else reason)

            # Reject a malformed later step before spending even the first card.
            plan = [dict(kind="play_card", **card) for card in cards]
            for play in plan:
                failure = check_action(start["actions"], play)
                if failure:
                    return result(failure, "action_not_offered")

            for play in plan:
                prior = self.state
                before = self._local_event_seq()
                response = await self._request(decision_id=prior["decision_id"], **play)
                if "request_id" in response:
                    if response["status"] in ("submitted", "unconfirmed"):
                        self.refresh()
                        self._observe_card(prior, before, play["instance_id"], response)
                    receipts.append(play | response)
                if response["status"] != "submitted":
                    if response["status"] == "unconfirmed" and self._card_sequence_stop(prior) == "selection_required":
                        return result("partial" if submitted else "unconfirmed", "selection_required")
                    return result("partial" if submitted else response["status"], response.get("reason") or response["status"])
                submitted += 1
                if submitted < len(plan):
                    next_play = plan[submitted]
                    original = find_action(start["actions"], next_play)
                    reason = await self._wait_next_card(prior, before, receipts[-1], next_play, original)
                    if reason == "selection_required":
                        break
                    if reason:
                        return result("partial", reason)
        followup = await self._followup(start, "play_card", wait_ms)
        self._observe_card(prior, before, play["instance_id"], receipts[-1])
        if not reason and self._card_sequence_stop(prior) == "selection_required":
            reason = "selection_required"
        return self._snapshot(status="partial" if submitted < len(plan) else "submitted", reason=reason,
                              **followup, **counts())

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
            if params["instance_id"] not in state["emotes"]:
                return dict(status="stale", reason="emote_unavailable")
        elif kind == "send_message":
            text = params["text"]
            if state["in_battle"] or not state["synced"]:
                return dict(status="rejected", reason="battle")
            if not text.strip() or not text.isprintable() or len(text.encode("utf-16-le")) > 480:
                return dict(status="rejected", reason="invalid_text")
        elif kind != "release_seat" and kind not in INSPECTIONS:
            if not decision_id or decision_id != state["decision_id"]:
                return dict(status="stale", reason="decision_closed")
            failure = check_action(state["actions"], dict(kind=kind, **params))
            if failure:
                return dict(status=failure, reason="action_not_offered")
            if kind == "play_card" and (reason := self._card_player_stop()):
                return dict(status="rejected", reason=reason)

        request_id = uuid4().hex
        command = dict(request_id=request_id, client_id=self.client_id, run_id=state["run_id"],
                       kind=kind, decision_id=decision_id, expires_ms=int((time.time() + ACK_SECONDS) * 1000),
                       **params)
        # Independent single-entry inboxes. Neither social request owns a decision
        # or waits for the game, the other inbox, or a host delivery receipt.
        social = kind in SOCIAL_REQUESTS
        try:
            if social:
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
            return dict(request_id=request_id, status="queued")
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
