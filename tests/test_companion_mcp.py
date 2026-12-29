# /// script
# requires-python = ">=3.12"
# dependencies = ["mcp==2.3.0"]
# ///
"""Exercise the real stdio service against an isolated pair of snapshot publishers."""

import asyncio
import base64
from copy import deepcopy
from functools import wraps
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

from mcp import Client, StdioServerParameters


SERVER = Path(__file__).resolve().parents[1] / "scripts" / "companion_mcp.py"
FACE_FIELDS = ("id", "name", "effect", "rarity", "cost", "tags", "seal")


def update_unit(unit, fields):
    if "removed" in fields:
        fields = fields.copy()
        for key in fields.pop("removed"):
            del unit[key]
    changes = fields.get("statuses")
    if isinstance(changes, dict):
        # Updating an existing key preserves its position. New names append in wire order.
        rows = {row[0]: row for row in unit["statuses"]}
        for name in changes.get("drop", []):
            del rows[name]
        for row in changes.get("set", []):
            rows[row[0]] = row
        fields = fields | {"statuses": list(rows.values())}
    unit.update(fields)


def update_actions(actions, groups):
    for kind, offers in groups.items():
        if kind in ("move_card", "decompose_card") and isinstance(offers, dict):
            actions[kind] = [offers.get(row["ref"], row) for row in actions[kind]]
            continue
        if kind not in ("play_card", "overclock", "choose_encounter", "eat_food"):
            actions[kind] = offers
            continue
        previous = {row["ref"]: row for row in actions.get(kind, [])}
        actions[kind] = []
        for row in offers:
            if "prev" in row:
                row = row.copy()
                face = previous[row.pop("prev")]
                row.update({key: value for key, value in face.items() if key not in ("ref", "slot")})
            actions[kind].append(row)


def restore_receipts(frame, previous):
    if frame.get("status") != "submitted" or "submitted_count" in frame or "receipts" not in frame:
        return
    names = {row["ref"]: row["name"] for kind in ("play_card", "use_skill")
             for row in previous.get("actions", {}).get(kind, []) if row.get("name")}
    rows = frame["receipts"] = [row.copy() for row in frame["receipts"]]
    for step, row in enumerate(rows, 1):
        row.setdefault("status", "submitted")
        row.setdefault("step", step)
        if "observation_seq" in row:
            row.setdefault("effect_status", "observed")
        if "kind" not in row and row.get("ref") in names:
            row.setdefault("name", names[row["ref"]])
    frame.setdefault("submitted_count", len(rows))
    frame.setdefault("observed_count", sum(row.get("effect_status") == "observed" for row in rows))


def restore_allies(frame):
    if "allies" not in frame:
        return
    allies = []
    for row in frame["allies"]:
        if "from_self" in row:
            row = row.copy()
            shared = {key: deepcopy(frame["self"][key]) for key in row.pop("from_self")}
            row = shared | row
        allies.append(row)
    frame["allies"] = allies


def with_session(test):
    @wraps(test)
    async def run(self):
        params = StdioServerParameters(command=sys.executable, args=[str(SERVER), "--session", str(self.root)])
        async with Client(params, read_timeout_seconds=10) as self.client:
            self.sync()
            await test(self)
        self.assertFalse((self.root / "heartbeat.json").exists())
    return run


class CompanionTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.frames = {}
        self.faces = {}
        self.emotes = {}
        self.blessing_effects = {}
        common = dict(run_id="run1", connected=True, in_battle=False, phase="lobby")
        self.host = dict(common, seat="host", messages=[], player={"hand": []})
        self.peer = dict(common, seat="companion", player={}, owner=None, manual=False, actions=[])

    def write(self, name, data):
        temp = self.root / f"{name}.tmp"
        temp.write_text(json.dumps(data), encoding="utf-8")
        target = self.root / f"{name}.json"
        deadline = time.monotonic() + 0.5
        while True:
            try:
                temp.replace(target)
                return
            except PermissionError as error:
                # A Windows reader can briefly prevent replacement of the snapshot.
                if getattr(error, "winerror", None) not in (5, 32) or time.monotonic() >= deadline:
                    raise
                time.sleep(0.01)

    def sync(self):
        self.write("host", self.host)
        self.write("companion", self.peer)

    async def call(self, name, **args):
        return await self.call_as(self.client, name, **args)

    async def submit(self, decision_id, *, action=None, cards=None, client=None, wait_ms=None):
        # Express fixture plans in game IDs so the command can be checked independently of the wire.
        with patch.object(sys, "path", [str(SERVER.parent), *sys.path]):
            from companion_compact import action_refs
        offers = (self.host if client else self.peer)["actions"]
        refs = {(row["kind"], row.get("instance_id")): ref for ref, row in action_refs(offers).items()}
        steps = []
        for item in [action] if action is not None else cards:
            kind = item.get("kind", "play_card")
            step = dict(ref=refs.get((kind, item.get("instance_id")), "unlisted"))
            if "target_id" in item:
                step["target"] = item["target_id"]
            for field in ("price", "instance_ids"):
                if field in item:
                    step[field] = item[field]
            steps.append(step)
        args = dict(decision_id=decision_id, steps=steps)
        if wait_ms is not None:
            args["wait_ms"] = wait_ms
        return await self.call_as(client or self.client, "act", **args)

    async def call_as(self, client, name, **args):
        frame = await self.call_wire(client, name, **args)
        if name in ("get_state", "claim_seat", "release_seat", "act", "wait_for_change"):
            if "base" in frame:
                self.assertIn(name, ("act", "wait_for_change"))
                frame = self.apply_delta(self.frames[id(client)], frame, client=client)
            else:
                frame = self.decode_frame(client, frame)
            self.frames[id(client)] = frame
        return frame

    def decode_frame(self, client, wire, previous=None):
        frame = wire.copy()
        if frame.get("emotes") is True:
            frame["emotes"] = self.emotes[id(client)]
        elif previous is None or frame.get("emotes"):
            self.emotes[id(client)] = frame.get("emotes")
        if previous is None:
            self.faces[id(client)] = {}
            self.blessing_effects[id(client)] = {}
        faces = self.faces[id(client)]
        for key, row in frame.pop("faces", {}).items():
            if isinstance(row, list):
                row = dict(zip(FACE_FIELDS, row))
            elif "like" in row:
                row = row.copy()
                row = faces[row.pop("like")] | row
            faces[key] = row

        blessings = self.blessing_effects[id(client)]
        preparation = (frame.get("self") or {}).get("preparation") or {}
        blessing = (preparation.get("partner") or {}).get("blessing") or {}
        if blessing.keys() >= {"definition_id", "name", "effect"}:
            blessings[blessing["definition_id"]] = blessing["effect"]
        prior_fields = (previous or {}).get("status_fields", {})
        definition_fields = frame.get("status_fields", {}).get("definitions", prior_fields.get("definitions", []))
        if "statuses" in frame and "effect" in definition_fields:
            effect_column = definition_fields.index("effect")
            rules = frame["statuses"] = frame["statuses"].copy()
            for name, row in rules.items():
                if effect_column < len(row) and isinstance(effect := row[effect_column], dict) and "effect_of" in effect:
                    expanded = row.copy()
                    expanded[effect_column] = blessings[effect["effect_of"]]
                    rules[name] = expanded

        def expand(row):
            if isinstance(row, str):
                return faces[row]
            if "f" not in row:
                return row
            row = row.copy()
            return faces[row.pop("f")] | row

        if "actions" in frame:
            actions = frame["actions"] = frame["actions"].copy()
            if isinstance(plays := actions.get("play_card"), dict):
                actions["play_card"] = [dict(ref=ref, slot=int(ref[1:]), **expand(row)) for ref, row in plays.items()]
            elif plays is not None:
                actions["play_card"] = [expand(row) for row in plays]
            if plays:
                rows = {row["ref"]: row for row in actions["play_card"]}
                for row in rows.values():
                    if "same_as" in row:
                        source = rows[row.pop("same_as")]
                        row.update({k: v for k, v in source.items() if k not in ("ref", "slot")})
            for kind in ("overclock", "use_skill", "choose_reward"):
                if kind in actions:
                    actions[kind] = [expand(row) for row in actions[kind]]
            for kind in ("move_card", "decompose_card"):
                if kind not in actions:
                    continue
                offers = actions[kind]
                if isinstance(offers, dict):
                    actions[kind] = {ref: dict(ref=ref, **expand(row)) for ref, row in offers.items()}
                    continue
                rows = actions[kind] = []
                for row in offers:
                    if not isinstance(row, list):
                        rows.append(expand(row))
                    elif kind == "move_card":
                        ref, destination, face_ref = row
                        face = faces[face_ref]
                        rows.append(dict(ref=ref, destination=destination, id=face["id"], name=face["name"]))
                    else:
                        ref, zone, price, same_card_as = row
                        rows.append(dict(ref=ref, zone=zone, price=price, same_card_as=same_card_as))
        if "inactive" in frame:
            inactivity = frame["inactive"] = frame["inactive"].copy()
            for kind in ("hand", "skills"):
                if kind in inactivity:
                    inactivity[kind] = [dict(slot=slot, **expand(row)) if isinstance(row, str) else expand(row)
                                        for slot, row in enumerate(inactivity[kind], 1)]
        if "enemies" in frame:
            def expand_enemy(unit):
                if "visible_intents" in unit:
                    return unit | {"visible_intents": [expand(row) for row in unit["visible_intents"]]}
                return unit

            enemies = frame["enemies"]
            if isinstance(enemies, dict):
                frame["enemies"] = {key: expand_enemy(fields) for key, fields in enemies.items()}
            else:
                frame["enemies"] = [expand_enemy(unit) for unit in enemies]
        if "selection_cards" in frame:
            selection = frame["selection_cards"]
            if isinstance(selection, dict):
                choices = actions["choose_cards"]
                actions["choose_cards"] = [dict(choices[0], instance_ids=list(selection)), *choices[1:]]
                selection = [dict(instance_id=instance, f=face) for instance, face in selection.items()]
            rows = frame["selection_cards"] = []
            for row in selection:
                if "f" in row:
                    row = expand(row)
                    row["definition_id"] = row.pop("id")
                rows.append(row)
        restore_receipts(frame, previous or {})
        if previous is None:
            restore_allies(frame)
        return frame

    def apply_delta(self, previous, delta, *, client=None):
        # Decode the public protocol independently of the server's diff implementation.
        self.assertEqual(delta["base"], previous["revision"])
        delta = self.decode_frame(client or self.client, delta, previous)
        self.assertIn("revision", delta)
        self.assertIn("next", delta)
        if delta["next"] == "act":
            self.assertTrue(delta["decision_id"])
        transient = {"raw", "messages", "message_speakers", "status", "reason", "timed_out", "verification",
                     "receipts", "submitted_count", "observed_count", "stopped_at", "not_attempted",
                     "previous_phase", "settling", "request_id", "hints"}
        merge_fields = {"definitions", "statuses", "status_fields", "inactive", "card_reward", "shop", "map_nodes"}
        frame = deepcopy({key: value for key, value in previous.items() if key not in transient})
        for path in delta.get("removed", []):
            parts = [path] if isinstance(path, str) else path
            parent = frame
            for part in parts[:-1]:
                parent = parent[part]
            del parent[parts[-1]]
        for key, value in delta.items():
            if key in ("base", "removed"):
                continue
            if key == "actions":
                update_actions(frame[key], value)
            elif key in ("self", "host", "companion") and isinstance(frame.get(key), dict) and isinstance(value, dict):
                if (key == "self" and isinstance(value.get("preparation"), dict)
                        and isinstance(frame[key].get("preparation"), dict)):
                    value = value | {"preparation": frame[key]["preparation"] | value["preparation"]}
                update_unit(frame[key], value)
            elif key in merge_fields and isinstance(frame.get(key), dict) and isinstance(value, dict):
                frame[key].update(value)
            elif key in ("allies", "enemies") and isinstance(value, dict):
                units = {unit.get("instance_id", unit.get("id")): unit for unit in frame[key]}
                for target, fields in value.items():
                    update_unit(units[target], fields)
            elif key in ("recent_events", "recent_emotes") and isinstance(value, dict):
                frame[key] = frame[key][-value["keep"]:] + value["add"]
            else:
                frame[key] = value
        if isinstance(delta.get("allies"), list):
            restore_allies(frame)
        return frame

    async def call_wire(self, client, name, **args):
        result = await client.call_tool(name, args)
        self.assertFalse(result.is_error, result.content)
        self.assertEqual(result.content[0].text, json.dumps(result.structured_content, ensure_ascii=False,
                                                            separators=(",", ":")))
        return result.structured_content

    async def take(self, filename="command.json"):
        path = self.root / filename
        async with asyncio.timeout(2):
            while not path.exists():
                await asyncio.sleep(0.01)
        value = json.loads(path.read_bytes())
        if filename.startswith(("command.", "host.request.")):
            path.unlink()
            self.assertEqual(value["run_id"], self.peer["run_id"])
            self.assertGreater(value["expires_ms"], time.time() * 1000)
        return value

    async def claim(self):
        await self.call("get_state")
        pending = asyncio.create_task(self.call("claim_seat"))
        request = await self.take()
        self.assertEqual(request["kind"], "claim_seat")
        self.assertEqual(request["mcp_protocol"], "act/2")
        self.peer["owner"] = request["client_id"]
        self.sync()
        self.write("ack", dict(request_id=request["request_id"], status="ok"))
        state = await pending
        self.assertEqual(state["status"], "ok")
        self.assertTrue(state["seat_claimed"])
        self.assertEqual((await self.take("heartbeat.json"))["client_id"], self.peer["owner"])
        return state

    def battle(self):
        for seat in self.host, self.peer:
            seat.update(phase="battle", in_battle=True, battle_id="b1", round=2, stage="player")
        self.host["player"]["hand"] = [dict(instance_id="h1", definition_id="card_1", cost=0)]
        self.peer.update(decision_id="d1", actions=[dict(kind="play_card", instance_id="a2", targets=["m1"])])
        self.sync()

    def card_sequence(self):
        self.battle()
        self.peer["player"].update(power=2, hand_ready=True)
        self.peer["actions"][0].update(cost=0, required_power=0)
        self.peer["actions"].extend([
            dict(kind="play_card", instance_id="a3", targets=["m2", "m3"], cost=0, required_power=0),
            dict(kind="play_card", instance_id="a4", cost=0, required_power=0),
            dict(kind="end_turn"),
        ])
        self.sync()
        return [dict(instance_id="a2", target_id="m1"), dict(instance_id="a3", target_id="m2")]

    def record_card_play(self, command):
        events = self.peer.setdefault("events", [])
        seq = len(events) + 1
        card = dict(kind="play_card", instance_id=command["instance_id"], round=self.peer["round"])
        events.extend([
            dict(card, seq=seq, event="submitted", request_id=command["request_id"]),
            dict(card, seq=seq + 1, event="observed", submission_seq=seq),
        ])

    @with_session
    async def test_refs_follow_original_offers_and_divergent_ally_views_stay_separate(self):
        self.battle()
        common = dict(definition_id="card_1", name="同名", cost=1, required_power=1)
        self.peer["player"].update(hand=[dict(common, instance_id="last"), dict(common, instance_id="first")])
        self.peer.update(actions=[dict(kind="play_card", instance_id=key, targets=["e1"])
                                  for key in ("first", "ambiguous", "ambiguous", "last")],
                         allies=[dict(instance_id="p1", hp=4)], battle_number=2,
                         recent_emotes=[dict(name="old", battle_number=1)])
        self.host["player"].update(instance_id="p1", hp=3)
        self.sync()
        view = await self.claim()
        self.assertEqual(view["next"], "act")
        self.assertEqual([(item["ref"], item["slot"]) for item in view["actions"]["play_card"]],
                         [("c1", 2), ("c4", 1)])
        first, last = view["actions"]["play_card"]
        self.assertEqual(last, first | dict(ref="c4", slot=1))
        self.assertNotIn("status_fields", view)
        self.assertEqual((view["host"]["hp"], view["allies"][0]["hp"]), (3, 4))
        self.assertNotIn("recent_emotes", view)
        raw = (await self.call("get_state", raw=True))["raw"]
        self.assertEqual(raw["hand"], self.peer["player"]["hand"])
        self.assertEqual(raw["actions"], self.peer["actions"])
        for ref in ("c2", "c3", "同名"):
            denied = await self.call("act", decision_id="d1", steps=[dict(ref=ref, target="e1")])
            self.assertEqual(denied["status"], "rejected")
        self.assertFalse((self.root / "command.json").exists())
        self.host["player"]["hp"] = 4
        self.sync()
        merged = await self.call("get_state")
        self.assertNotIn("host", merged)
        self.assertTrue(merged["allies"][0]["host"])

    @with_session
    async def test_shared_card_faces_preserve_costs_targets_and_independent_commands(self):
        self.battle()
        card = dict(definition_id="card_1", cost=1, required_power=1, effect="造成5点伤害。")
        hand = [dict(card, instance_id=str(i)) for i in range(6)]
        hand[1]["cost"] = 0
        hand[2]["required_power"] = 2
        hand[3]["effect"] = "造成7点伤害。"
        self.peer["player"]["hand"] = hand
        self.peer["actions"] = [dict(kind="play_card", instance_id=item["instance_id"], targets=["m1"])
                                for item in hand]
        self.peer["actions"][4]["targets"] = ["m2"]
        self.sync()
        state = await self.claim()
        offers = state["actions"]["play_card"]
        self.assertEqual([item["cost"] for item in offers[:5]], [1, 0, 1, 1, 1])
        self.assertEqual(offers[2]["required_power"], 2)
        self.assertEqual(offers[3]["effect"], hand[3]["effect"])
        self.assertEqual(offers[4]["targets"], ["m2"])
        self.assertEqual(offers[5], offers[0] | dict(ref="c6", slot=6))
        wire = await self.call_wire(self.client, "get_state")
        self.assertEqual(wire["actions"]["play_card"]["c6"], dict(same_as="c1"))
        pending = asyncio.create_task(self.call("act", decision_id="d1", steps=[dict(ref="c6", target="m1")],
                                                wait_ms=0))
        command = await self.take()
        self.assertEqual((command["instance_id"], command["target_id"]), ("5", "m1"))
        self.record_card_play(command)
        self.sync()
        self.write("ack", dict(request_id=command["request_id"], status="submitted"))
        self.assertEqual((await pending)["receipts"][0]["ref"], "c6")

    @with_session
    async def test_cooldown_and_emote_availability_do_not_repeat_descriptions(self):
        self.battle()
        skill = dict(instance_id="s", definition_id="careercard_1", name="神选", cooldown=0,
                     effect="<color=white>检索一张牌。<br>冷却：1回合。剩余冷却:0</color>\n")
        self.peer["player"]["skills"] = [skill]
        self.peer["emotes"] = [dict(instance_id="wave", name="挥手")]
        state = await self.claim()
        skill.update(cooldown=1, effect=skill["effect"].replace(":0", ":1"))
        buttons = self.peer.pop("emotes")
        self.sync()
        update = await self.call_wire(self.client, "wait_for_change", after_revision=state["revision"], timeout_seconds=0)
        self.assertNotIn("faces", update)
        self.assertEqual(update["emotes"], [])
        state = self.apply_delta(state, update)
        row = state["inactive"]["skills"][0]
        self.assertEqual((row["cooldown"], row["effect"]), (1, "检索一张牌。\n冷却：1回合。"))
        self.peer["emotes"] = buttons
        self.sync()
        restored = await self.call_wire(self.client, "wait_for_change", after_revision=state["revision"], timeout_seconds=0)
        self.assertIs(restored["emotes"], True)
        self.assertEqual(self.apply_delta(state, restored)["emotes"], ["挥手"])

    @with_session
    async def test_battle_faces_follow_cards_from_play_into_inactive_hand_and_deck_selection(self):
        self.battle()
        for seat in self.host, self.peer:
            seat["battle_number"] = 1
        face = dict(definition_id="card_1", name="法杖敲头", rarity=1, cost=1)
        first = dict(face, effect="对目标造成5点伤害。")
        second = dict(face, effect="对目标造成7点伤害。")
        self.peer["player"].update(hand_ready=True, hand=[dict(first, instance_id="play-a", card_id="physical-a"),
                                                        dict(second, instance_id="play-b", card_id="physical-b")])
        self.peer["actions"] = [dict(kind="play_card", instance_id="play-a", required_power=1),
                                dict(kind="play_card", instance_id="play-b", required_power=1, targets=["m1"])]
        await self.claim()
        initial = await self.call_wire(self.client, "get_state")
        plays = initial["actions"]["play_card"]
        self.assertEqual(list(plays), ["c1", "c2"])
        first_ref, second_ref = plays["c1"], plays["c2"]["f"]
        self.assertEqual(plays, {"c1": first_ref, "c2": dict(f=second_ref, targets=["m1"])})
        self.assertNotEqual(first_ref, second_ref)
        self.assertEqual(initial["faces"][first_ref], ["card_1", face["name"], first["effect"], 1, 1])
        self.assertEqual(initial["faces"][second_ref], dict(like=first_ref, effect=second["effect"]))
        before = self.decode_frame(self.client, initial)
        self.assertEqual([(row["ref"], row["slot"]) for row in before["actions"]["play_card"]], [("c1", 1), ("c2", 2)])

        self.peer["player"]["hand_ready"] = False
        self.peer["actions"] = []
        self.sync()
        inactive = await self.call_wire(self.client, "wait_for_change", after_revision=before["revision"],
                                        timeout_seconds=0)
        self.assertNotIn("faces", inactive)
        self.assertEqual(inactive["inactive"]["hand"], [first_ref, second_ref])
        waiting = self.apply_delta(before, inactive)
        self.assertEqual([(row["slot"], row["effect"]) for row in waiting["inactive"]["hand"]],
                         [(1, first["effect"]), (2, second["effect"])])

        self.peer.update(selection="Deck", decision_id="pick", selection_cards=[
            dict(second, instance_id="deck-row-b", card_id="physical-b"),
            dict(first, instance_id="deck-row-a", card_id="physical-a"),
        ], actions=[dict(kind="choose_cards", selection_type="Deck", min=1, max=1,
                         selected_ids=[], instance_ids=["physical-b", "physical-a"])])
        self.sync()
        selection = await self.call_wire(self.client, "wait_for_change", after_revision=waiting["revision"],
                                         timeout_seconds=0)
        self.assertNotIn("faces", selection)
        self.assertNotIn("name", selection.get("definitions", {}).get("card_1", {}))
        self.assertEqual(selection["selection_cards"], {"i1": second_ref, "i2": first_ref})
        self.assertNotIn("instance_ids", selection["actions"]["choose_cards"][0])
        choices = self.apply_delta(waiting, selection)
        self.assertEqual(choices["actions"]["choose_cards"][0]["instance_ids"], ["i1", "i2"])
        self.assertEqual(choices["selection_cards"], [dict(second, instance_id="i1"), dict(first, instance_id="i2")])

        del self.faces[id(self.client)]
        recovered_wire = await self.call_wire(self.client, "get_state")
        self.assertNotIn("base", recovered_wire)
        self.assertEqual(len(recovered_wire["faces"]), 2)
        self.assertNotIn("name", recovered_wire.get("definitions", {}).get("card_1", {}))
        recovered = self.decode_frame(self.client, recovered_wire)
        self.assertEqual(choices, recovered | dict(timed_out=False))
        offer = recovered["actions"]["choose_cards"][0]
        pending = asyncio.create_task(self.call_wire(self.client, "act", decision_id=recovered["decision_id"],
                                                     steps=[dict(ref=offer["ref"], instance_ids=["i1"])]))
        request = await self.take()
        self.assertEqual(request["instance_ids"], ["physical-b"])
        self.peer.pop("selection")
        self.peer.pop("selection_cards")
        self.peer["player"]["hand_ready"] = True
        self.peer.update(decision_id="after-pick", actions=[dict(kind="end_turn")])
        self.sync()
        self.write("ack", dict(request_id=request["request_id"], status="submitted"))
        self.assertEqual((await pending)["status"], "submitted")

    @with_session
    async def test_enemy_intent_faces_preserve_order_and_local_fields_in_unit_deltas(self):
        self.battle()
        attack = dict(definition_id="card_1", name="重击", effect="造成5点伤害。")
        block = dict(definition_id="card_2", name="招架", effect="获得5点护盾。", tags=["反击"], targets=["m1"])
        unknown = dict(definition_id="card_3", name="未知")
        enemy = dict(instance_id="m1", visible_intents=[attack, unknown, block])
        self.peer["enemies"] = [enemy]
        await self.claim()
        initial = await self.call_wire(self.client, "get_state")
        intents = initial["enemies"][0]["visible_intents"]
        self.assertEqual(intents, ["f1", dict(id="card_3", name="未知"), dict(f="f2", targets=["m1"])])
        self.assertEqual(initial["faces"], {
            "f1": ["card_1", attack["name"], attack["effect"]],
            "f2": dict(id="card_2", name=block["name"], effect=block["effect"], tags=block["tags"]),
        })
        before = self.decode_frame(self.client, initial)
        self.assertEqual([row["name"] for row in before["enemies"][0]["visible_intents"]], ["重击", "未知", "招架"])

        enemy["visible_intents"] = [block, attack, unknown]
        self.sync()
        delta = await self.call_wire(self.client, "wait_for_change", after_revision=before["revision"], timeout_seconds=0)
        self.assertNotIn("faces", delta)
        self.assertEqual(delta["enemies"]["m1"]["visible_intents"], [intents[2], intents[0], intents[1]])
        expanded = self.apply_delta(before, delta)["enemies"][0]["visible_intents"]
        old = before["enemies"][0]["visible_intents"]
        self.assertEqual(expanded, [old[2], old[0], old[1]])

    @with_session
    async def test_session_reuses_faces_and_status_rules_across_rewards_map_and_battles(self):
        self.battle()
        for seat in self.host, self.peer:
            seat["battle_number"] = 1
        card = dict(definition_id="card_1", name="法杖敲头", effect="造成5点伤害。", rarity=1, cost=1)
        self.peer["player"].update(hand_ready=True, hand=[dict(card, instance_id="a2")],
                                   career=dict(definition_id="career_1"),
                                   statuses=[dict(definition_id="buff_flow", stacks=1)])
        first_battle = await self.claim()
        original_rules = first_battle["statuses"]
        original_columns = first_battle["status_fields"]["definitions"]
        career_definition = first_battle["definitions"]["career_1"]

        async def advance(previous):
            self.sync()
            wire = await self.call_wire(self.client, "wait_for_change", after_revision=previous["revision"],
                                        timeout_seconds=0)
            self.assertNotIn("faces", wire)
            return wire, self.apply_delta(previous, wire)

        for seat in self.host, self.peer:
            seat.update(in_battle=False, phase="rewards")
        self.peer["player"].update(hand=[])
        del self.peer["player"]["statuses"]
        del self.peer["player"]["career"]
        self.peer.update(decision_id="reward", actions=[dict(card, kind="choose_reward", instance_id="reward-card")])
        reward_wire, reward = await advance(first_battle)
        original_face = reward_wire["actions"]["choose_reward"][0]["f"]
        self.assertEqual(reward["actions"]["choose_reward"][0]["effect"], card["effect"])
        self.assertEqual(reward["statuses"], original_rules)
        self.assertNotIn("statuses", reward["self"])

        self.peer.update(phase="deck", decision_id="move", actions=[
            dict(card, kind="move_card", instance_id="reserve-card", destination="deck"),
        ])
        deck_wire, deck = await advance(reward)
        self.assertEqual(deck_wire["actions"]["move_card"][0]["f"], original_face)
        self.assertEqual(deck["actions"]["move_card"][0]["destination"], "deck")
        self.assertEqual(deck["actions"]["move_card"][0]["effect"], card["effect"])

        self.peer.update(phase="map", decision_id=None, actions=[])
        map_wire, map_state = await advance(deck)
        self.assertNotIn("statuses", map_wire)
        self.assertEqual(map_state["statuses"], original_rules)
        self.assertEqual(map_state["status_fields"], first_battle["status_fields"])
        self.assertEqual(map_state["definitions"]["career_1"], career_definition)

        for seat in self.host, self.peer:
            seat.update(in_battle=True, phase="battle", battle_id="b2", battle_number=2)
        self.peer["player"].update(hand=[dict(card, instance_id="other-card")],
                                   statuses=[dict(definition_id="buff_burn", stacks=2, upper_bound=3)])
        self.peer.update(decision_id="next-battle", actions=[dict(kind="play_card", instance_id="other-card")])
        battle_wire, battle = await advance(map_state)
        self.assertEqual(battle_wire["actions"]["play_card"], {"c1": original_face})
        self.assertEqual([row[0] for row in battle_wire["statuses"].values()], ["buff_burn"])
        self.assertEqual(battle_wire["status_fields"]["definitions"], original_columns + ["rules"])
        self.assertEqual(set(row[0] for row in battle["statuses"].values()), {"buff_flow", "buff_burn"})
        self.assertEqual(battle["self"]["statuses"][0][1:], [2, 3])

        full_wire = await self.call_wire(self.client, "get_state")
        self.assertNotIn("base", full_wire)
        self.assertEqual(list(full_wire["faces"].values()), [["card_1", card["name"], card["effect"], 1, 1]])
        self.assertEqual([row[0] for row in full_wire["statuses"].values()], ["buff_burn"])
        self.assertNotIn("career_1", full_wire.get("definitions", {}))
        full = self.decode_frame(self.client, full_wire)
        self.assertEqual(full["self"]["statuses"], battle["self"]["statuses"])
        self.assertEqual(full["actions"], battle["actions"])

    @with_session
    async def test_battle_status_can_reuse_preparation_blessing_effect(self):
        blessing = dict(definition_id="blessing_38", name="报丧偈羽",
                        effect="当魔女造成物理伤害时，对所有敌人额外造成一次5点真实伤害。")
        self.peer["player"]["preparation"] = dict(partner=dict(definition_id="Partner_10001", blessing=blessing))
        lobby = await self.claim()
        self.assertEqual(lobby["self"]["preparation"]["partner"]["blessing"], blessing)

        del self.peer["player"]["preparation"]
        self.battle()
        self.peer["player"]["statuses"] = [dict(definition_id="SpecialBuff_Crow", stacks=1)]
        self.sync()
        delta = await self.call_wire(self.client, "wait_for_change", after_revision=lobby["revision"], timeout_seconds=0)
        effect_column = delta["status_fields"]["definitions"].index("effect")
        self.assertEqual(delta["statuses"][blessing["name"]][effect_column], dict(effect_of="blessing_38"))
        battle = self.apply_delta(lobby, delta)
        self.assertEqual(battle["statuses"][blessing["name"]][effect_column], blessing["effect"])

        full = await self.call_wire(self.client, "get_state")
        self.assertNotIn("base", full)
        self.assertEqual(full["statuses"][blessing["name"]][effect_column], blessing["effect"])

    @with_session
    async def test_ally_roster_copies_current_self_fields_once(self):
        self.battle()
        shared = dict(hp=9, shield=3, statuses=[dict(definition_id="buff_flow", stacks=1)])
        self.peer["player"].update(shared, instance_id="p2")
        self.peer["allies"] = [dict(shared, instance_id="ally-one")]
        await self.claim()
        initial = await self.call_wire(self.client, "get_state")
        self.assertEqual(set(initial["allies"][0]["from_self"]), shared.keys())
        before = self.decode_frame(self.client, initial)
        self.assertEqual(before["allies"][0]["hp"], 9)
        self.assertEqual(before["allies"][0]["statuses"], before["self"]["statuses"])

        next_shared = dict(shared, hp=7, statuses=[dict(definition_id="buff_flow", stacks=2)])
        self.peer["player"].update(next_shared)
        self.peer["allies"] = [dict(next_shared, instance_id="ally-two")]
        self.sync()
        changed = await self.call_wire(self.client, "wait_for_change", after_revision=before["revision"],
                                       timeout_seconds=0)
        self.assertEqual(set(changed["allies"][0]["from_self"]), next_shared.keys())
        roster = self.apply_delta(before, changed)
        self.assertEqual(roster["allies"][0], dict(id="ally-two", hp=7, shield=3, statuses=[["心流", 2]]))

        self.peer["player"].update(hp=6, statuses=[dict(definition_id="buff_flow", stacks=3)])
        self.sync()
        own_change = await self.call_wire(self.client, "wait_for_change", after_revision=roster["revision"],
                                          timeout_seconds=0)
        self.assertNotIn("allies", own_change)
        current = self.apply_delta(roster, own_change)
        self.assertEqual(current["self"]["statuses"], [["心流", 3]])
        self.assertEqual(current["allies"], roster["allies"])

    @with_session
    async def test_shifted_cards_reuse_only_unchanged_faces_and_keep_current_refs(self):
        self.battle()
        hand = [dict(instance_id=str(i), definition_id="card_1", cost=cost)
                for i, cost in enumerate((0, 1, 1, 2, 3))]
        self.peer["player"]["hand"] = hand
        plays = [dict(kind="play_card", instance_id=item["instance_id"], targets=["m1"]) for item in hand[:-1]]
        overclock = dict(kind="overclock", instance_id="4", source="relic_35", base_hp_cost=1, power_gain=1)
        self.peer["actions"] = [*plays, overclock]
        before = await self.claim()
        hand.pop(0)
        plays[-1]["targets"] = ["m2"]
        self.peer.update(decision_id="d2", actions=[*plays[1:], overclock])
        self.sync()
        update = await self.call_wire(self.client, "wait_for_change", after_revision=before["revision"],
                                      timeout_seconds=0)
        cards = update["actions"]["play_card"]
        self.assertEqual(cards["c1"], dict(prev="c2"))
        self.assertEqual(cards["c2"], dict(prev="c2"))
        self.assertEqual(cards["c3"]["targets"], ["m2"])
        self.assertEqual(update["actions"]["overclock"], [dict(ref="o1", slot=4, prev="o1")])
        current = self.apply_delta(before, update)
        full = await self.call("get_state")
        self.assertEqual(full.pop("hints"), before["hints"])
        self.assertEqual(current, full | dict(timed_out=False))
        pending = asyncio.create_task(self.call("act", decision_id="d2", steps=[dict(ref="c2", target="m1")],
                                                wait_ms=0))
        command = await self.take()
        self.assertEqual(command["instance_id"], "2")
        self.record_card_play(command)
        self.sync()
        self.write("ack", dict(request_id=command["request_id"], status="submitted"))
        self.assertEqual((await pending)["receipts"][0]["ref"], "c2")

    @with_session
    async def test_resume_groups_plain_copies_and_matches_only_same_seat_history(self):
        self.battle()
        cards = [dict(instance_id=i, definition_id="card_1") for i in ("a", "b", "sealed")]
        cards[-1]["seal"] = dict(definition_id="enchtag_16")
        self.peer["player"]["current_build"] = dict(deck=cards, reserve=[])
        self.record_card_play(dict(instance_id="a", request_id="mine"))
        self.host["events"] = [dict(seq=1, round=2, event="submitted", request_id="foreign"),
                               dict(seq=2, round=2, event="health_interrupted", reason="resurrecting")]
        self.sync()
        build = await self.call("get_build")
        self.assertEqual(build["current_build"]["deck"], [dict(definition_id="card_1", count=2), cards[-1]])
        self.assertEqual(build["definitions"]["card_1"]["name"], "法杖敲头")
        history = await self.call("get_history")
        self.assertEqual(history["unmatched"], [dict(seq=1, round=2, source="host", event="submitted")])
        self.assertEqual(history["important"][0]["reason"], "resurrecting")
        detail = await self.call("get_history", source="companion", seq=1)
        self.assertEqual([row["request_id"] for row in detail["events"]], ["mine"])

    @with_session
    async def test_restored_chat_preserves_order_manual_input_and_speaker_names(self):
        messages = [dict(seq=i, source="host" if i % 3 else "companion", character_name="同名",
                         manual_input=i % 3 == 1, text=f"<color=red>留言 {i}</color>")
                    for i in range(1, 10)]
        self.host["messages"] = messages
        await self.claim()
        state = await self.call("get_state")
        self.assertEqual(len(state["message_speakers"]), 3)
        lines = [dict(state["message_speakers"][m["speaker"]], seq=m["seq"], text=m["text"])
                 for m in state["messages"]]
        self.assertEqual(lines, messages)
        quiet = await self.call("wait_for_change", after_revision=state["revision"], timeout_seconds=0)
        self.assertNotIn("messages", quiet)
        self.assertNotIn("message_speakers", quiet)
        new = dict(messages[0], seq=10, text="新消息")
        messages.append(new)
        self.sync()
        incoming = await self.call("wait_for_change", after_revision=quiet["revision"], timeout_seconds=0)
        line, = incoming["messages"]
        self.assertEqual(dict(incoming["message_speakers"][line["speaker"]], seq=line["seq"], text=line["text"]), new)
        self.assertEqual(list(incoming["message_speakers"]), [line["speaker"]])
        self.host["messages"] = messages[:3]
        self.sync()
        self.assertEqual((await self.call("get_state"))["messages"], messages[:3])

    @with_session
    async def test_social_receipts_do_not_consume_messages_or_authorize_a_new_run(self):
        self.peer["emotes"] = [dict(instance_id=i, name="挥手") for i in ("-7", "-8")]
        state = await self.claim()
        self.assertEqual(state["emotes"], self.peer["emotes"])
        self.host["messages"].append(dict(seq=1, source="host", text="<color=red>出发</color>"))
        self.sync()
        message = await self.call("send_message", text="好")
        await self.take("command.send_message.json")
        self.assertEqual(message, dict(status="queued", seat="companion", connected=True, seat_claimed=True,
                                       decision_id=None))
        self.assertLessEqual(len(json.dumps(message, separators=(",", ":")).encode()), 256)
        updated = await self.call("wait_for_change", after_revision=state["revision"], timeout_seconds=0,
                                  until_decision=True)
        self.assertFalse(updated["timed_out"])
        self.assertFalse(updated["decision_ready"])
        self.assertEqual(updated["messages"], self.host["messages"])

        self.peer["emotes"].extend([dict(instance_id="-8", name="再见"), dict(name="无编号")])
        self.sync()
        self.assertEqual((await self.call("get_state"))["emotes"], ["挥手"])
        ambiguous = await self.call("send_emote", emote=dict(instance_id="-8"))
        self.assertEqual((ambiguous["status"], ambiguous["reason"]), ("stale", "emote_unavailable"))
        self.assertFalse((self.root / "command.send_emote.json").exists())
        (self.root / "companion.json").unlink()
        missing = await self.call("send_message", text="在吗")
        self.assertEqual(missing["snapshot_status"], "unavailable")
        self.assertIsNone(missing["seat_claimed"])
        self.host["run_id"] = self.peer["run_id"] = "run2"
        self.peer.update(adventure_id="run1", emotes=[])
        self.sync()
        for _ in range(2):
            stale = await self.call("send_message", text="重连")
            self.assertEqual((stale["status"], stale["reason"]), ("stale", "read_current_run"))
        self.assertFalse((self.root / "command.send_message.json").exists())
        resumed = await self.call("get_state")
        self.assertEqual((resumed["next"], resumed["reason"], resumed["emotes"]), ("stop", "run_changed", []))
        self.assertNotIn("adventure_id", resumed)
        self.assertEqual((await self.call("send_message", text="继续"))["status"], "queued")

    @with_session
    async def test_lobby_preserves_catalog_and_sends_only_changed_selections(self):
        skill = dict(type="Action", definition_id="careercard_2", effect="获得护盾")
        career = dict(definition_id="career_1", name="甲", title="术士", max_hp=40, skills=[skill])
        other = dict(career, definition_id="career_2", name="乙", max_hp=44)
        talent = dict(definition_id="blessing_101", name="力量", threshold=10, effect="增加力量")
        partner = dict(definition_id="partner_1", name="伙伴", blessing=talent)
        origin = dict(name="力量", main_cap=30, cards=[dict(definition_id="card_1")], talents=[talent])
        pack = dict(definition_id="cardpack_15", name="新包", basic=False, selected=False)
        prep = dict(career=dict(career, instance_id="c1"), partner=dict(partner, instance_id="partner-a"),
                    main="Wisdom", secondary="Strength", origins={"Strength": origin},
                    packs=[pack], pack_min=6, profile_blessing=dict(definition_id="unknown_blessing"))
        self.peer["player"]["preparation"] = prep
        switch = dict(kind="configure_build", slot="pack", instance_id="pack.on.cardpack_15",
                      definition_id=pack["definition_id"], enable=True)
        main = dict(kind="configure_build", slot="main", instance_id="main.Strength", attribute="Strength",
                    selected=False, also_changes=dict(secondary="Wisdom"))
        choose = dict(other, kind="choose_career", instance_id="c2")
        self.peer.update(decision_id="first", actions=[choose, switch,
                         dict(main, cards=origin["cards"], name=origin["name"], upper_bound=30),
                         dict(partner, kind="configure_build", slot="partner", instance_id="partner-a", selected=True)])
        self.sync()
        ready = await self.call("get_state")
        self.assertFalse(ready["actions"])
        waiting = await self.call("wait_for_change", after_revision=ready["revision"], timeout_seconds=0)
        self.assertEqual(waiting, ready | dict(timed_out=True))
        state = await self.claim()
        self.assertEqual(state["actions"]["choose_career"][0]["skills"], [skill])
        self.assertEqual(state["actions"]["configure_build"][1], dict(ref="p2", slot="main", attribute="Strength",
                                                                                selected=False, also_changes=dict(secondary="Wisdom")))
        self.assertEqual(state["self"]["preparation"], dict(prep, career=career, partner=partner))
        self.assertIn("unknown_blessing", state["missing"])
        self.assertNotIn("definitions", state)

        async def select(ref, row, decision):
            action = dict(kind=row["kind"], instance_id=row["instance_id"])
            pending = asyncio.create_task(self.call_wire(self.client, "act", decision_id=self.peer["decision_id"],
                                                         steps=[dict(ref=ref)]))
            command = await self.take()
            self.assertEqual({key: command[key] for key in action}, action)
            self.peer["decision_id"] = decision
            self.sync()
            self.write("ack", dict(request_id=command["request_id"], status="submitted"))
            return await pending

        prep["career"] = dict(other, instance_id="c2")
        self.peer["actions"][0] = dict(career, kind="choose_career", instance_id="c1")
        picked = await select(state["actions"]["choose_career"][0]["ref"], choose, "changed")
        self.assertEqual(picked["self"]["preparation"], dict(career=other))
        self.assertNotIn("configure_build", picked["actions"])
        changed = self.apply_delta(state, picked)
        self.assertEqual(changed["self"]["preparation"], dict(prep, career=other, partner=partner))

        # The lobby can regenerate instance IDs without changing either selection.
        prep["career"]["instance_id"] = "c2-refreshed"
        prep["partner"]["instance_id"] = "partner-b"
        pack["selected"] = True
        self.peer["actions"][1] = dict(switch, instance_id="pack.off.cardpack_15", enable=False)
        self.peer["actions"].append(dict(kind="ready"))
        toggled = await select(changed["actions"]["configure_build"][0]["ref"], switch, "configured")
        self.assertEqual(toggled["self"]["preparation"], dict(packs=[pack]))
        self.assertNotIn("choose_career", toggled["actions"])
        configured = self.apply_delta(changed, toggled)
        self.assertEqual(configured["self"]["preparation"], dict(prep, career=other, partner=partner))

        del prep["profile_blessing"]
        self.sync()
        update = await self.call_wire(self.client, "wait_for_change", after_revision=configured["revision"],
                                      timeout_seconds=0)
        self.assertIn(["self", "preparation", "profile_blessing"], update["removed"])
        self.assertNotIn("actions", update)
        self.assertNotIn("self", update)
        waiting = self.apply_delta(configured, update)
        for view in (configured, waiting):
            self.assertEqual(view["self"]["preparation"]["origins"], prep["origins"])
            self.assertEqual(view["actions"]["choose_career"][0]["skills"], [skill])
            self.assertEqual(view["actions"]["configure_build"][2]["blessing"], talent)
            self.assertFalse(view["actions"]["configure_build"][0]["enable"])
            self.assertEqual(view["actions"]["other"], ["ready"])
        catalog = await self.call("get_state")
        self.assertEqual(catalog["self"]["preparation"], dict(prep, career=other, partner=partner))
        catalog.pop("hints", None)
        self.assertEqual(waiting, catalog | dict(timed_out=False))

    @with_session
    async def test_build_planning_can_inspect_pack_cards_and_relics(self):
        pack_id = "cardpack_15"
        pack = (await self.call("get_definitions", ids=[pack_id], details=True))["definitions"][pack_id]
        for field, kind in (("cards", "卡牌"), ("relics", "遗物")):
            self.assertTrue(pack[field])
            items = await self.call("get_definitions", ids=pack[field])
            self.assertEqual(items["missing"], [])
            for item in items["definitions"].values():
                self.assertEqual((item["kind"], item["pack"]), (kind, pack_id))

    @with_session
    async def test_battle_matches_only_unique_hand_instances_and_stops_for_selection(self):
        self.battle()
        card = dict(definition_id="card_1", cost=4, required_power=5)
        first = dict(card, instance_id="same/-1", card_id="same", tags=[""],
                     effect="<color=red>5</color> < 6 <size=15><sprite=1></size>")
        second = dict(card, instance_id="same/2", card_id="same", tags=["鬼牌"])
        skill = dict(instance_id="s", definition_id="careercard_17", name="技能", effect="抽牌", cooldown=0)
        ruled = dict(instance_id="s2", definition_id="careercard_2", name="可食用厄运", effect="指定目标", cooldown=1)
        self.peer["player"].update(id="p2", instance_id="p2", hand=[first, second], hand_ready=False,
                                   skills=[skill, ruled])
        self.host["player"].update(id="seat1", instance_id="p1")
        play = dict(card, kind="play_card", instance_id="same/-1", targets=["m1"], face="")
        other = dict(card, kind="play_card", instance_id="same/2", face="Joker", cost=0)
        self.peer.update(adventure_id="run1", actions=[play, other])
        state = await self.claim()
        self.assertFalse(state["decision_ready"])
        self.assertNotIn("adventure_id", state)
        self.assertNotIn("hand", state["host"])
        self.assertEqual(state["host"]["id"], "seat1")
        self.assertEqual(state["self"]["id"], "p2")
        self.assertNotIn("careercard_17", state["definitions"])
        template = state["definitions"]["careercard_2"]
        self.assertIn("rule_职业技能冷却与特殊费用", template["related_rules"])
        self.assertNotIn("Description", template)
        self.assertEqual(state["next"], "wait")
        self.assertEqual(state["actions"], {})
        self.assertEqual(state["inactive"]["skills"][1]["cooldown"], 1)
        self.assertEqual(state["inactive"]["hand"][0], dict(slot=1, id="card_1", cost=4,
                                                               required_power=5, effect="5 < 6 <sprite=1>"))
        self.assertEqual(state["inactive"]["hand"][1]["tags"], ["鬼牌"])
        timeout = await self.call_wire(self.client, "wait_for_change", after_revision=state["revision"],
                                       until_decision=True, timeout_seconds=0)
        self.assertEqual(timeout, dict(base=state["revision"], revision=state["revision"], next="wait", timed_out=True))
        stable = self.apply_delta(state, timeout)
        self.assertEqual(stable["self"], state["self"])
        self.assertEqual(stable["actions"], state["actions"])
        self.assertNotIn("hand", stable["host"])

        self.peer["player"]["hand"].append(dict(second, card_id="different"))
        self.peer["player"]["hand_ready"] = True
        play["targets"] = ["m2"]
        self.sync()
        stale = await self.submit(decision_id="d1",
                                action=dict(kind="play_card", instance_id="same/-1", target_id="m1"))
        self.assertEqual(stale["status"], "stale")
        self.assertEqual(stale["actions"]["play_card"][0]["targets"], ["m2"])
        self.assertEqual(stale["actions"]["play_card"][1]["face"], "Joker")
        self.assertNotIn("slot", stale["actions"]["play_card"][1])
        self.assertEqual([c["slot"] for c in stale["inactive"]["hand"]], [2, 3])

        self.peer["player"]["hand"].pop()
        self.sync()
        cards = [dict(instance_id="same/-1", target_id="m2"), dict(instance_id="same/2")]
        pending = asyncio.create_task(self.submit(decision_id="d1", cards=cards))
        command = await self.take()
        self.assertEqual((command["instance_id"], command["target_id"]), ("same/-1", "m2"))
        self.record_card_play(command)
        self.peer["player"].update(hand_ready=False, hand=[])
        choose = dict(kind="choose_cards", selection_type="Deck", early_finish=True,
                      min=0, max=1, selected_ids=[], instance_ids=["same"])
        self.peer.update(selection="Deck", selection_cards=[dict(skill, card_id="same")],
                         decision_id="pick", actions=[choose])
        self.sync()
        self.write("ack", dict(request_id=command["request_id"], status="submitted"))
        result = await pending
        self.assertEqual((result["status"], result["reason"]), ("partial", "selection_required"))
        self.assertEqual((result["submitted_count"], result["observed_count"]), (1, 1))
        self.assertEqual(result["receipts"][0]["observation_seq"], 2)
        self.assertTrue(result["decision_ready"])
        self.assertEqual(result["actions"]["choose_cards"], [dict(ref="choose_cards", selection_type="Deck",
                          early_finish=True, min=0, max=1, selected_ids=[], instance_ids=["i1"])])
        self.assertEqual(result["self"]["hand_count"], 0)
        self.assertEqual(result["selection_cards"], [dict(skill, instance_id="i1")])
        self.assertNotIn("careercard_17", result["definitions"])
        shown = result["inactive"]["skills"][0]
        self.assertEqual((shown["id"], shown["effect"]), ("careercard_17", "抽牌"))
        self.assertNotIn("instance_id", shown)
        del skill["effect"]
        self.sync()
        missing = await self.call("get_state")
        self.assertIn("Description", missing["definitions"]["careercard_17"])

    @with_session
    async def test_status_limits_and_changes_use_only_the_current_frame(self):
        self.battle()
        flow = dict(definition_id="buff_flow", stacks=0)
        weak = dict(definition_id="buff_weak", stacks=2)
        toxin = dict(definition_id="buff_toxin", stacks=1)
        self.peer["player"]["statuses"] = [dict(flow, name="心流", type="特性", effect=None, upper_bound=9999)]
        self.peer.update(allies=[dict(statuses=None), dict(statuses=[])],
                         enemies=[dict(statuses=[dict(flow, upper_bound=9999, name="异名", effect="实时",
                                                     reduce_per_turn=1, reduce_per_use=2, reduce_per_attacked=3)])])
        hp = dict(instance_id="m1", hp_before=10, hp=8, hp_delta=-2, shield_before=0, shield=0, shield_delta=0,
                  statuses_before=[weak], statuses=[flow])
        shield = dict(instance_id="m2", hp_before=8, hp=8, hp_delta=0, shield_before=0, shield=2, shield_delta=2,
                      statuses_before=[toxin], statuses=[toxin])
        unknown = dict(instance_id="m3", statuses_before=None, statuses=[])
        duplicate = dict(instance_id="m4", statuses_before=[toxin, toxin], statuses=[toxin])
        event = dict(seq=1, event="visible_change", round=2, stage="player", elapsed_ms=500,
                     evidence="host_snapshot", change_source="unknown", changes=[hp, shield, unknown, duplicate])
        self.host["events"] = [event, dict(seq=2, event="observed", round=2, changes=[shield])]
        self.sync()
        history = await self.call("get_history", details=True, round=2)
        state = await self.call("get_state", raw=True)
        fields = state["status_fields"]
        self.assertEqual(fields["units"][:4], ["name", "stacks", "cap", "decay"])
        self.assertEqual(state["self"]["statuses"], [["心流", 0, 9999]])
        self.assertEqual(dict(zip(fields["units"], state["enemies"][0]["statuses"][0])),
                         dict(flow, name="异名", cap=9999, effect="实时", decay=1, reduce_per_use=2, reduce_per_attacked=3))
        self.assertEqual(state["allies"], self.peer["allies"])
        self.assertEqual(fields["definitions"][0], "id")
        self.assertEqual(state["statuses"]["心流"][0], "buff_flow")
        self.assertIn("buff_weak", [rule[0] for rule in state["statuses"].values()])
        self.assertEqual(state["recent_events"][0], dict(seq=1, event="visible_change", round=2, source="host", changes=[
            dict(instance_id="m1", hp=8, hp_delta=-2, status_changes={"buff_weak": [2, None], "buff_flow": [None, 0]}),
            dict(instance_id="m2", shield=2, shield_delta=2), unknown, duplicate]))
        self.assertEqual(state["recent_events"][1], history["events"][1])
        self.assertEqual(history["events"], [dict(row, source="host") for row in self.host["events"]])
        self.assertEqual(await self.call("get_state", raw=True), state)
        self.assertEqual(await self.call("get_history", details=True, round=2), history)
        for status in (dict(flow, upper_bound=10), flow):
            self.peer["enemies"][0]["statuses"] = [status]
            self.sync()
            changed = await self.call("get_state", raw=True)
            self.assertNotIn("cap", changed["status_fields"]["definitions"])
            self.assertEqual(changed["self"]["statuses"], [["心流", 0, 9999]])
            enemy = dict(zip(changed["status_fields"]["units"], changed["enemies"][0]["statuses"][0]))
            self.assertEqual(enemy.get("cap"), status.get("upper_bound"))

    @with_session
    async def test_resume_uses_host_floor_with_local_resources(self):
        self.host.update(phase="map", floor=6, player={"money": 45})
        self.peer.update(phase="map", floor=0, player={"money": 13})
        self.sync()
        before = await self.call("get_state", raw=True)
        self.assertEqual(before["floor"], 6)
        self.assertEqual(before["self"]["money"], 13)
        self.host["floor"] = self.peer["floor"] = 7
        self.sync()
        self.assertEqual((await self.call("get_state"))["floor"], 7)

    @with_session
    async def test_previous_battle_is_scoped_to_this_run(self):
        for seat in self.peer, self.host:
            seat.update(battle_number=2, battle_id="run1-2", in_battle=True, phase="battle")
        self.sync()
        self.write("battle-1-host", dict(run_id="run1", battle_id="run1-1", seat="host",
                                       events=[dict(round=1, seq=1), dict(round=2, seq=2)]))
        self.write("battle-1-companion", dict(run_id="old", battle_id="old-1", seat="companion",
                                            events=[dict(round=2, seq=7)]))
        past = await self.call("get_history", details=True, battle_number=1, round=2)
        self.assertEqual(past["events"], [dict(round=2, seq=2, source="host")])
        self.assertEqual(past["missing_seats"], ["companion"])
        self.assertEqual((await self.call("get_history", details=True))["events"], [])
        self.assertEqual((await self.call("get_history", details=True, battle_number=3))["status"], "unavailable")

        for seat in self.peer, self.host:
            seat.update(run_id="reconnected", adventure_id="run1", resumed_battles=1)
        self.sync()
        restored = await self.call("get_history", details=True, battle_number=1, round=2)
        self.assertEqual(restored["run_id"], "reconnected")
        self.assertEqual(restored["events"], past["events"])
        self.assertEqual(restored["missing_seats"], ["companion"])

    @with_session
    async def test_read_wait_history_and_disconnect(self):
        tools = {t.name: t for t in (await self.client.list_tools()).tools}
        self.assertIn("raw", tools["get_state"].input_schema["properties"])
        self.assertEqual(tools["get_screenshot"].input_schema["properties"], {})
        self.assertIn("act", tools)
        self.assertNotIn("choose_encounter", tools)
        self.assertGreater((await self.call("lookup_game", query="检定"))["total"], 0)
        lookup = await self.call("lookup_game", query="careercard_2")
        self.assertEqual(lookup["results"][0]["name"], "可食用厄运")
        self.assertTrue(any(r["kind"] == "规则" and "整除 5" in r["Description"] for r in lookup["results"]))
        self.battle()
        self.peer["player"]["statuses"] = [dict(definition_id="buff_flow", stacks=4)]
        self.host.update(actions=[dict(kind="play_card", instance_id="h1")],
                         events=[dict(seq=1, round=1, event="submitted", elapsed_ms=200, instance_id="h1")])
        self.sync()
        claim = await self.call("get_state")
        self.assertEqual((claim["next"], claim["seat_available"], claim["actions"]), ("claim", True, {}))
        self.assertTrue({"self", "host", "statuses", "status_fields", "recent_events", "definitions"}.isdisjoint(claim))
        before = await self.call("get_state", raw=True)
        self.assertEqual(before["revision"], claim["revision"])
        self.assertNotIn("raw", before)
        self.assertNotIn("hand", before["host"])
        self.assertNotIn("definitions", before)
        flow = dict(zip(before["status_fields"]["definitions"], before["statuses"]["心流"]))
        self.assertEqual((flow["type"], flow["rarity"]), ("特性", 3))
        self.assertEqual(before["status_fields"]["units"], ["name", "stacks"])
        self.assertEqual(before["self"]["statuses"], [["心流", 4]])
        for _ in range(10):
            self.assertEqual(await self.call("get_state", raw=True), before)
        self.assertEqual({f.name for f in self.root.iterdir()}, {"companion.json", "host.json"})
        waiter = asyncio.create_task(self.call("wait_for_change", after_revision=before["revision"], timeout_seconds=2))
        await asyncio.sleep(0.1)
        self.host["events"].extend([dict(seq=2, round=1, event="observed", submission_seq=1),
                                    dict(seq=3, round=2, event="submitted", elapsed_ms=350, instance_id="h1")])
        self.sync()
        after = await waiter
        self.assertFalse(after["timed_out"])
        self.assertEqual([e["seq"] for e in after["recent_events"]], [2, 3])
        self.assertEqual([e["seq"] for e in (await self.call("get_history", details=True, round=1))["events"]], [1, 2])
        os.utime(self.root / "host.json", (time.time() - 10,) * 2)
        lost = await self.call("get_state")
        self.assertIsNone(lost["host"])
        self.assertFalse(lost["connected"])
        self.assertEqual(lost["actions"], {})
        self.host.update(run_id="run2", events=[])
        self.sync()
        self.assertFalse((await self.call("get_state"))["connected"])
        self.assertEqual((await self.call("get_history", details=True))["events"], [])

    @with_session
    async def test_stats_follow_local_panel_and_build_without_repeating_unchanged_values(self):
        stats = {"魔力": [19, 99], "精神": [40, 40], "感知": [39, 39], "幸运": [21, 30]}
        self.peer.update(phase="shop", decision_id="shop", actions=[dict(kind="leave_shop")])
        self.peer["player"].update(stats=stats, current_build=dict(attributes=["Wisdom", "Perceive"]))
        self.host["player"].update(stats={"魔力": [3, 20]}, money=30)
        self.sync()
        state = await self.claim()
        self.assertEqual(state["self"]["stats"], stats)
        self.assertNotIn("stats", state["host"])
        for details in (False, True):
            build = await self.call("get_build", details=details)
            self.assertEqual(build["stats"], stats)
            self.assertEqual(build["current_build"]["attributes"], ["Wisdom", "Perceive"])
        self.host["player"]["money"] -= 10
        self.sync()
        delta = await self.call_wire(self.client, "wait_for_change", after_revision=state["revision"], timeout_seconds=1)
        self.assertNotIn("stats", delta.get("self", {}))
        stats["魔力"][0] = 20
        self.sync()
        update = await self.call_wire(self.client, "wait_for_change", after_revision=delta["revision"], timeout_seconds=1)
        self.assertEqual(update["self"]["stats"], stats)

    @with_session
    async def test_battle_hints_distinguish_native_previews_from_damage_at_use(self):
        self.battle()
        card = dict(instance_id="a2", definition_id="Crowdfundingcard_67", name="悲悯", cost=1,
                    effect="当前为50，当前为25。")
        self.peer["player"].update(hand=[card], max_hp=100)
        self.peer["actions"] = [dict(kind="end_turn")]
        boss = dict(instance_id="m1", hp=91, max_hp=200, statuses=[])
        self.peer["enemies"] = [boss, dict(instance_id="m2", hp=23, max_hp=60)]
        self.sync()
        initial = await self.claim()
        self.assertNotIn("hints", initial)

        targets = ["m1", "m2"]
        offer = dict(kind="play_card", instance_id="a2", definition_id=card["definition_id"], targets=targets)
        self.peer.update(decision_id="d2", actions=[offer])
        boss["statuses"] = [dict(definition_id="SpecialBuff_HJE_AbsoluteShield", name="结构防护", stacks=1)]
        self.sync()
        state = await self.call("wait_for_change", after_revision=initial["revision"], timeout_seconds=0)
        play, = state["actions"]["play_card"]
        self.assertEqual((play["effect"], play["targets"]), (card["effect"], targets))
        hints = "".join(state["hints"])
        self.assertIn("按所选目标重算", hints)
        self.assertIn("基础自伤", hints)
        self.assertIn("最后一层复活时会移除限伤", hints)

        boss["hp"] = 75
        self.sync()
        update = await self.call("wait_for_change", after_revision=state["revision"], timeout_seconds=0)
        self.assertNotIn("hints", update)
        boss["statuses"] = []
        self.sync()
        current = await self.call("get_state")
        self.assertNotIn("结构防护", "".join(current["hints"]))

    @with_session
    async def test_chaos_keeps_base_zero_local_to_offer_and_identifies_only_the_exact_relic(self):
        self.battle()
        card = dict(definition_id="card_1", cost=0, required_power=0, effect="造成5点伤害。")
        self.peer["player"].update(statuses=[dict(definition_id="buff_chaos", name="混乱", stacks=1)],
                                   hand=[dict(card, instance_id=i) for i in ("a2", "a3")])
        self.peer["actions"].append(dict(kind="play_card", instance_id="a3", targets=["m1"], base_zero=True))
        self.sync()
        state = await self.claim()
        first, second = state["actions"]["play_card"]
        self.assertNotIn("base_zero", first)
        self.assertTrue(second["base_zero"])
        self.assertIn("base_zero", "".join(state["hints"]))
        sale = dict(kind="sell_relic", instance_id="item", price=70, definition_id="relic_35", name="死灵之书")
        self.peer.update(in_battle=False, phase="map", decision_id="map", actions=[sale])
        self.sync()
        self.assertNotIn("relic_63", "".join((await self.call("get_state"))["hints"]))
        sale["definition_id"] = "relic_63"
        self.sync()
        state = await self.call("get_state")
        self.assertIn("sell_relic", "".join(state["hints"]))
        self.assertEqual(state["actions"]["sell_relic"][0]["price"], 70)
        self.assertFalse((self.root / "command.json").exists())

    @with_session
    async def test_battle_keeps_local_hand_and_build_lookup_without_teammate_draws(self):
        self.battle()
        skill = dict(definition_id="careercard_17", play_blocked_reason="skill_only")
        hand = [dict(instance_id="a2", definition_id="card_2", cost=1, required_power=2),
                dict(skill, instance_id="a3", cost=None, required_power=None)]
        build = dict(deck=[dict(definition_id="card_3"), skill],
                     relics=[dict(definition_id="relic_35", instance_id=i) for i in ("first", "second")])
        self.peer["player"].update(hand=hand, current_build=build, starting_build=dict(deck=[]))
        self.peer["enabled_packs"] = [dict(definition_id="cardpack_1")]
        self.host["player"].update(hp=24, shield=6, hand_ready=True, pending_cards=0,
                                   current_build=dict(deck=self.host["player"]["hand"]))
        self.sync()
        state = await self.claim()
        self.assertEqual(state["host"], dict(hp=24, shield=6))
        self.assertEqual(state["self"]["hand_count"], 2)
        self.assertIsNone(state["inactive"]["hand"][0]["cost"])
        self.assertEqual(state["inactive"]["hand"][0]["play_blocked_reason"], "skill_only")
        self.assertEqual(state["self"]["equipped_relics"], [dict(definition_id="relic_35")] * 2)
        self.assertEqual((await self.call("get_build", details=True))["current_build"]["relics"], build["relics"])
        self.assertNotIn("current_build", state["self"])
        self.assertNotIn("starting_build", state["self"])
        self.assertNotIn("card_3", state["definitions"])
        self.assertEqual(state["actions"]["play_card"], [dict(ref="c1", slot=1, id="card_2", name="魔能屏障",
                                                             targets=["m1"], cost=1, required_power=2)])
        attempted_skill = await self.submit(decision_id="d1",
                                          action=dict(kind="play_card", instance_id="a3"))
        self.assertEqual(attempted_skill["status"], "rejected")
        self.assertFalse((self.root / "command.json").exists())
        self.assertEqual(await self.call("get_build", details=True), dict(
            run_id="run1", seat="companion", current_build=build, starting_build=dict(deck=[]),
            enabled_packs=self.peer["enabled_packs"]))
        self.host["player"]["hand"].append(dict(definition_id="card_4"))
        self.sync()
        waiting = await self.call("wait_for_change", after_revision=state["revision"], timeout_seconds=0)
        self.assertTrue(waiting["timed_out"])
        self.assertEqual(waiting["revision"], state["revision"])
        self.host["player"]["hp"] -= 1
        self.sync()
        self.assertEqual((await self.call("get_state"))["host"]["hp"], 23)

    @with_session
    async def test_private_card_events_stay_private_in_live_and_archived_history(self):
        self.battle()
        hidden = dict(definition_id="card_1", card_id="hidden-card", instance_id="hidden-instance")
        events = [dict(hidden, seq=1, event="overclock", power_delta=1), dict(hidden, seq=2, event="burned"),
                  dict(seq=3, event="submitted", kind="play_card", request_id="local-request")]
        for side in (self.host, self.peer):
            side.update(events=events, battle_number=2)
            self.write(f"battle-1-{side['seat']}", dict(side, battle_id="run1-1"))
        self.sync()
        state = await self.call("get_state", raw=True)
        self.assertEqual(state["recent_events"][3]["definition_id"], "card_1")
        self.assertNotIn("hidden-", json.dumps(state["recent_events"][:3]))
        for log in ((await self.call("get_history", details=True))["events"],
                    (await self.call("get_history", details=True, battle_number=1))["events"]):
            self.assertEqual([e for e in log if e["source"] == "host"], [
                dict(source="host", seq=1, event="overclock", power_delta=1),
                dict(source="host", seq=2, event="burned"),
                dict(source="host", seq=3, event="submitted", kind="play_card")])
            self.assertEqual([e for e in log if e["source"] == "companion"],
                             [dict(e, source="companion") for e in events])

    @with_session
    async def test_damage_effect_resolves_without_attributing_replayed_hit(self):
        self.battle()
        self.host["events"] = [dict(seq=1, event="damage", source_id="e0", target_id="self",
                                    amount=6, effect_id="burningcard_2")]
        self.peer["events"] = [dict(seq=1, event="hit_display", source_id="e0", target_id="self",
                                    amount=6, effect_id="unknown")]
        self.sync()
        state = await self.call("get_state", raw=True)
        self.assertIn("burningcard_2", state["definitions"])
        self.assertNotIn("missing", state)
        self.assertEqual([e["effect_id"] for e in state["recent_events"]], ["burningcard_2"])
        self.assertEqual((await self.call("get_history", details=True))["events"][-1]["effect_id"], "unknown")

    @with_session
    async def test_finish_event_while_other_seat_joins_battle(self):
        self.host.update(in_battle=True, phase="battle", stage="joining", battle_id="run1-1")
        end = dict(kind="choose_option", instance_id="-24")
        self.peer.update(phase="event", decision_id="event", actions=[end])
        self.sync()
        state = await self.claim()
        self.assertFalse(state["synced"])
        self.assertIsNone(state["host"])
        self.assertNotIn("messages", state)
        self.assertEqual((await self.call("send_message", text="等待"))["status"], "rejected")
        self.assertEqual(state["actions"], dict(choose_option=[dict(ref="v1")]))
        pending = asyncio.create_task(self.submit(decision_id="event", action=end))
        request = await self.take()
        self.assertEqual(request["kind"], "choose_option")
        self.peer.update(phase="adventure", actions=[], waiting_for_team=True)
        self.sync()
        self.write("ack", dict(request_id=request["request_id"], status="submitted"))
        reply = await pending
        self.assertEqual(reply["status"], "submitted")
        self.assertTrue(reply["waiting_for_team"])
        self.assertEqual(reply["actions"], {})
        self.assertIsNone(reply["host"])
        self.host["connected"] = False
        self.sync()
        self.assertFalse((await self.call("get_state"))["connected"])

    @with_session
    async def test_restart_requires_explicit_consent_in_same_battle(self):
        self.battle()
        consent = dict(kind="consent_restart")
        end_turn = dict(kind="end_turn")
        self.peer.update(actions=[end_turn, consent])
        self.sync()
        self.assertEqual((await self.claim())["actions"], dict(other=["end_turn"]))
        self.host.update(restart_requested=True, battle_id="previous-fight")
        self.sync()
        other = await self.call("get_state")
        self.assertNotIn("restart_requested", other)
        self.assertEqual(other["actions"], dict(other=["end_turn"]))
        self.host.update(battle_id="b1")
        self.sync()
        current = await self.call("get_state")
        self.assertTrue(current["restart_requested"])
        self.assertEqual(current["actions"], dict(other=["end_turn", "consent_restart"]))
        self.assertFalse((self.root / "command.json").exists())

        self.host["restart_requested"] = False
        self.sync()
        denied = await self.submit(decision_id="d1", action=consent)
        self.assertEqual(denied["status"], "rejected")
        self.assertFalse((self.root / "command.json").exists())
        self.host["restart_requested"] = True
        self.sync()
        pending = asyncio.create_task(self.submit(decision_id="d1", action=consent))
        request = await self.take()
        self.assertEqual(request["kind"], "consent_restart")
        self.write("ack", dict(request_id=request["request_id"], status="submitted"))
        self.assertEqual((await pending)["status"], "submitted")
        self.assertEqual((await self.submit(decision_id="d1", action=consent))["status"], "stale")
        self.assertFalse((self.root / "command.json").exists())

    @with_session
    async def test_end_turn_returns_when_local_player_finishes_unless_wait_requested(self):
        self.battle()
        await self.claim()
        end = dict(kind="end_turn")
        for decision, wait_ms in (("default", None), ("explicit", 5000)):
            with self.subTest(decision=decision):
                self.peer.update(decision_id=decision, actions=[end], round=2)
                self.peer["player"]["ended"] = False
                self.sync()
                await self.call("get_state")
                pending = asyncio.create_task(self.submit(decision, action=end, wait_ms=wait_ms))
                command = await self.take()
                self.assertEqual(command["kind"], "end_turn")
                self.peer.update(decision_id=None, actions=[])
                self.peer["player"]["ended"] = True
                self.sync()
                self.write("ack", dict(request_id=command["request_id"], status="submitted"))
                if wait_ms:
                    await asyncio.sleep(0.08)
                    self.assertFalse(pending.done())
                    self.peer.update(decision_id="new-round", actions=[end], round=3)
                    self.peer["player"]["ended"] = False
                    self.sync()
                result = await asyncio.wait_for(pending, timeout=1)
                self.assertEqual(result["status"], "submitted")
                if wait_ms:
                    self.assertEqual((result["next"], result["decision_id"]), ("act", "new-round"))
                else:
                    self.assertEqual((result["next"], result["self"]["ended"]), ("wait", True))
                self.assertFalse((self.root / "command.json").exists())

    @with_session
    async def test_single_stale_end_turn_returns_current_round_without_retry(self):
        self.battle()
        end = dict(kind="end_turn")
        self.peer.update(actions=[end])
        await self.claim()
        for status, wait_ms, reopened in (("stale", None, "d2"), ("rejected", 5000, "d3"), ("stale", None, None)):
            with self.subTest(status=status, reopened=reopened):
                decision = self.peer["decision_id"]
                pending = asyncio.create_task(self.submit(decision, action=end, wait_ms=wait_ms))
                command = await self.take()
                if reopened:
                    self.peer.update(decision_id=reopened, actions=[dict(kind="play_card", instance_id="drawn"), end])
                    self.sync()
                self.write("ack", dict(request_id=command["request_id"], status=status))
                result = await asyncio.wait_for(pending, timeout=1)
                self.assertEqual(result["status"], status)
                self.assertEqual((result["next"], result["decision_id"]), ("act" if reopened else "wait", reopened))
                self.assertFalse((self.root / "command.json").exists())

    @with_session
    async def test_end_turn_waits_for_forced_choice_before_personal_completion(self):
        self.battle()
        self.peer.update(actions=[dict(kind="end_turn")])
        self.peer["player"].update(ended=False, hand_ready=True)
        await self.claim()
        pending = asyncio.create_task(self.call("act", decision_id="d1", steps=["end_turn"]))
        command = await self.take()
        self.peer.update(decision_id=None, actions=[])
        self.sync()
        self.write("ack", dict(request_id=command["request_id"], status="submitted"))
        await asyncio.sleep(0.08)
        self.assertFalse(pending.done())
        choice = dict(kind="choose_cards", selection_type="Throw", min=1, max=1, instance_ids=["a2"])
        self.peer.update(decision_id="discard", actions=[choice], selection="Throw")
        self.sync()
        result = await asyncio.wait_for(pending, timeout=1)
        self.assertEqual((result["status"], result["next"], result["decision_id"]), ("submitted", "act", "discard"))
        self.assertEqual(result["actions"]["choose_cards"][0]["min"], 1)
        self.assertFalse((self.root / "command.json").exists())

    @with_session
    async def test_end_emote_queues_after_ack_before_next_round(self):
        self.battle()
        self.peer.update(actions=[dict(kind="end_turn")], emotes=[dict(instance_id="wave", name="挥手")])
        self.sync()
        await self.claim()
        pending = asyncio.create_task(self.call("act", decision_id="d1", steps=["end_turn"], end_emote="挥手"))
        command = await self.take()
        self.assertEqual(command["kind"], "end_turn")
        self.assertFalse((self.root / "command.send_emote.json").exists())
        self.peer.update(decision_id=None, actions=[], stage="enemy")
        self.sync()
        self.write("ack", dict(request_id=command["request_id"], status="submitted"))
        wave = await self.take("command.send_emote.json")
        self.assertEqual((wave["instance_id"], wave["round"], wave["in_battle"]), ("wave", 2, True))
        self.assertFalse(pending.done())
        self.peer.update(round=3, stage="player", decision_id="d2", actions=[dict(kind="end_turn")])
        self.sync()
        result = await pending
        self.assertEqual(result["receipts"][0]["end_emote"], "queued")
        self.assertEqual(result["decision_id"], "d2")
        self.assertFalse((self.root / "command.send_emote.json").exists())

    @with_session
    async def test_end_emote_never_delays_or_replays_a_stale_turn(self):
        self.battle()
        await self.claim()
        for case in ("stale", "changed", "late", "duplicate", "by_id"):
            with self.subTest(case=case):
                buttons = [dict(instance_id="1", name="挥手"), dict(instance_id="2", name="挥手")]
                self.peer.update(decision_id=case, actions=[dict(kind="end_turn")], emotes=buttons, round=2)
                self.sync()
                await self.call("get_state")
                choice = "挥手" if case == "duplicate" else dict(instance_id="2")
                pending = asyncio.create_task(self.call("act", decision_id=case, steps=["end_turn"],
                                                        end_emote=choice, wait_ms=0))
                command = await self.take()
                if case == "changed":
                    buttons[1]["name"] = "加油"
                if case == "late":
                    self.peer["round"] = 3
                self.peer.update(actions=[], decision_id=None)
                self.sync()
                status = "stale" if case == "stale" else "submitted"
                self.write("ack", dict(request_id=command["request_id"], status=status))
                result = await pending
                self.assertEqual(result["status"], status)
                if case == "by_id":
                    self.assertEqual((await self.take("command.send_emote.json"))["instance_id"], "2")
                else:
                    self.assertFalse((self.root / "command.send_emote.json").exists())
                    self.assertEqual(result["receipts"][0].get("end_emote"), None if case == "stale" else "skipped")

    @with_session
    async def test_emote_without_chat_or_consuming_battle_decision(self):
        self.battle()
        self.peer["emotes"] = [dict(instance_id="wave", name="挥手")]
        self.sync()
        self.assertEqual((await self.call("get_state", raw=True))["emotes"], [])
        wave = dict(instance_id="wave")
        self.assertEqual((await self.call("send_emote", emote=wave))["status"], "rejected")
        state = await self.claim()
        self.assertEqual(state["emotes"], ["挥手"])
        invalid = await self.client.call_tool("send_emote", {"emote": wave | {"text": "进攻"}})
        self.assertTrue(invalid.is_error)
        self.assertEqual((await self.call("send_emote", emote=dict(instance_id="unlisted")))["status"], "stale")
        result = await self.call("send_emote", emote=wave)
        self.assertEqual(result["status"], "queued")
        self.assertEqual(result["decision_id"], state["decision_id"])
        request = await self.take("command.send_emote.json")
        self.assertEqual(request["kind"], "send_emote")
        self.assertNotIn("text", request)
        self.peer.update(emotes=[], recent_emotes=[dict(source="companion", name="挥手", seq=1)])
        self.sync()
        after = await self.call("get_state")
        self.assertEqual(after["recent_emotes"], self.peer["recent_emotes"])
        self.assertEqual(after["decision_id"], state["decision_id"])
        self.assertNotIn("messages", after)
        self.assertEqual((await self.call("send_message", text="进攻"))["status"], "rejected")
        self.assertEqual((await self.call("send_emote", emote=wave))["status"], "stale")
        self.assertFalse((self.root / "command.json").exists())

    @with_session
    async def test_chat_emote_and_ready_are_independent_when_no_delivery_arrives(self):
        self.peer.update(decision_id="ready-now", actions=[dict(kind="ready")],
                         emotes=[dict(instance_id="wave", name="挥手")])
        self.sync()
        state = await self.claim()
        message = await self.call("send_message", text="出发吧")
        self.assertEqual(message["status"], "queued")
        self.assertEqual(message["decision_id"], state["decision_id"])
        pending = asyncio.create_task(self.submit(decision_id=state["decision_id"],
                                                action=dict(kind="ready")))
        ready = await self.take()
        wave = await self.call("send_emote", emote=dict(instance_id="wave"))
        self.assertEqual(wave["status"], "queued")
        self.assertIsNone(wave["decision_id"])
        duplicate = await self.call("send_emote", emote=dict(instance_id="wave"))
        self.assertEqual(duplicate["reason"], "send_emote_pending")
        self.assertEqual((await self.call("send_message", text="重复"))["reason"], "send_message_pending")
        self.write("ack", dict(request_id=ready["request_id"], status="submitted"))
        self.assertEqual((await pending)["status"], "submitted")
        self.assertEqual((await self.take("command.send_message.json"))["text"], "出发吧")
        command = await self.take("command.send_emote.json")
        self.assertEqual(command["instance_id"], "wave")
        self.assertEqual(wave, dict(message, decision_id=None))

    @with_session
    async def test_wait_for_decision_wakes_for_friendly_emote_but_not_own(self):
        state = await self.claim()
        self.peer["recent_emotes"] = [dict(source="companion", name="挥手", seq=1)]
        self.sync()
        own = await self.call("wait_for_change", after_revision=state["revision"],
                              timeout_seconds=0, until_decision=True)
        self.assertTrue(own["timed_out"])
        self.peer["recent_emotes"].append(dict(source="host", name="开心", seq=2))
        self.sync()
        other = await self.call("wait_for_change", after_revision=own["revision"],
                                timeout_seconds=0, until_decision=True)
        self.assertFalse(other["timed_out"])
        self.assertEqual(other["recent_emotes"][-1]["name"], "开心")
        self.host["messages"].append(dict(source="host", seq=1, text="出发吧"))
        self.sync()
        await self.call("get_state")
        (self.root / "host.json").unlink()
        self.write("companion", self.peer | {"recent_emotes": []})
        missing = await self.call("get_state")
        self.assertFalse(missing["connected"])
        self.sync()
        restored = await self.call("wait_for_change", after_revision=missing["revision"],
                                   timeout_seconds=0, until_decision=True)
        self.assertTrue(restored["timed_out"])

    @with_session
    async def test_chat_and_takeover(self):
        state = await self.claim()
        result = await self.call("send_message", text="接下来怎么分工？")
        self.assertEqual(result["status"], "queued")
        request = await self.take("command.send_message.json")
        self.assertEqual(request["text"], "接下来怎么分工？")
        self.host["messages"].append(dict(seq=1, source="companion", text=request["text"]))
        self.sync()
        wait = await self.call("wait_for_change", after_revision=state["revision"], timeout_seconds=0.15)
        self.assertTrue(wait["timed_out"])
        self.host["floor"] = 1
        self.sync()
        filtered = await self.call("wait_for_change", after_revision=state["revision"], timeout_seconds=0,
                                   until_decision=True)
        self.assertTrue(filtered["timed_out"])
        self.assertGreater(filtered["revision"], state["revision"])
        self.host["messages"].append(dict(seq=2, source="host", text="我来防御"))
        self.sync()
        incoming = await self.call("wait_for_change", after_revision=filtered["revision"], timeout_seconds=0,
                                   until_decision=True)
        self.assertFalse(incoming["timed_out"])
        self.assertEqual(incoming["messages"][-1], self.host["messages"][-1])
        for _ in range(2):
            chat = await self.call("wait_for_change", after_revision=state["revision"], timeout_seconds=0)
            self.assertFalse(chat["timed_out"])
            self.assertEqual(chat["messages"], self.host["messages"][1:])
        self.assertEqual((await self.call("get_state"))["messages"], self.host["messages"])
        self.host.update(in_battle=True)
        self.sync()
        self.assertEqual((await self.call("send_message", text="迟到"))["status"], "rejected")
        self.battle()
        self.assertNotIn("messages", await self.call("send_message", text="战斗中"))
        self.peer.update(manual=True, owner=None)
        self.sync()
        self.assertFalse((await self.call("get_state"))["seat_available"])
        self.assertEqual((await self.call("claim_seat"))["status"], "rejected")
        self.assertFalse((self.root / "command.json").exists())

    @with_session
    async def test_only_own_offer_once_and_release(self):
        self.battle()
        await self.claim()
        card = dict(kind="play_card", instance_id="a2", target_id="m1")
        for change, status in [({"instance_id": "h1"}, "rejected"), ({"target_id": "gone"}, "stale")]:
            response = await self.submit(decision_id="d1", action=card | change)
            self.assertEqual(response["status"], status)
        invalid = await self.client.call_tool("act", {"decision_id": "d1", "steps": [dict(ref="c1", text="!")]})
        self.assertTrue(invalid.is_error)
        self.assertFalse((self.root / "command.json").exists())
        pending = asyncio.create_task(self.submit(decision_id="d1", action=card))
        request = await self.take()
        self.assertEqual({k: request[k] for k in card}, card)
        self.write("ack", dict(request_id=request["request_id"], status="submitted"))
        self.assertEqual((await pending)["status"], "submitted")
        self.assertEqual((await self.submit(decision_id="d1", action=card))["status"], "stale")
        self.assertFalse((self.root / "command.json").exists())
        self.peer.update(decision_id="d2", actions=[dict(kind="choose_cards", min=2, max=2, instance_ids=["a", "b"])])
        self.sync()
        failed = await self.submit(decision_id="d2", action=dict(kind="choose_cards", instance_ids=["a", "a"]))
        self.assertEqual(failed["status"], "rejected")
        pending = asyncio.create_task(self.call("release_seat"))
        request = await self.take()
        self.assertEqual(request["kind"], "release_seat")
        self.peer.update(owner=None)
        self.sync()
        self.write("ack", dict(request_id=request["request_id"], status="ok"))
        self.assertFalse((await pending)["seat_claimed"])
        self.assertFalse((self.root / "heartbeat.json").exists())

    @with_session
    async def test_card_ending_own_turn_does_not_wait_for_other_player(self):
        self.battle()
        await self.claim()
        play = dict(kind="play_card", instance_id="a2", target_id="m1")
        pending = asyncio.create_task(self.submit(decision_id="d1", action=play))
        request = await self.take()
        self.record_card_play(request)
        self.peer.update(decision_id=None, actions=[])
        self.peer["player"]["ended"] = True
        self.sync()
        self.write("ack", dict(request_id=request["request_id"], status="submitted"))
        # The stage is still 'player' because the host is playing.
        result = await asyncio.wait_for(pending, timeout=1)
        self.assertEqual(result["status"], "submitted")
        self.assertTrue(result["self"]["ended"])
        self.assertFalse(result["decision_ready"])

    @with_session
    async def test_submit_action_returns_newly_drawn_candidate(self):
        self.battle()
        card = dict(instance_id="a2", definition_id="card_1", name="法杖敲头", effect="造成5点伤害。")
        self.peer["player"].update(hand_ready=True, hand=[card])
        self.sync()
        before = await self.claim()
        self.assertTrue(before["decision_ready"])
        pending = asyncio.create_task(self.call_wire(self.client, "act", decision_id="d1",
                                                     steps=[dict(ref="c1", target="m1")]))
        request = await self.take()
        self.assertEqual((request["kind"], request["instance_id"]), ("play_card", "a2"))
        end_turn = dict(kind="end_turn")
        self.peer.update(decision_id="drawing", actions=[end_turn])
        self.peer["recent_emotes"] = [dict(source="host", seq=1, name="挥手")]
        self.peer["player"].update(hand_ready=False, hand=[])
        self.sync()
        self.write("ack", dict(request_id=request["request_id"], status="submitted"))

        # The snapshot can already offer end turn while a drawn card is still opening.
        await asyncio.sleep(0.15)
        self.record_card_play(request)
        # Identical event numbers on the other seat are independent evidence.
        self.host["events"] = [
            dict(seq=2, round=2, event="observed", submission_seq=1, kind="play_card"),
            dict(seq=3, round=2, event="visible_change", changes=[dict(instance_id="m1", hp=15, hp_delta=-5)]),
        ]
        self.peer["enemies"] = [dict(instance_id="m1", hp=15)]
        drawn = dict(kind="play_card", instance_id="drawn", targets=["m1"])
        self.peer.update(decision_id="drawn", actions=[drawn, end_turn])
        self.peer["player"]["hand_ready"] = True
        self.sync()
        wire = await pending
        self.assertTrue({"submitted_count", "observed_count"}.isdisjoint(wire))
        self.assertTrue({"step", "status", "effect_status", "name"}.isdisjoint(wire["receipts"][0]))
        self.assertEqual(wire["receipts"][0]["submission_seq"], 1)
        self.assertEqual([(e["source"], e["seq"]) for e in wire["recent_events"]], [("host", 2)])
        self.assertEqual(wire["enemies"][0]["hp"], 15)
        history = (await self.call("get_history", details=True))["events"]
        self.assertIn(("host", 3), [(e["source"], e["seq"]) for e in history])
        self.assertIn(("companion", 2), [(e["source"], e["seq"]) for e in history])
        result = self.apply_delta(before, wire)
        self.assertEqual(result["status"], "submitted")
        self.assertEqual((result["submitted_count"], result["observed_count"]), (1, 1))
        self.assertEqual(result["receipts"][0]["name"], card["name"])
        self.assertEqual((result["receipts"][0]["status"], result["receipts"][0]["step"]), ("submitted", 1))
        self.assertNotIn("request_id", result["receipts"][0])
        self.assertEqual((result["receipts"][0]["effect_status"], result["receipts"][0]["observation_seq"]), ("observed", 2))
        self.assertTrue(result["decision_ready"])
        self.assertEqual((result["decision_id"], result["actions"]), ("drawn", dict(play_card=[dict(ref="c1", targets=["m1"])], other=["end_turn"])))
        self.assertFalse((self.root / "command.json").exists())

    @with_session
    async def test_submit_action_wait_timeout_preserves_receipt(self):
        self.battle()
        await self.claim()
        play = dict(kind="play_card", instance_id="a2", target_id="m1")
        pending = asyncio.create_task(self.submit(decision_id="d1", action=play, wait_ms=20))
        request = await self.take()
        self.assertEqual((request["kind"], request["instance_id"]), ("play_card", "a2"))
        self.record_card_play(request)
        end_turn = dict(kind="end_turn")
        self.peer.update(decision_id="drawing", actions=[end_turn])
        self.peer["player"]["hand_ready"] = False
        self.sync()
        self.write("ack", dict(request_id=request["request_id"], status="submitted"))

        result = await pending
        self.assertEqual((result["status"], result["receipts"][0]["observation_seq"]), ("submitted", 2))
        self.assertFalse(result["decision_ready"])
        self.assertEqual((result["decision_id"], result["actions"]), ("drawing", {}))
        self.assertFalse((self.root / "command.json").exists())

    @with_session
    async def test_submit_cards_in_order_and_reject_concurrent_action(self):
        cards = self.card_sequence()
        self.peer["emotes"] = [dict(instance_id="wave", name="挥手")]
        self.sync()
        cards.insert(1, dict(instance_id="a4"))
        _, attack, guard, end_turn = self.peer["actions"]
        remaining_offers = ([attack, guard, end_turn], [attack, end_turn], [end_turn])
        await self.claim()
        pending = asyncio.create_task(self.submit(decision_id="d1", cards=cards))
        for number, (card, remaining) in enumerate(zip(cards, remaining_offers, strict=True), 1):
            command = await self.take()
            self.assertEqual(command["kind"], "play_card")
            if number == 1:
                wave = await self.call("send_emote", emote=dict(instance_id="wave"))
                self.assertEqual(wave["status"], "queued")
                self.assertEqual((await self.take("command.send_emote.json"))["instance_id"], "wave")
            self.assertEqual(command["decision_id"], f"d{number}")
            self.assertEqual(command["instance_id"], card["instance_id"])
            self.assertEqual(command.get("target_id"), card.get("target_id"))
            next_decision = f"d{number + 1}"
            self.peer.update(decision_id=next_decision, actions=remaining)
            self.sync()
            self.write("ack", dict(request_id=command["request_id"], status="submitted"))
            if number == 1:
                concurrent = await self.submit(decision_id=next_decision, action=end_turn)
                self.assertEqual(concurrent["status"], "rejected")
                self.assertFalse((self.root / "command.json").exists())
            if number < len(cards):
                self.record_card_play(command)
                self.sync()

        result = await pending
        self.assertEqual(result["status"], "submitted")
        self.assertEqual(result["submitted_count"], 3)
        self.assertEqual(result["observed_count"], 2)
        self.assertEqual(result["receipts"][-1]["effect_status"], "unknown")
        self.assertNotIn("request_id", result["receipts"][-1])
        self.assertNotIn("ack_ms", result["receipts"][-1])
        self.assertEqual(len(result["receipts"]), 3)
        self.assertEqual((result["decision_id"], result["actions"]), ("d4", dict(other=["end_turn"])))
        replay = await self.submit(decision_id="d1", cards=cards)
        self.assertEqual((replay["status"], replay["submitted_count"], replay["receipts"]), ("stale", 0, []))
        self.assertFalse((self.root / "command.json").exists())

    @with_session
    async def test_submit_cards_returns_candidate_after_final_draw(self):
        self.card_sequence()
        self.peer["actions"][0].pop("targets")
        self.sync()
        await self.claim()
        pending = asyncio.create_task(self.call("act", decision_id="d1", steps=["c1", dict(ref="c2", target="m2")]))
        first = await self.take()
        self.assertEqual((first["decision_id"], first["instance_id"]), ("d1", "a2"))
        self.record_card_play(first)
        self.peer.update(decision_id="d2", actions=self.peer["actions"][1:])
        self.sync()
        self.write("ack", dict(request_id=first["request_id"], status="submitted"))

        last = await self.take()
        self.assertEqual((last["decision_id"], last["instance_id"]), ("d2", "a3"))
        self.assertEqual(last["target_id"], "m2")
        self.record_card_play(last)
        end_turn = dict(kind="end_turn")
        self.peer.update(decision_id="drawing", actions=[end_turn])
        self.peer["player"]["hand_ready"] = False
        self.sync()
        self.write("ack", dict(request_id=last["request_id"], status="submitted"))

        await asyncio.sleep(0.15)
        drawn = dict(kind="play_card", instance_id="drawn", targets=["m1"])
        self.peer.update(decision_id="drawn", actions=[drawn, end_turn])
        self.peer["player"]["hand_ready"] = True
        self.sync()
        result = await pending
        self.assertEqual((result["status"], result["submitted_count"]), ("submitted", 2))
        self.assertEqual([(r["ref"], r["observation_seq"]) for r in result["receipts"]], [("c1", 2), ("c2", 4)])
        self.assertTrue(result["decision_ready"])
        self.assertEqual((result["decision_id"], result["actions"]), ("drawn", dict(play_card=[dict(ref="c1", targets=["m1"])], other=["end_turn"])))
        self.assertFalse((self.root / "command.json").exists())

    @with_session
    async def test_submit_cards_waits_for_draw_and_stops_on_uncertain_receipt(self):
        cards = self.card_sequence() + [dict(instance_id="a4")]
        await self.claim()
        pending = asyncio.create_task(self.submit(decision_id="d1", cards=cards))
        first = await self.take()
        self.record_card_play(first)
        self.peer.update(decision_id="drawing", actions=self.peer["actions"][1:])
        self.peer["player"].update(hand_ready=False, hand=[dict(instance_id="new")])
        self.sync()
        self.write("ack", dict(request_id=first["request_id"], status="submitted"))
        # One native poll later, the new card is finally clickable.
        await asyncio.sleep(0.18)
        self.peer["player"]["hand_ready"] = True
        self.peer.update(decision_id="ready", animating=True)
        self.peer["actions"].append(dict(kind="play_card", instance_id="new"))
        self.sync()
        second = await self.take()
        self.assertEqual((second["decision_id"], second["instance_id"]), ("ready", "a3"))
        self.write("ack", dict(request_id=second["request_id"], status="unconfirmed"))
        result = await pending
        self.assertEqual((result["status"], result["submitted_count"]), ("partial", 1))
        self.assertEqual([r["status"] for r in result["receipts"]], ["submitted", "unconfirmed"])
        self.assertNotIn("request_id", result["receipts"][1])
        self.assertEqual(result["verification"]["request_id"], second["request_id"])
        self.assertFalse((self.root / "command.json").exists())

    @with_session
    async def test_submit_cards_preflights_every_card(self):
        first, second = self.card_sequence()
        await self.claim()
        for card, status in [
            (dict(instance_id="h1"), "rejected"),
            (dict(instance_id="a3"), "rejected"),
            (second | {"target_id": "gone"}, "stale"),
        ]:
            with self.subTest(card=card):
                result = await self.submit(decision_id="d1", cards=[first, card])
                self.assertEqual((result["status"], result["submitted_count"], result["receipts"]), (status, 0, []))
                self.assertTrue(result["reason"])
                self.assertEqual(result["decision_id"], "d1")
                self.assertFalse((self.root / "command.json").exists())

        for context in (dict(battle_id=None), dict(round=None), dict(stage="enemy")):
            with self.subTest(context=context):
                self.write("host", self.host | context)
                self.write("companion", self.peer | context)
                result = await self.submit(decision_id="d1", cards=[first, second])
                self.assertIn(result["status"], ("stale", "rejected"))
                self.assertEqual((result["submitted_count"], result["receipts"]), (0, []))
                self.assertTrue(result["reason"])
                self.assertFalse((self.root / "command.json").exists())

    @with_session
    async def test_submit_cards_stops_when_next_play_changes(self):
        cards = self.card_sequence()
        initial_actions = self.peer["actions"]
        attack = initial_actions[1]
        await self.claim()
        changed_windows = {
            "cost": dict(actions=[attack | {"cost": 1, "required_power": 1}]),
            "target": dict(actions=[attack | {"targets": ["m3"]}]),
            "burn": dict(selection="Burn", actions=[dict(kind="choose_cards", selection_type="Burn", min=1,
                                                          max=1, selected_ids=[], instance_ids=["a3"])]),
            "round": dict(round=3),
        }
        for case, changes in changed_windows.items():
            with self.subTest(case=case):
                decision = f"{case}-before"
                self.peer.update(round=2, decision_id=decision, actions=initial_actions)
                self.peer.pop("selection", None)
                self.host["round"] = 2
                self.sync()
                pending = asyncio.create_task(self.submit(decision_id=decision, cards=cards))
                command = await self.take()
                self.assertEqual((command["kind"], command["instance_id"]), ("play_card", "a2"))
                self.record_card_play(command)
                self.peer.update({"decision_id": f"{case}-after", "actions": [attack]} | changes)
                self.host["round"] = self.peer["round"]
                self.sync()
                self.write("ack", dict(request_id=command["request_id"], status="submitted"))
                result = await pending
                self.assertEqual(result["status"], "partial")
                self.assertEqual(result["submitted_count"], 1)
                self.assertEqual(len(result["receipts"]), 1)
                self.assertTrue(result["reason"])
                self.assertEqual(result["decision_id"], self.peer["decision_id"])
                self.assertEqual(set(result["actions"]), {self.peer["actions"][0]["kind"]})
                self.assertEqual(result["round"], self.peer["round"])
                self.assertFalse((self.root / "command.json").exists())

    @with_session
    async def test_submit_cards_stops_on_health_or_turn_loss_even_if_offers_return(self):
        cards = self.card_sequence()
        actions = self.peer["actions"]
        await self.claim()
        for change, reason in [
            (dict(hp=-5), "health_critical"),
            (dict(max_hp=0), "health_critical"),
            (dict(hp=268, resurrecting=True), "resurrecting"),
            (dict(action_ready=False), "action_unavailable"),
            (dict(hp=268), "health_critical"),
        ]:
            with self.subTest(change=change):
                decision = f"play-{len(self.peer.get('events', []))}"
                self.peer.update(decision_id=decision, actions=actions,
                                 player=dict(hp=200, max_hp=268, hand_ready=True, action_ready=True))
                self.sync()
                pending = asyncio.create_task(self.submit(decision_id=decision, cards=cards))
                first = await self.take()
                self.record_card_play(first)
                self.peer["player"].update(change)
                if change == dict(hp=268):
                    events = self.peer["events"]
                    events.append(dict(seq=len(events) + 1, event="health_interrupted", reason="health_critical"))
                self.peer.update(decision_id=f"{decision}-after", actions=actions[1:])
                self.sync()
                self.write("ack", dict(request_id=first["request_id"], status="submitted"))
                result = await pending
                self.assertEqual((result["status"], result["reason"]), ("partial", reason))
                self.assertEqual((result["submitted_count"], result["observed_count"]), (1, 1))
                self.assertFalse((self.root / "command.json").exists())

    @with_session
    async def test_observed_play_during_peer_gap_keeps_proof_without_ids_or_replay(self):
        cards = self.card_sequence()
        await self.claim()
        pending = asyncio.create_task(self.submit(decision_id="d1", cards=cards))
        first = await self.take()
        self.record_card_play(first)
        self.peer.update(decision_id="d2", actions=self.peer["actions"][1:])
        self.write("companion", self.peer)
        self.write("host", {})
        self.write("ack", dict(request_id=first["request_id"], status="submitted"))
        gap = await pending
        self.assertEqual((gap["next"], gap["reason"]), ("wait", "snapshot_unavailable"))
        receipt, = gap["receipts"]
        self.assertEqual(receipt["effect_status"], "observed")
        self.assertTrue({"instance_id", "request_id", "ack_ms"}.isdisjoint(receipt))
        skipped, = gap["not_attempted"]
        self.assertNotIn("instance_id", skipped)
        self.assertEqual((skipped["ref"], skipped["step"]), ("c2", 2))
        self.sync()
        fresh = await self.call_wire(self.client, "wait_for_change", after_revision=gap["revision"], timeout_seconds=0)
        self.assertEqual(fresh["base"], gap["revision"])
        self.assertFalse(any(e["seq"] == receipt["observation_seq"] for e in fresh.get("recent_events", [])))

    @with_session
    async def test_submit_cards_missing_snapshot_preserves_receipt_and_blocks_writes(self):
        cards = self.card_sequence()
        await self.claim()
        pending = asyncio.create_task(self.submit(decision_id="d1", cards=cards))
        first = await self.take()
        self.write("companion", {})
        self.write("ack", dict(request_id=first["request_id"], status="submitted"))
        result = await pending
        self.assertEqual((result["status"], result["reason"]), ("partial", "snapshot_unavailable"))
        self.assertEqual((result["submitted_count"], result["observed_count"]), (1, 0))
        self.assertEqual(result["receipts"][0]["request_id"], first["request_id"])
        self.assertIsNone(result["seat_claimed"])
        denied = await self.submit(decision_id="d1", cards=cards)
        self.assertEqual((denied["status"], denied["reason"]), ("rejected", "snapshot_unavailable"))
        self.assertFalse((self.root / "command.json").exists())

    @with_session
    async def test_card_waits_for_usable_deck_choice_in_batch_and_on_last_step(self):
        await self.claim()
        for count, status in ((2, "partial"), (1, "submitted")):
            with self.subTest(count=count):
                self.peer.pop("selection", None)
                cards = self.card_sequence()
                self.peer["actions"][0] = dict(kind="play_card", instance_id="a2", definition_id="careercard_12")
                cards[0].pop("target_id")
                decision = f"mirror-{count}"
                self.peer.update(decision_id=decision)
                self.sync()
                await self.call("get_state")
                pending = asyncio.create_task(self.submit(decision, cards=cards[:count]))
                first = await self.take()
                self.record_card_play(first)
                # ActionAfter precedes both the native source check and button layout.
                self.peer.update(decision_id=None, actions=[])
                self.sync()
                self.write("ack", dict(request_id=first["request_id"], status="submitted"))
                await asyncio.sleep(0.05)
                self.peer.update(selection="Deck")
                self.sync()
                await asyncio.sleep(0.05)
                self.assertFalse(pending.done())
                choice = dict(kind="choose_cards", selection_type="Deck", early_finish=True,
                              min=0, max=1, instance_ids=["a3"])
                self.peer.update(decision_id=f"choose-{count}", actions=[choice])
                self.sync()
                result = await pending
                self.assertEqual((result["status"], result["reason"]), (status, "selection_required"))
                self.assertEqual((result["submitted_count"], result["observed_count"]), (1, 1))
                self.assertEqual(result["actions"]["choose_cards"][0]["min"], 0)
                self.assertFalse((self.root / "command.json").exists())

    @with_session
    async def test_submit_cards_recovers_lost_ack_and_stops_at_selection(self):
        cards = self.card_sequence() + [dict(instance_id="a4")]
        await self.claim()
        pending = asyncio.create_task(self.submit(decision_id="d1", cards=cards))
        first = await self.take()
        self.record_card_play(first)
        self.peer.update(decision_id="d2", actions=self.peer["actions"][1:])
        self.sync()
        self.write("ack", dict(request_id=first["request_id"], status="submitted"))
        second = await self.take()
        self.assertEqual(second["instance_id"], "a3")
        self.record_card_play(second)
        choose = dict(kind="choose_cards", selection_type="Deck", min=1, max=1, instance_ids=["pick"])
        self.peer.update(decision_id="choose", selection="Deck", actions=[choose])
        self.sync()
        # Leave the first ack in place. The second card was observed before the selection opened.
        result = await pending
        self.assertEqual((result["status"], result["reason"]), ("partial", "selection_required"))
        self.assertEqual((result["submitted_count"], result["observed_count"]), (2, 2))
        self.assertEqual(result["actions"]["choose_cards"], [dict(ref="choose_cards", selection_type="Deck",
                                                                   min=1, max=1, instance_ids=["i1"])])
        receipt = result["receipts"][1]
        self.assertEqual(receipt["request_id"], second["request_id"])
        self.assertEqual((receipt["status"], receipt["receipt_source"]), ("submitted", "battle_history"))
        self.assertEqual((receipt["submission_seq"], receipt["observation_seq"]), (3, 4))
        self.assertFalse((self.root / "command.json").exists())

    async def test_single_card_timeout_requires_exact_local_history(self):
        with patch.object(sys, "path", [str(SERVER.parent), *sys.path]):
            from companion_bridge import CompanionBridge

        for case in ("exact", "request", "seat", "instance", "battle", "submission", "missing", "selection"):
            with self.subTest(case=case), patch("companion_bridge.ACK_SECONDS", 0.15):
                bridge = CompanionBridge(self.root, {})
                self.peer.update(owner=bridge.client_id)
                decision = f"d-{case}"
                self.battle()
                self.peer.update(decision_id=decision)
                self.sync()
                bridge.view()
                pending = asyncio.create_task(bridge.act(decision, [dict(ref="c1", target="m1")], wait_ms=0))
                command = await self.take()
                self.record_card_play(command)
                submission, observation = self.peer["events"][-2:]
                if case == "request":
                    submission["request_id"] = "another"
                elif case == "seat":
                    self.host["events"] = [submission, observation]
                    del self.peer["events"][-2:]
                elif case == "instance":
                    observation["instance_id"] = "another"
                elif case == "battle":
                    self.host["battle_id"] = self.peer["battle_id"] = "different"
                elif case == "submission":
                    observation["submission_seq"] -= 1
                elif case == "missing":
                    self.peer["events"].pop()
                elif case == "selection":
                    self.peer.update(selection="Deck", decision_id="choose", actions=[])
                self.sync()
                result = await pending
                if case in ("exact", "selection"):
                    self.assertEqual((result["status"], result["receipts"][0]["effect_status"]), ("submitted", "observed"))
                    self.assertEqual(result["receipts"][0]["receipt_source"], "battle_history")
                    if case == "selection":
                        self.assertEqual(result["reason"], "selection_required")
                else:
                    self.assertEqual((result["status"], result["reason"]), ("unconfirmed", "ack_timeout"))
                    self.assertEqual(result["receipts"][0]["effect_status"], "unknown")
                self.assertFalse((self.root / "command.json").exists())

    @with_session
    async def test_submit_cards_requires_fresh_same_seat_observation(self):
        cards = self.card_sequence()
        self.record_card_play(dict(instance_id="a2", request_id="previous"))
        await self.claim()
        pending = asyncio.create_task(self.submit(decision_id="d1", cards=cards))
        command = await self.take()
        self.assertEqual(command["instance_id"], "a2")
        self.record_card_play(command)
        submission, observation = self.peer["events"][-2:]
        self.host["events"] = [submission.copy(), observation.copy()]
        observation["submission_seq"] = 1
        self.peer.update(decision_id="d2", actions=self.peer["actions"][1:])
        self.sync()
        self.write("ack", dict(request_id=command["request_id"], status="submitted"))
        result = await pending
        self.assertEqual((result["status"], result["submitted_count"], len(result["receipts"])), ("partial", 1, 1))
        self.assertTrue(result["reason"])
        self.assertEqual(result["decision_id"], "d2")
        self.assertFalse((self.root / "command.json").exists())

    @with_session
    async def test_submit_cards_never_reuses_a_decision(self):
        cards = self.card_sequence()
        await self.claim()
        pending = asyncio.create_task(self.submit(decision_id="d1", cards=cards))
        command = await self.take()
        self.assertEqual((command["decision_id"], command["instance_id"]), ("d1", "a2"))
        self.record_card_play(command)
        self.peer["actions"] = self.peer["actions"][1:]
        self.sync()
        self.write("ack", dict(request_id=command["request_id"], status="submitted"))
        result = await pending
        self.assertEqual((result["status"], result["submitted_count"], len(result["receipts"])), ("partial", 1, 1))
        self.assertTrue(result["reason"])
        self.assertIsNone(result["decision_id"])
        self.assertFalse((self.root / "command.json").exists())

    @with_session
    async def test_overclock_is_a_separate_targeted_attempt(self):
        self.battle()
        card = dict(instance_id="a2", definition_id="card_1", required_power=2, cost=2)
        targets = ["m1", "m2"]
        offer = dict(card, kind="overclock", targets=targets, source="relic_35",
                     overclock_count=0, base_hp_cost=1, power_gain=1)
        self.peer.update(player=dict(hp=10, power=0, hand=[card]), actions=[offer])
        state = await self.claim()
        self.assertEqual(state["actions"], dict(overclock=[dict(ref="o1", slot=1, id="card_1", name="法杖敲头",
                                                                   targets=targets, cost=2, source="relic_35",
                                                                   overclock_count=0, base_hp_cost=1, power_gain=1)]))
        attempt = dict(kind="overclock", instance_id="a2", target_id="m2")
        play = attempt | {"kind": "play_card"}
        for action, status in [
            (play, "rejected"), (dict(kind="overclock", instance_id="a2"), "rejected"),
            (attempt | {"instance_id": "h1"}, "rejected"), (attempt | {"target_id": "gone"}, "stale"),
        ]:
            result = await self.submit(decision_id="d1", action=action)
            self.assertEqual(result["status"], status)

        self.peer["player"].update(power=1, hp=9)
        offer.update(overclock_count=1, base_hp_cost=4)
        self.peer["decision_id"] = "d2"
        self.sync()
        stale = await self.submit(decision_id="d1", action=attempt)
        self.assertEqual(stale["status"], "stale")
        self.assertEqual(stale["actions"]["overclock"][0]["base_hp_cost"], 4)
        self.assertFalse((self.root / "command.json").exists())

        pending = asyncio.create_task(self.submit(decision_id="d2", action=attempt))
        request = await self.take()
        self.assertEqual({k: request[k] for k in attempt}, attempt)
        self.peer["player"].update(power=2, hp=5)
        self.peer.update(decision_id="d3", actions=[dict(card, kind="play_card", targets=targets)])
        self.sync()
        self.write("ack", dict(request_id=request["request_id"], status="submitted"))
        after = await pending
        self.assertEqual(after["status"], "submitted")
        self.assertEqual(after["self"]["hand_count"], 1)
        self.assertEqual(after["actions"], dict(play_card=[dict(ref="c1", slot=1, id="card_1", name="法杖敲头", cost=2, targets=targets)]))
        self.assertEqual((await self.submit(decision_id="d2", action=attempt))["status"], "stale")
        self.assertEqual((await self.submit(decision_id="d3", action=attempt))["status"], "rejected")
        self.assertFalse((self.root / "command.json").exists())

    @with_session
    async def test_sell_card_uses_current_local_offer_and_price(self):
        sale = dict(kind="sell_card", instance_id="reserve-1", price=0)
        offer = sale | {"zone": "reserve", "definition_id": "card_1", "seal": "ench_1"}
        self.peer.update(phase="shop", decision_id="sell", actions=[offer])
        self.host.update(phase="shop", actions=[offer | {"instance_id": "host-card", "zone": "deck"}])
        self.sync()
        await self.call("get_state")
        unclaimed = await self.submit(decision_id="sell", action=sale)
        self.assertEqual(unclaimed["status"], "rejected")
        state = await self.claim()
        self.assertEqual(state["actions"]["sell_card"], [dict(ref="sell1", price=0, zone="reserve", id="card_1", name="法杖敲头", seal="ench_1")])

        for action, status in (
            (sale | {"instance_id": "host-card"}, "rejected"),
            (dict(kind="sell_card", instance_id=sale["instance_id"]), "stale"),
            (sale | {"price": 32}, "stale"),
        ):
            with self.subTest(action=action):
                result = await self.submit(decision_id="sell", action=action)
                self.assertEqual(result["status"], status)
        invalid = await self.client.call_tool("act", {"decision_id": "sell", "steps": [dict(ref="sell1", zone="reserve")]})
        self.assertTrue(invalid.is_error)
        self.assertFalse((self.root / "command.json").exists())

        pending = asyncio.create_task(self.submit(decision_id="sell", action=sale))
        command = await self.take()
        self.assertEqual({key: command[key] for key in sale}, sale)
        self.assertEqual(command["decision_id"], "sell")
        self.assertNotIn("zone", command)
        self.peer.update(decision_id="after-sale", actions=[dict(kind="leave_shop")])
        self.sync()
        self.write("ack", dict(request_id=command["request_id"], status="submitted"))
        result = await pending
        self.assertEqual(result["status"], "submitted")
        self.assertEqual(result["actions"], dict(other=["leave_shop"]))
        for decision, status in (("sell", "stale"), ("after-sale", "rejected")):
            replay = await self.submit(decision_id=decision, action=sale)
            self.assertEqual(replay["status"], status)
        self.assertFalse((self.root / "command.json").exists())

    @with_session
    async def test_sell_card_requires_a_nonbattle_shop_or_its_deck_panel(self):
        sale = dict(kind="sell_card", instance_id="deck-1", price=10)
        offer = sale | {"zone": "deck", "definition_id": "card_1"}
        await self.claim()
        for phase, battle in (("map", False), ("shop", True)):
            with self.subTest(phase=phase, in_battle=battle):
                self.peer.update(phase=phase, in_battle=battle, decision_id="sell", actions=[offer])
                self.sync()
                result = await self.submit(decision_id="sell", action=sale)
                self.assertEqual(result["status"], "rejected")
                self.assertFalse(result["actions"])
                self.assertFalse((self.root / "command.json").exists())

        self.peer.update(phase="deck", in_battle=False)
        self.sync()
        pending = asyncio.create_task(self.submit(decision_id="sell", action=sale))
        command = await self.take()
        self.assertEqual({key: command[key] for key in sale}, sale)
        self.write("ack", dict(request_id=command["request_id"], status="submitted"))
        self.assertEqual((await pending)["status"], "submitted")

    @with_session
    async def test_decompose_card_uses_current_deck_offer_and_fee(self):
        card = dict(instance_id="reserve-1", definition_id="card_1")
        remove = dict(kind="decompose_card", instance_id=card["instance_id"], price=22)
        offer = remove | {"definition_id": card["definition_id"], "zone": "reserve"}
        self.peer.update(phase="shop", decision_id="remove", actions=[offer],
                         player=dict(money=22, current_build=dict(deck=[], reserve=[card])))
        state = await self.claim()
        self.assertFalse(state["actions"])
        blocked = await self.submit(decision_id="remove", action=remove)
        self.assertEqual(blocked["status"], "rejected")
        self.assertFalse((self.root / "command.json").exists())

        self.peer.update(phase="deck", decision_id="deck-remove")
        self.sync()
        self.assertIn("留到商店卖钱", "".join((await self.call("get_state"))["hints"]))
        for decision, action, status in (
            ("remove", remove, "stale"),
            ("deck-remove", dict(kind="decompose_card", instance_id=card["instance_id"]), "stale"),
            ("deck-remove", remove | {"price": 20}, "stale"),
            ("deck-remove", remove | {"instance_id": "other-card"}, "rejected"),
        ):
            with self.subTest(decision=decision, action=action):
                response = await self.submit(decision_id=decision, action=action)
                self.assertEqual(response["status"], status)
        self.assertFalse((self.root / "command.json").exists())

        pending = asyncio.create_task(self.submit(decision_id="deck-remove", action=remove))
        command = await self.take()
        self.assertEqual({key: command[key] for key in remove}, remove)
        self.assertNotIn("zone", command)
        self.peer["player"].update(money=0, current_build=dict(deck=[], reserve=[]))
        self.peer.update(decision_id="after-remove", actions=[dict(kind="close_deck")])
        self.sync()
        self.write("ack", dict(request_id=command["request_id"], status="submitted"))
        result = await pending
        self.assertEqual(result["status"], "submitted")
        self.assertEqual(result["self"]["money"], 0)
        self.assertNotIn("current_build", result["self"])
        self.assertEqual((await self.call("get_build", details=True))["current_build"]["reserve"], [])
        replay = await self.submit(decision_id="deck-remove", action=remove)
        self.assertEqual(replay["status"], "stale")
        self.assertFalse((self.root / "command.json").exists())

    @with_session
    async def test_deck_blockers_link_only_the_same_instance_without_creating_offers(self):
        removals = [dict(kind="decompose_card", instance_id=key, definition_id="card_1", zone="deck", price=20)
                    for key in ("one", "two", "three")]
        move = dict(kind="move_card", instance_id="three", definition_id="card_1", destination="reserve")
        blockers = [dict(instance_id=key, zone="deck", move="reserve_full") for key in ("two", "one")]
        protected = dict(instance_id="four", zone="deck", move="deck_min", remove="protected")
        self.peer.update(phase="deck", decision_id="deck1", actions=[*removals, move],
                         deck_blockers=[*blockers, protected])
        self.sync()
        deck = await self.claim()
        self.assertEqual(deck["deck_blockers"], [
            dict(zone="deck", move="reserve_full", card_refs=["d2", "d1"]), protected])
        rows = deck["actions"]["decompose_card"]
        self.assertEqual(rows[2]["same_card_as"], "m1")
        self.assertNotIn("same_card_as", rows[0])
        self.assertNotIn("instance_id", rows[1])
        self.assertEqual((await self.call("get_state", raw=True))["raw"]["actions"], [*removals, move])
        invalid = await self.call("act", decision_id="deck1", steps=[dict(ref="d2")])
        self.assertEqual(invalid["status"], "stale")
        self.assertFalse((self.root / "command.json").exists())

    @with_session
    async def test_deck_offers_preserve_original_actions_and_quotes(self):
        card = dict(instance_id="spare", definition_id="card_1")
        move = dict(card, kind="move_card", destination="deck", seal=dict(definition_id="enchtag_16"))
        sale = dict(card, kind="sell_card", zone="reserve", price=0, expected_gain=12)
        close = dict(kind="close_deck")
        singles = [dict(move, instance_id="only-move"), dict(sale, instance_id="only-sale"),
                   dict(move, instance_id="conflict"), dict(sale, instance_id="conflict", definition_id="card_2")]
        blockers = [dict(instance_id="keep", zone="deck", move="deck_min", remove="deck_min")]
        self.peer.update(phase="deck", animating=True, actions=[])
        self.assertFalse((await self.claim())["decision_ready"])
        self.peer.update(animating=False, decision_id="sell", actions=[move, sale, *singles, close],
                         deck_blockers=blockers)
        self.sync()
        deck = await self.call("get_state")
        self.assertEqual(deck["deck_blockers"], blockers)
        self.assertEqual(deck["actions"]["other"], ["close_deck"])
        self.assertEqual([row["ref"] for row in deck["actions"]["move_card"]], ["m1", "m2", "m3"])
        self.assertEqual([row.get("id") for row in deck["actions"]["sell_card"]], [None, "card_1", "card_2"])
        row = deck["actions"]["sell_card"][0]
        self.assertEqual(row["same_card_as"], "m1")
        self.assertEqual((row["price"], row["expected_gain"]), (0, 12))
        self.assertEqual(deck["actions"]["move_card"][0]["seal"], move["seal"])
        action = dict(kind="sell_card", instance_id="spare", price=row["price"])
        stale = await self.submit(decision_id="sell", action=dict(action, price=12))
        self.assertEqual(stale["status"], "stale")
        self.assertEqual(stale["actions"], deck["actions"])
        self.assertEqual(stale["revision"], deck["revision"])
        pending = asyncio.create_task(self.submit(decision_id="sell", action=action))
        command = await self.take()
        self.assertEqual({key: command[key] for key in action}, action)
        self.peer.update(phase="shop", decision_id="shop", actions=[move, sale], player=dict(money=12))
        self.sync()
        self.write("ack", dict(request_id=command["request_id"], status="submitted"))
        shop = await pending
        self.assertEqual(shop["actions"]["sell_card"][0]["price"], 0)
        self.assertEqual(shop["actions"]["move_card"][0]["destination"], "deck")
        self.assertEqual(shop["self"]["money"], 12)

    @with_session
    async def test_deck_action_deltas_replace_only_changed_offers(self):
        self.battle()
        first = dict(instance_id="a2", definition_id="card_1", name="法杖敲头")
        self.peer["player"].update(hand=[dict(first, effect="造成5点伤害。", rarity=1, cost=1)], hand_ready=True)
        battle = await self.claim()

        second = dict(instance_id="second", definition_id="card_2", name="魔能屏障")
        first_move = dict(first, kind="move_card", destination="deck")
        second_move = dict(second, kind="move_card", destination="deck", effect="获得3点护盾。", zone="reserve")
        first_remove = dict(first, kind="decompose_card", zone="reserve", price=3)
        second_remove = dict(second, kind="decompose_card", zone="reserve", price=4)
        self.host.update(phase="deck", in_battle=False)
        self.peer.update(phase="deck", in_battle=False, decision_id="deck-before",
                         actions=[first_move, second_move, first_remove, second_remove, dict(kind="close_deck")])
        self.peer["player"]["hand"] = []
        self.sync()
        opened = await self.call_wire(self.client, "wait_for_change", after_revision=battle["revision"], timeout_seconds=0)
        self.assertTrue(opened["hints"])
        self.assertEqual(opened["actions"]["move_card"][0], ["m1", "deck", "f1"])
        second_face = opened["actions"]["move_card"][1]["f"]
        self.assertEqual(opened["actions"]["decompose_card"], [["d1", "reserve", 3, "m1"], ["d2", "reserve", 4, "m2"]])
        deck = self.apply_delta(battle, opened)
        self.assertEqual(deck["actions"]["move_card"][0], dict(ref="m1", destination="deck", id="card_1", name=first["name"]))

        pending = asyncio.create_task(self.call_wire(self.client, "act", decision_id=deck["decision_id"],
                                                     steps=["m2"], wait_ms=0))
        command = await self.take()
        self.assertEqual((command["kind"], command["instance_id"]), ("move_card", "second"))
        second_move["destination"] = "reserve"
        del second_move["zone"]
        second_remove.update(zone="deck", price=6)
        self.peer["decision_id"] = "deck-after"
        self.sync()
        self.write("ack", dict(request_id=command["request_id"], status="submitted"))
        moved = await pending
        self.assertEqual(moved["base"], deck["revision"])
        self.assertNotIn("hints", moved)
        self.assertNotIn("faces", moved)
        self.assertEqual(moved["actions"], dict(move_card={"m2": dict(f=second_face, destination="reserve")},
                                               decompose_card={"d2": dict(zone="deck", price=6, same_card_as="m2")}))
        current = self.apply_delta(deck, moved)
        self.assertNotIn("hints", current)
        self.assertEqual(current["actions"]["move_card"], [deck["actions"]["move_card"][0],
                         dict(ref="m2", id="card_2", name=second["name"], effect="获得3点护盾。", destination="reserve")])
        self.assertEqual(current["actions"]["decompose_card"], [deck["actions"]["decompose_card"][0],
                         dict(ref="d2", zone="deck", price=6, same_card_as="m2")])

        self.peer["actions"] = [first_move, first_remove, dict(kind="close_deck")]
        self.sync()
        pruned = await self.call_wire(self.client, "wait_for_change", after_revision=current["revision"], timeout_seconds=0)
        self.assertEqual(pruned["actions"], dict(move_card=[["m1", "deck", "f1"]], decompose_card=[["d1", "reserve", 3, "m1"]]))
        remaining = self.apply_delta(current, pruned)
        self.assertEqual(remaining["actions"], dict(move_card=deck["actions"]["move_card"][:1],
                                                   decompose_card=deck["actions"]["decompose_card"][:1], other=["close_deck"]))
        full = await self.call("get_state")
        self.assertEqual(full["hints"], opened["hints"])
        self.assertEqual(full["actions"], remaining["actions"])

    @with_session
    async def test_revealed_cards_survive_full_reserve_and_return_to_the_same_group(self):
        def group(prefix):
            return [dict(instance_id=prefix + str(i), definition_id="card_1", name="法杖敲头",
                         rarity=1, cost=1, effect="造成5点伤害", tags=[]) for i in range(3)]

        def visible(cards):
            return [dict(slot=i, **{k: v for k, v in card.items() if k not in ("instance_id", "tags")})
                    for i, card in enumerate(cards, 1)]

        first = group("first-")
        first[1].update(definition_id="careercard_17", name="安缇克丽丝托", rarity=3,
                        cost=None, display_cost=0, effect="冷却：2 回合", play_blocked_reason="skill_only")
        first[2]["blocked_reason"] = "button_disabled"
        reserve = dict(instance_id="owned", definition_id="card_1")
        build = dict(deck=[], reserve=[reserve])
        player = dict(money=10, deck_count=0, deck_max=2, reserve_count=1, reserve_max=1, current_build=build)
        panel = dict(candidates=first, reserve_count=1, reserve_max=1, blocked_reason="reserve_full")
        skip = dict(kind="skip_reward")
        open_deck = dict(kind="open_deck")
        close = dict(kind="close_deck")
        choose = dict(kind="choose_reward", instance_id="first-1")
        self.host.update(phase="card_reward", card_reward=dict(candidates=group("foreign-")))
        self.peer.update(phase="card_reward", player=player, decision_id="reveal", animating=True,
                         card_reward=panel, actions=[skip, open_deck, choose])
        state = await self.claim()
        self.assertNotIn("card_reward", state)
        self.assertFalse(state["actions"])
        self.peer.update(animating=False, decision_id="full")
        self.sync()
        state = await self.call("get_state")
        self.assertEqual(state["card_reward"], dict(panel, candidates=visible(first)))
        self.assertEqual(state["actions"], dict(other=["skip_reward", "open_deck"]))
        self.assertNotIn("foreign-", json.dumps(state))
        self.assertNotIn("current_build", state["self"])
        self.assertEqual((await self.call("get_build", details=True))["current_build"], build)
        self.assertEqual((await self.submit(decision_id="full", action=choose))["status"], "rejected")

        async def transition(action, phase, decision, actions, **fields):
            pending = asyncio.create_task(self.submit(decision_id=self.peer["decision_id"], action=action))
            request = await self.take()
            self.assertEqual({k: request[k] for k in action}, action)
            self.peer.update(phase=phase, decision_id=decision, actions=actions, **fields)
            self.sync()
            self.write("ack", dict(request_id=request["request_id"], status="submitted"))
            result = await pending
            self.assertEqual(result["status"], "submitted")
            return result

        move = dict(kind="move_card", instance_id="owned")
        offers = [dict(kind="move_card", destination="deck"), dict(kind="decompose_card", price=10, zone="reserve")]
        state = await transition(open_deck, "deck", "move", [reserve | offer for offer in offers] + [close])
        self.assertEqual(state["actions"]["move_card"][0]["destination"], "deck")
        self.assertEqual(state["actions"]["decompose_card"][0]["price"], 10)
        self.assertEqual(state["actions"]["other"], ["close_deck"])
        self.assertNotIn("card_reward", state)
        self.assertEqual((await self.submit(decision_id="full", action=move))["status"], "stale")
        build["deck"].append(build["reserve"].pop())
        player.update(deck_count=1, reserve_count=0)
        moved = await transition(move, "deck", "moved", [close])
        self.assertEqual((moved["self"]["deck_count"], moved["self"]["reserve_count"]), (1, 0))
        self.assertEqual((await self.call("get_build", details=True))["current_build"], dict(deck=[reserve], reserve=[]))
        panel.pop("blocked_reason")
        panel["reserve_count"] = 0
        state = await transition(close, "card_reward", "space", [skip, choose])
        self.assertEqual(state["card_reward"]["candidates"], visible(first)[::2])
        choice = state["actions"]["choose_reward"][0]
        self.assertEqual((choice["slot"], choice["play_blocked_reason"], choice["cost"]), (2, "skill_only", None))
        for rejected in ("owned", "foreign-1", "first-2"):
            attempt = await self.submit(decision_id="space", action=dict(choose, instance_id=rejected))
            self.assertEqual(attempt["status"], "rejected")
        build["reserve"].append(dict(instance_id="first-1", definition_id="careercard_17",
                                     play_blocked_reason="skill_only"))
        player.update(reserve_count=1)
        second = dict(kind="choose_reward", instance_id="group-2")
        finish = dict(kind="finish_rewards")
        state = await transition(choose, "rewards", "rewards", [second | {"reward_type": "Card"}, finish],
                                 card_rewards_remaining=1)
        self.assertEqual(state["card_rewards_remaining"], 1)
        self.assertNotIn("finish_rewards", state["actions"].get("other", []))
        self.assertEqual((await self.call("get_build", details=True))["current_build"], build)
        self.assertEqual((await self.submit(decision_id="rewards", action=finish))["status"], "rejected")
        panel.update(candidates=group("second-"), reserve_count=1, blocked_reason="reserve_full")
        state = await transition(second, "card_reward", "second", [skip, open_deck])
        self.assertNotIn("card_rewards_remaining", state)
        self.assertEqual(state["card_reward"]["candidates"], visible(group("second-")))
        self.assertEqual((await self.submit(decision_id="space", action=choose))["status"], "stale")
        self.assertEqual((await self.submit(decision_id="second", action=choose))["status"], "rejected")
        self.assertFalse((self.root / "command.json").exists())

    def write_screenshot(self, request):
        # Only the JPEG boundary markers matter for this transport test.
        jpeg = base64.b64encode(b"\xff\xd8\xff\xe0frame\xff\xd9").decode("ascii")
        request_id = request["request_id"]
        self.write(f"screenshot-{request_id}", dict(request_id=request_id, status="ok", jpeg=jpeg, width=2, height=1))
        return jpeg

    @with_session
    async def test_screenshot_requires_claim_and_preserves_battle_decision(self):
        self.battle()
        await self.call("get_state")
        denied = await self.call("get_screenshot")
        self.assertEqual((denied["status"], denied["reason"]), ("rejected", "seat_not_claimed"))
        self.assertFalse((self.root / "command.get_screenshot.json").exists())

        await self.claim()
        ack = await self.take("ack.json")
        pending = asyncio.create_task(self.client.call_tool("get_screenshot", {}))
        request = await self.take("command.get_screenshot.json")
        self.assertEqual((request["kind"], request["client_id"]), ("get_screenshot", self.peer["owner"]))
        jpeg = self.write_screenshot(request)
        result = await pending
        self.assertFalse(result.is_error, result.content)
        metadata = dict(status="ok", width=2, height=1)
        self.assertEqual(result.structured_content, metadata)
        text, image = result.content
        self.assertEqual(text.text, json.dumps(result.structured_content, separators=(",", ":")))
        self.assertEqual((image.type, image.mime_type, image.data), ("image", "image/jpeg", jpeg))
        self.assertFalse(list(self.root.glob("screenshot-*.json")))
        self.assertEqual(await self.take("ack.json"), ack)

        card = dict(kind="play_card", instance_id="a2", target_id="m1")
        pending = asyncio.create_task(self.submit(decision_id="d1", action=card, wait_ms=0))
        command = await self.take()
        self.assertEqual((command["kind"], command["decision_id"]), ("play_card", "d1"))
        self.write("ack", dict(request_id=command["request_id"], status="submitted"))
        self.assertEqual((await pending)["status"], "submitted")

    @with_session
    async def test_screenshot_discards_reply_after_run_change_or_takeover(self):
        await self.claim()
        for change in ("run", "takeover"):
            with self.subTest(change=change):
                await self.call("get_state")
                pending = asyncio.create_task(self.client.call_tool("get_screenshot", {}))
                request = await self.take("command.get_screenshot.json")
                if change == "run":
                    self.host["run_id"] = self.peer["run_id"] = "run2"
                else:
                    self.peer.update(manual=True, owner=None)
                self.sync()
                jpeg = self.write_screenshot(request)
                result = await pending
                self.assertFalse(result.is_error, result.content)
                self.assertNotEqual(result.structured_content["status"], "ok")
                self.assertEqual([block.type for block in result.content], ["text"])
                self.assertNotIn(jpeg, result.model_dump_json())
                self.assertFalse(list(self.root.glob("screenshot-*.json")))

    @with_session
    async def test_panel_queries_do_not_spend_a_play_or_reveal_foreign_cards(self):
        self.battle()
        self.peer.update(allies=[dict(instance_id="friend", relation="ally", kind="player", name="同伴")],
                         enemies=[dict(instance_id="m1", relation="enemy", kind="enemy", name="敌人")])
        self.peer["actions"][0]["targets"] = ["m1", "friend"]
        await self.claim()
        state = await self.call("get_state")
        for tool, field, payload in (
            ("get_piles", "piles", dict(draw_order="hidden", draw=[dict(definition_id="card_2", instance_id="draw")],
                                       used_order="display", used=[])),
            ("get_teammates", "teammates", [dict(instance_id="friend", relics=[dict(definition_id="relic_35")])]),
        ):
            pending = asyncio.create_task(self.call(tool))
            request = await self.take()
            self.assertEqual(request["kind"], tool)
            self.assertIsNone(request["decision_id"])
            response = payload
            if field == "teammates":
                response = [payload[0] | {"hand": self.host["player"]["hand"], "card_reward": {}}]
            self.write("ack", {"request_id": request["request_id"], "status": "ok", field: response,
                               "player": self.host["player"]})
            result = await pending
            self.assertEqual(result[field], payload)
            self.assertNotIn("player", result)
            self.assertEqual(result["missing"], [])
            self.assertTrue(result["definitions"])
            self.assertEqual(await self.call("get_state"), state)
        attack = dict(kind="play_card", instance_id="a2")
        self.assertEqual((await self.submit(decision_id="d1", action=attack))["status"], "rejected")
        self.peer["actions"][0]["targets"].reverse()
        self.sync()
        pending = asyncio.create_task(self.submit(decision_id="d1", action=attack | {"target_id": "m1"}, wait_ms=0))
        request = await self.take()
        self.assertEqual(request["target_id"], "m1")
        self.write("ack", dict(request_id=request["request_id"], status="submitted"))
        self.assertEqual((await pending)["status"], "submitted")

    @with_session
    async def test_camp_food_storage_and_order(self):
        food = dict(kind="eat_food", instance_id="cake", hp_gain=8, max_hp_gain=8)
        extra = dict(kind="eat_food", instance_id="fruit", text="苹果", hp_gain=4, max_hp_gain=4)
        self.peer.update(phase="rest", decision_id="meal", actions=[food, extra, dict(kind="open_warehouse")])
        self.sync()
        before = await self.claim()
        self.assertEqual(before["actions"]["eat_food"][0], dict(ref="food1", hp_gain=8, max_hp_gain=8))
        pending = asyncio.create_task(self.call_wire(self.client, "act", decision_id=before["decision_id"],
                                                     steps=["food1"]))
        command = await self.take()
        self.assertEqual(command["instance_id"], "cake")
        self.assertNotIn("hp_gain", command)
        self.peer.update(decision_id="after-meal", actions=[extra, dict(kind="open_warehouse")])
        self.sync()
        self.write("ack", dict(request_id=command["request_id"], status="submitted"))
        update = await pending
        self.assertEqual(update["status"], "submitted")
        self.assertEqual(update["actions"], {"eat_food": [dict(ref="food1", prev="food2")]})
        self.assertEqual(self.apply_delta(before, update)["actions"], (await self.call("get_state"))["actions"])

        take = dict(kind="take_shared_card", instance_id="card-a")
        self.peer.update(phase="warehouse", decision_id="stock", warehouse=dict(take_cards_left=1),
                         actions=[take, dict(kind="share_relic", instance_id="r1")])
        self.sync()
        state = await self.call("get_state")
        self.assertEqual(state["warehouse"]["take_cards_left"], 1)
        self.assertEqual(set(state["actions"]), {"take_shared_card", "share_relic"})
        self.peer.update(decision_id="taken-by-teammate", actions=[dict(kind="close_warehouse")])
        self.sync()
        lost = await self.submit(decision_id="stock", action=take)
        self.assertEqual(lost["status"], "stale")

        order = dict(kind="reorder_relics", instance_ids=["r1", "r2", "r3"])
        relics = [dict(instance_id=key, definition_id="relic_35") for key in order["instance_ids"]]
        self.peer["player"]["current_build"] = dict(relics=relics)
        self.peer.pop("warehouse")
        self.peer.update(phase="relics", decision_id="order", private_storage=dict(card_taken=True),
                         actions=[dict(kind="unequip_relic", **relics[1]), order,
                                  dict(kind="take_private_relic", instance_id="stored")])
        self.sync()
        state = await self.call("get_state")
        self.assertTrue(state["private_storage"]["card_taken"])
        current = state["actions"]["reorder_relics"][0]["instance_ids"]
        self.assertEqual(current, ["i1", "i2", "i3"])
        self.assertEqual([r["instance_id"] for r in state["self"]["equipped_relics"]], current)
        self.assertEqual(state["actions"]["unequip_relic"][0]["instance_id"], current[1])
        for ids in (["i1", "i2"], ["i2", "i2", "i1"], ["i1", "i2", "stored"], current, ["r3", "r1", "r2"]):
            result = await self.submit(decision_id="order", action=order | dict(instance_ids=ids))
            self.assertEqual(result["status"], "rejected")
        self.assertFalse((self.root / "command.json").exists())
        ids = ["i3", "i1", "i2"]
        pending = asyncio.create_task(self.submit(decision_id="order",
                                                action=order | dict(instance_ids=ids)))
        command = await self.take()
        self.assertEqual(command["instance_ids"], ["r3", "r1", "r2"])
        self.write("ack", dict(request_id=command["request_id"], status="submitted"))
        self.assertEqual((await pending)["status"], "submitted")

    @with_session
    async def test_private_stock_lookup_and_claim_are_scoped_to_current_offer(self):
        ids = [f"card_{number}" for number in range(1, 11)]
        existing = dict(kind="take_private_card", instance_id="stored", definition_id="card_1", destination="reserve")
        stock = dict(kind="take_private_card", instance_id="stock", targets=ids, destination="reserve")
        other_page = dict(kind="take_private_relic", instance_id="stock", targets=["relic_1"], destination="relics")
        close = dict(kind="close_relics")
        self.peer["player"]["current_build"] = dict(reserve=[])
        self.peer.update(phase="relics", decision_id="private-cards", actions=[existing, stock, other_page, close],
                         private_storage=dict(tab="cards", card_taken=False, relic_taken=False, withdrawals_left=0))
        self.sync()
        lookup = {"query": "卡牌", "private_storage": True}
        empty = {"total": 0, "results": []}
        self.assertEqual(await self.call("lookup_game", **lookup), empty)
        await self.claim()
        state = await self.call("get_state", raw=True)
        actual, catalog = state["actions"]["take_private_card"]
        self.assertEqual((actual["ref"], actual["id"]), ("pc1", "card_1"))
        self.assertEqual(catalog, dict(ref="pc2", stock_count=len(ids), destination="reserve"))
        self.assertNotIn("take_private_relic", state["actions"])
        self.assertFalse(any("targets" in action for action in state["raw"]["actions"]))
        self.assertNotIn("card_9", state.get("definitions", {}))
        first = await self.call("lookup_game", **lookup)
        second = await self.call("lookup_game", **lookup, offset=8)
        self.assertEqual(first["total"], len(ids))
        self.assertEqual([row["id"] for row in first["results"] + second["results"]], ids)
        self.assertTrue(first["results"][0]["Description"])
        exact = await self.call("lookup_game", query="CARD_1", private_storage=True, details=True)
        self.assertEqual([row["id"] for row in exact["results"]], ["card_1"])
        self.assertEqual(await self.call("lookup_game", query="relic_1", private_storage=True), empty)
        self.assertEqual(await self.call("lookup_game", query="遗物", private_storage=True), empty)
        self.assertGreater((await self.call("lookup_game", query="relic_1"))["total"], 0)

        for step, status in (("pc2", "rejected"), (dict(ref="pc2", target="relic_1"), "stale"),
                             (dict(ref="pc1", target="card_1"), "rejected")):
            rejected = await self.call("act", decision_id="private-cards", steps=[step], wait_ms=0)
            self.assertEqual(rejected["status"], status)
            self.assertFalse((self.root / "command.json").exists())
        prior = self.frames[id(self.client)]
        self.assertEqual(await self.call("lookup_game", **lookup), first)
        pending = asyncio.create_task(self.call_wire(self.client, "act", decision_id="private-cards",
                                                     steps=[dict(ref="pc2", target="card_1")]))
        command = await self.take()
        self.assertEqual((command["kind"], command["instance_id"], command["target_id"]),
                         ("take_private_card", "stock", "card_1"))
        self.peer["player"]["current_build"]["reserve"].append(dict(instance_id="new", definition_id="card_1"))
        self.peer["private_storage"]["card_taken"] = True
        self.peer.update(decision_id="card-taken", actions=[close])
        self.sync()
        self.write("ack", dict(request_id=command["request_id"], status="submitted"))
        after = await pending
        self.assertEqual(after["base"], prior["revision"])
        self.assertEqual(after["receipts"][0]["received"], {"definition_id": "card_1"})
        self.assertEqual(await self.call("lookup_game", **lookup), empty)

        relic = dict(kind="take_private_relic", instance_id="stored-relic", definition_id="relic_1", destination="relics")
        self.peer["private_storage"]["tab"] = "relics"
        self.peer.update(decision_id="owned-relic", actions=[relic, close])
        self.sync()
        self.assertEqual(await self.call("lookup_game", query="遗物", private_storage=True), empty)
        view = await self.call("get_state")
        pending = asyncio.create_task(self.call("act", decision_id=view["decision_id"], steps=["pr1"], wait_ms=0))
        command = await self.take()
        self.assertEqual(command["instance_id"], "stored-relic")
        self.assertNotIn("target_id", command)
        self.write("ack", dict(request_id=command["request_id"], status="submitted"))
        self.assertEqual((await pending)["status"], "submitted")

    @with_session
    async def test_private_money_withdrawal_submits_once_and_reports_observed_gain(self):
        withdrawal = dict(kind="withdraw_private_money", uses=5, expected_gain=320)
        close = dict(kind="close_relics")
        self.peer["player"]["money"] = 120
        self.peer.update(phase="relics", decision_id="withdraw", actions=[withdrawal, close],
                         private_storage=dict(tab="relics", withdrawals_left=5))
        before = await self.claim()
        self.assertEqual(before["actions"]["withdraw_private_money"],
                         [dict(ref="withdraw_private_money", uses=5, expected_gain=320)])
        pending = asyncio.create_task(self.call("act", decision_id="withdraw", steps=["withdraw_private_money"]))
        command = await self.take()
        self.assertEqual(command["kind"], "withdraw_private_money")
        self.assertTrue({"uses", "expected_gain", "instance_id", "target_id", "price"}.isdisjoint(command))
        self.peer["player"]["money"] = 440
        self.peer["private_storage"]["withdrawals_left"] = 0
        self.peer.update(decision_id="withdrawn", actions=[close])
        self.sync()
        self.write("ack", dict(request_id=command["request_id"], status="submitted"))
        after = await pending
        self.assertEqual(after["receipts"][0]["money_delta"], 320)
        self.assertEqual(after["receipts"][0]["effect_status"], "observed")
        self.assertEqual(after["private_storage"]["withdrawals_left"], 0)
        self.assertNotIn("withdraw_private_money", after["actions"])

        self.peer.update(phase="rest", decision_id="outside", actions=[withdrawal, dict(kind="leave_rest")])
        self.sync()
        for decision in ("withdraw", "outside"):
            replay = await self.call("act", decision_id=decision, steps=["withdraw_private_money"], wait_ms=0)
            self.assertIn(replay["status"], ("rejected", "stale"))
            self.assertFalse((self.root / "command.json").exists())

        self.peer["private_storage"]["withdrawals_left"] = 2
        for invalid in (withdrawal, withdrawal | dict(uses=2, expected_gain=0)):
            self.peer.update(phase="relics", decision_id="bad-quote", actions=[invalid, close])
            self.sync()
            view = await self.call("get_state")
            self.assertNotIn("withdraw_private_money", view["actions"])

        self.peer.update(decision_id="partial-payout", actions=[withdrawal | dict(uses=2), close])
        self.sync()
        pending = asyncio.create_task(self.call("act", decision_id="partial-payout", steps=["withdraw_private_money"]))
        command = await self.take()
        self.peer["player"]["money"] = 760
        self.peer["private_storage"]["withdrawals_left"] = 1
        self.peer.update(decision_id="interrupted", actions=[close])
        self.sync()
        self.write("ack", dict(request_id=command["request_id"], status="submitted"))
        after = await pending
        self.assertNotEqual(after["receipts"][0].get("effect_status"), "observed")
        self.assertNotIn("money_delta", after["receipts"][0])

    @with_session
    async def test_sell_relic_uses_current_local_offer_and_valid_phase(self):
        sale = dict(kind="sell_relic", instance_id="relic-1", price=70)
        offer = sale | {"zone": "unequipped", "definition_id": "relic_35", "expected_gain": 70}
        await self.claim()
        for phase, in_battle in (("deck", False), ("shop", True)):
            with self.subTest(phase=phase, in_battle=in_battle):
                self.peer.update(phase=phase, in_battle=in_battle, decision_id="relic-sale", actions=[offer])
                self.sync()
                response = await self.submit(decision_id="relic-sale", action=sale)
                self.assertEqual(response["status"], "rejected")
                self.assertFalse(response["actions"])

        for phase in ("map", "shop", "relics"):
            with self.subTest(phase=phase):
                self.peer.update(phase=phase, in_battle=False)
                self.sync()
                state = await self.call("get_state")
                self.assertEqual(state["actions"]["sell_relic"][0]["price"], 70)
                self.assertEqual(state["actions"]["sell_relic"][0]["zone"], "unequipped")
        for action, status in (
            (dict(kind="sell_relic", instance_id=sale["instance_id"]), "stale"),
            (sale | {"price": 69}, "stale"),
            (sale | {"instance_id": "other-relic"}, "rejected"),
        ):
            response = await self.submit(decision_id="relic-sale", action=action)
            self.assertEqual(response["status"], status)
        self.assertFalse((self.root / "command.json").exists())

        pending = asyncio.create_task(self.submit(decision_id="relic-sale", action=sale))
        command = await self.take()
        self.assertEqual({key: command[key] for key in sale}, sale)
        self.assertNotIn("zone", command)
        self.peer.update(decision_id="after-sale", actions=[dict(kind="close_relics")])
        self.sync()
        self.write("ack", dict(request_id=command["request_id"], status="submitted"))
        self.assertEqual((await pending)["status"], "submitted")

    @with_session
    async def test_relic_receipt_separates_menu_quote_from_actual_proceeds(self):
        book = dict(instance_id="book", definition_id="relic_63")
        other = dict(instance_id="other", definition_id="relic_63")
        offer = dict(book, kind="sell_relic", price=187, expected_gain=140, zone="unequipped")
        await self.claim()
        for case, gain in (("sold", 140), ("moved", 140), ("unexpected", 137)):
            with self.subTest(case=case):
                build = dict(relics=[], unequipped=[other, book])
                self.peer["player"].update(money=830, current_build=build)
                self.peer.update(phase="relics", decision_id=case, actions=[offer])
                self.sync()
                before = await self.call("get_state")
                row = before["actions"]["sell_relic"][0]
                self.assertEqual((row["price"], row["expected_gain"]), (187, 140))
                wrong = await self.call("act", decision_id=case, steps=[dict(ref=row["ref"], price=140)])
                self.assertEqual(wrong["status"], "stale")
                task = asyncio.create_task(self.call("act", decision_id=case, steps=[dict(ref=row["ref"], price=187)]))
                command = await self.take()
                self.assertEqual((command["instance_id"], command["price"]), ("book", 187))
                build.update(unequipped=[other], relics=[book] if case == "moved" else [])
                self.peer["player"]["money"] += gain
                self.peer.update(decision_id=case + "-after", actions=[dict(kind="close_relics")])
                self.sync()
                self.write("ack", dict(request_id=command["request_id"], status="submitted"))
                result = await task
                receipt = result["receipts"][0]
                self.assertEqual(receipt["effect_status"], "observed" if case == "sold" else "unknown")
                self.assertEqual((receipt["price"], receipt["expected_gain"]), (187, 140))
                if case == "moved":
                    self.assertNotIn("money_delta", receipt)
                else:
                    self.assertEqual((receipt["money_delta"], receipt["price_delta"]), (gain, gain - 187))

    @with_session
    async def test_full_relic_purchase_waits_for_modal_and_requires_explicit_choice(self):
        item = dict(instance_id="salt", definition_id="relic_4")
        buy = dict(item, kind="buy", type="Relic", price=298, destination="unequipped", requires_confirmation=True)
        self.peer["player"]["money"] = 719
        self.peer.update(phase="shop", decision_id="full", actions=[buy])
        self.sync()
        view = await self.claim()
        self.assertIn("满槽", "".join(view["hints"]))
        pending = asyncio.create_task(self.submit("full", action=buy))
        request = await self.take()
        self.peer.update(phase="modal", animating=True, actions=[], decision_id=None)
        self.sync()
        self.write("ack", dict(request_id=request["request_id"], status="submitted"))
        await asyncio.sleep(0.05)
        self.assertFalse(pending.done())
        text = "你的遗物数量已达上限，购买会自动放入仓库，是否购买"
        confirm = dict(kind="confirm", instance_id="dialog", text=text, price=298, item=item, destination="unequipped")
        cancel = dict(kind="cancel", instance_id="dialog", text=text)
        self.peer.update(confirmation=text, animating=False, decision_id="popup", actions=[confirm, cancel])
        self.sync()
        popup = await pending
        self.assertEqual((popup["phase"], popup["confirmation"], popup["self"]["money"]), ("modal", text, 719))
        self.assertEqual(popup["actions"]["confirm"], [dict(ref="confirm1", price=298,
                          item=dict(definition_id="relic_4"), destination="unequipped")])
        self.assertEqual(popup["actions"]["cancel"], [dict(ref="cancel1")])
        wrong = await self.submit("popup", action=confirm | dict(price=297))
        self.assertEqual(wrong["status"], "stale")
        self.assertFalse((self.root / "command.json").exists())
        pending = asyncio.create_task(self.submit("popup", action=confirm))
        request = await self.take()
        self.assertEqual((request["kind"], request["price"]), ("confirm", 298))
        self.peer["player"]["money"] = 421
        self.peer.pop("confirmation")
        self.peer.update(phase="shop", decision_id="paid", actions=[dict(kind="leave_shop")])
        self.sync()
        self.write("ack", dict(request_id=request["request_id"], status="submitted"))
        after = await pending
        self.assertEqual((after["self"]["money"], after["phase"]), (421, "shop"))
        self.assertNotIn("confirmation", after)
        self.assertNotIn("confirm", after["actions"])

    @with_session
    async def test_relic_warning_can_cancel_when_purchase_no_longer_valid(self):
        cancel = dict(kind="cancel", instance_id="dialog", text="是否购买")
        self.peer["player"]["money"] = 421
        self.peer.update(phase="modal", confirmation=cancel["text"], decision_id="warning", actions=[cancel])
        view = await self.claim()
        self.assertEqual(view["actions"], {"cancel": [{"ref": "cancel1"}]})
        pending = asyncio.create_task(self.call("act", decision_id="warning", steps=["cancel1"]))
        request = await self.take()
        self.assertEqual(request["kind"], "cancel")
        self.assertNotIn("price", request)
        self.peer.pop("confirmation")
        self.peer.update(phase="shop", decision_id="back", actions=[dict(kind="leave_shop")])
        self.sync()
        self.write("ack", dict(request_id=request["request_id"], status="submitted"))
        after = await pending
        self.assertEqual((after["self"]["money"], after["phase"]), (421, "shop"))

    @with_session
    async def test_map_ready_waits_for_team_then_accepts_event_without_reclaim(self):
        ready = dict(kind="map_ready")
        self.peer.update(phase="map", decision_id="map-1", actions=[ready])
        await self.claim()
        pending = asyncio.create_task(self.submit("map-1", action=ready, wait_ms=0))
        request = await self.take()
        self.assertEqual(request["kind"], "map_ready")
        self.peer.update(decision_id=None, actions=[], waiting_for_team=True)
        self.sync()
        self.write("ack", dict(request_id=request["request_id"], status="submitted"))
        waiting = await pending
        self.assertEqual((waiting["status"], waiting["next"], waiting["actions"]), ("submitted", "wait", {}))
        self.assertTrue(waiting["waiting_for_team"])

        option = dict(kind="choose_option", instance_id="opening")
        self.peer.pop("waiting_for_team")
        self.peer.update(phase="event", decision_id="event-1", actions=[option])
        self.sync()
        event = await self.call("wait_for_change", after_revision=waiting["revision"], timeout_seconds=0,
                                until_decision=True)
        self.assertEqual((event["next"], event["decision_id"]), ("act", "event-1"))
        pending = asyncio.create_task(self.submit(event["decision_id"], action=option, wait_ms=0))
        choice = await self.take()
        self.assertEqual((choice["kind"], choice["client_id"]), ("choose_option", request["client_id"]))
        self.write("ack", dict(request_id=choice["request_id"], status="submitted"))
        self.assertEqual((await pending)["status"], "submitted")

    @with_session
    async def test_stale_relic_sale_allows_map_ready_on_fresh_decision(self):
        sale = dict(kind="sell_relic", instance_id="relic-1", price=70)
        ready = dict(kind="map_ready")
        self.peer.update(phase="map", decision_id="map-1", actions=[sale, ready])
        await self.claim()
        pending = asyncio.create_task(self.submit(decision_id="map-1", action=sale))
        command = await self.take()
        self.assertEqual(command["kind"], "sell_relic")
        # No matching native button was clicked. The same offers can appear again.
        self.peer.update(decision_id="map-2")
        self.sync()
        self.write("ack", dict(request_id=command["request_id"], status="stale", reason="native_state_changed"))
        result = await pending
        self.assertEqual((result["status"], result["reason"]), ("stale", "native_state_changed"))
        self.assertEqual((result["next"], result["decision_id"]), ("act", "map-2"))

        pending = asyncio.create_task(self.submit(decision_id="map-2", action=ready, wait_ms=0))
        command = await self.take()
        self.assertEqual((command["kind"], command["decision_id"]), ("map_ready", "map-2"))
        self.write("ack", dict(request_id=command["request_id"], status="submitted"))
        self.assertEqual((await pending)["status"], "submitted")

    @with_session
    async def test_price_and_unconfirmed_purchase(self):
        item = dict(instance_id="offer", definition_id="careercard_17", type="Card", cost=None, display_cost=0, price=32,
                    play_blocked_reason="skill_only")
        self.peer.update(phase="shop", decision_id="d3", shop=dict(items=[item]), actions=[dict(item, kind="buy")])
        state = await self.claim()
        self.assertEqual(state["shop"]["items"], [])
        self.assertEqual(state["actions"]["buy"][0]["play_blocked_reason"], "skill_only")
        self.assertIsNone(state["actions"]["buy"][0]["cost"])
        buy = dict(kind="buy", instance_id="offer", price=31)
        stale = await self.submit(decision_id="d3", action=buy)
        self.assertEqual(stale["status"], "stale")
        buy["price"] = 32
        pending = asyncio.create_task(self.submit(decision_id="d3", action=buy))
        request = await self.take()
        self.assertEqual(request["price"], 32)
        self.write("ack", dict(request_id="other", status="submitted"))
        self.assertEqual((await pending)["status"], "unconfirmed")
        image = asyncio.create_task(self.client.call_tool("get_screenshot", {}))
        self.write_screenshot(await self.take("command.get_screenshot.json"))
        self.assertEqual((await image).structured_content["status"], "ok")
        state = await self.call("get_state")
        self.assertEqual((state["next"], state["verification"]["request_id"]), ("verify", request["request_id"]))
        self.assertEqual((await self.submit(decision_id="d3", action=buy))["status"], "stale")
        self.assertFalse((self.root / "command.json").exists())

    async def test_decision_survives_only_definite_publication_failure(self):
        # Inject filesystem faults in the bridge process, using real snapshots and an actual inbox.
        with patch.object(sys, "path", [str(SERVER.parent), *sys.path]):
            from companion_bridge import CompanionBridge

        bridge = CompanionBridge(self.root, {})
        self.peer.update(owner=bridge.client_id)
        self.battle()
        bridge.view()
        action = dict(decision_id="d1", steps=[dict(ref="c1", target="m1")], wait_ms=0)
        for operation in ("pathlib.Path.write_text", "os.link"):
            with patch(operation, side_effect=PermissionError()), self.assertLogs(level="WARNING"):
                denied = await bridge.act(**action)
            self.assertEqual((denied["status"], denied["decision_id"]), ("rejected", "d1"))
            self.assertFalse(bridge.command.exists())

        with patch.object(Path, "unlink", side_effect=PermissionError()), self.assertLogs(level="WARNING"):
            pending = asyncio.create_task(bridge.act(**action))
            async with asyncio.timeout(1):
                while not bridge.command.exists():
                    await asyncio.sleep(0.01)
            command = json.loads(bridge.command.read_bytes())
            self.write("ack", dict(request_id=command["request_id"], status="submitted"))
            self.assertEqual((await pending)["status"], "submitted")
        bridge.command.unlink()
        self.assertEqual((await bridge.act(**action))["status"], "stale")
        self.assertFalse(bridge.command.exists())

        self.peer.update(decision_id="d2")
        self.sync()
        action["decision_id"] = "d2"
        with patch("os.link", side_effect=OSError("unknown result")), self.assertLogs(level="WARNING"):
            unknown = await bridge.act(**action)
        self.assertEqual(unknown["status"], "unconfirmed")
        self.assertEqual((await bridge.act(**action))["status"], "stale")
        self.assertFalse(bridge.command.exists())

    @with_session
    async def test_isolated_host_control(self):
        params = StdioServerParameters(command=sys.executable, args=[str(SERVER), "--session", str(self.root),
                                                                     "--seat", "host"])
        async with Client(params, read_timeout_seconds=10) as host_client:
            self.assertNotIn("get_screenshot", {tool.name for tool in (await host_client.list_tools()).tools})

            async def host(name, **args):
                return await self.call_as(host_client, name, **args)

            encounter = dict(kind="choose_encounter", instance_id="room")
            targets = ["Node1", "Node4"]
            self.host.update(manual=False, decision_id="host-map", phase="map", shop={"items": [dict(name="host-only")]},
                             options=[dict(slot=node, text=None) for node in targets],
                             actions=[dict(encounter, targets=targets),
                                      dict(encounter, instance_id="forest", text="森林", targets=targets)])
            self.peer.update(decision_id="peer-map", phase="map", actions=[dict(kind="map_ready")])
            self.sync()
            self.assertFalse((await host("get_state"))["seat_available"])
            self.assertEqual((await host("claim_seat"))["reason"], "host_debug_disabled")
            self.host.update(debug_control=True, manual=True)
            self.sync()
            self.assertEqual((await host("claim_seat"))["status"], "rejected")
            self.assertFalse((self.root / "host.request.json").exists())

            self.host.update(manual=False)
            self.sync()
            peer = await self.claim()
            self.assertEqual(peer["seat"], "companion")
            self.assertNotIn("shop", peer)
            self.assertEqual(peer["actions"], dict(other=["map_ready"]))
            peer_schema = next(tool.input_schema for tool in (await self.client.list_tools()).tools
                               if tool.name == "act")
            self.assertNotIn("choose_encounter", json.dumps(peer_schema))
            self.assertTrue((await host("get_state"))["seat_available"])
            pending = asyncio.create_task(host("claim_seat"))
            claim = await self.take("host.request.json")
            self.assertNotEqual(claim["client_id"], self.peer["owner"])
            self.host["owner"] = claim["client_id"]
            self.sync()
            self.write("host.response", dict(request_id=claim["request_id"], status="ok"))
            here = await pending
            self.assertEqual(here["seat"], "host")
            self.assertTrue(here["seat_claimed"])
            self.assertEqual(here["actions"], dict(choose_encounter=[dict(ref="encounter1"),
                                                                    dict(ref="encounter2", text="森林")]))
            self.assertEqual(here["encounter_targets"], targets)
            self.assertEqual(here["map_nodes"], dict.fromkeys(targets))
            self.assertEqual((await self.take("host.heartbeat.json"))["client_id"], self.host["owner"])

            send = await host("send_message", text="准备好了吗？")
            self.assertEqual(send["status"], "queued")
            message = await self.take("host.request.send_message.json")
            self.host["messages"].append(dict(source="host", seq=1, text=message["text"]))
            self.sync()
            self.assertNotIn("revision", send)
            self.assertEqual(send["decision_id"], here["decision_id"])
            own = await host("wait_for_change", after_revision=here["revision"], timeout_seconds=0)
            self.assertTrue(own["timed_out"])
            self.assertEqual(own["revision"], here["revision"])
            self.assertEqual((await self.call("get_state"))["messages"], self.host["messages"])
            self.host["messages"].append(dict(source="host", seq=2, text="等等我", manual_input=True))
            self.sync()
            typed = await host("wait_for_change", after_revision=here["revision"], timeout_seconds=1)
            self.assertFalse(typed["timed_out"])
            self.assertEqual(typed["messages"][-1]["text"], "等等我")
            self.host["messages"].append(dict(source="companion", seq=3, text="好了"))
            self.sync()
            self.assertFalse((await host("wait_for_change", after_revision=typed["revision"],
                                         timeout_seconds=1))["timed_out"])

            self.assertEqual((await self.submit(client=host_client, decision_id="host-map", action=encounter))["status"],
                             "rejected")
            choose = asyncio.create_task(self.submit(client=host_client, decision_id="host-map",
                                              action=encounter | {"target_id": "Node4"}))
            ready = asyncio.create_task(self.submit(decision_id="peer-map", action=dict(kind="map_ready"), wait_ms=0))
            host_cmd, peer_cmd = await asyncio.gather(self.take("host.request.json"), self.take())
            self.assertEqual((host_cmd["kind"], peer_cmd["kind"]), ("choose_encounter", "map_ready"))
            self.assertEqual(host_cmd["target_id"], "Node4")
            self.write("ack", dict(request_id=peer_cmd["request_id"], status="submitted"))
            self.write("host.response", dict(request_id=host_cmd["request_id"], status="stale"))
            self.assertEqual((await choose)["status"], "stale")
            self.assertEqual((await ready)["status"], "submitted")
            self.battle()
            self.assertNotIn("messages", await host("send_message", text="战斗中"))
            attempt = dict(kind="overclock", instance_id="h1")
            self.host["player"].update(power=0, hand=[dict(instance_id="h1", required_power=1, cost=1)])
            self.host.update(decision_id="host-overclock", actions=[
                dict(attempt, source="relic_35", overclock_count=0, base_hp_cost=1, power_gain=1, required_power=1, cost=1)
            ])
            self.sync()
            debug = await host("get_state")
            self.assertEqual(debug["actions"]["overclock"][0]["base_hp_cost"], 1)
            self.assertEqual(debug["self"]["hand_count"], 1)
            pending = asyncio.create_task(self.submit(client=host_client, decision_id="host-overclock", action=attempt))
            request = await self.take("host.request.json")
            self.assertEqual((request["kind"], request["instance_id"]), ("overclock", "h1"))
            self.assertNotIn("target_id", request)
            self.write("host.response", dict(request_id=request["request_id"], status="submitted"))
            self.assertEqual((await pending)["actions"], {})
            self.host.update(restart_requested=True, decision_id="host-battle", actions=[dict(kind="consent_restart")])
            self.sync()
            self.assertEqual((await host("get_state"))["actions"], {})
            vote = await host_client.call_tool("act", {
                "decision_id": "host-battle", "steps": [dict(ref="consent_restart")]
            })
            self.assertEqual(vote.structured_content["status"], "rejected")
            self.assertFalse((self.root / "host.request.json").exists())
            self.host.update(debug_control=False, decision_id="host-battle", actions=[dict(kind="end_turn")],
                             events=[dict(seq=1, event="overclock", instance_id="h1", power_delta=1)])
            self.sync()
            denied = await self.submit(client=host_client, decision_id="host-battle", action=dict(kind="end_turn"))
            self.assertFalse(denied["seat_claimed"])
            self.assertEqual(denied["actions"], {})
            self.assertNotIn("hand", denied["self"])
            self.assertNotIn("inactive", denied)
            self.assertNotIn("instance_id", (await host("get_history", details=True))["events"][0])
            self.assertFalse((self.root / "host.request.json").exists())
        self.assertFalse((self.root / "host.heartbeat.json").exists())
        self.assertTrue((await self.call("get_state"))["seat_claimed"])

    @with_session
    async def test_deck_choice_can_finish_early_with_unique_physical_cards(self):
        self.battle()
        self.peer["player"]["hand_ready"] = False
        self.peer.update(selection="Deck", selection_cards=[
            dict(instance_id="card-a", definition_id="card_2"),
            dict(instance_id="card-b", definition_id="card_3"),
        ], actions=[dict(kind="choose_cards", selection_type="Deck", early_finish=True,
                         min=0, max=2, selected_ids=[], instance_ids=["card-a", "card-b"])])
        state = await self.claim()
        self.assertTrue(state["decision_ready"])
        offer = state["actions"]["choose_cards"][0]
        self.assertTrue(offer["early_finish"])
        self.assertEqual(offer["instance_ids"], ["i1", "i2"])
        self.assertEqual([item["instance_id"] for item in state["selection_cards"]], offer["instance_ids"])
        for ids in (["i1", "i1"], ["i3"], ["card-a"]):
            denied = await self.submit(decision_id="d1",
                                     action=dict(kind="choose_cards", instance_ids=ids))
            self.assertEqual(denied["status"], "rejected")
        self.assertFalse((self.root / "command.json").exists())

        pending = asyncio.create_task(self.submit(decision_id="d1",
                                                action=dict(kind="choose_cards", instance_ids=["i1"])))
        request = await self.take()
        self.assertEqual(request["instance_ids"], ["card-a"])
        self.peer.pop("selection")
        self.peer.pop("selection_cards")
        self.peer["player"]["hand_ready"] = True
        self.peer.update(decision_id="d2", actions=[dict(kind="end_turn")])
        self.sync()
        self.write("ack", dict(request_id=request["request_id"], status="submitted"))
        result = await pending
        self.assertEqual(result["status"], "submitted")
        self.assertNotIn("selection", result)

    @with_session
    async def test_hand_choices_link_selected_and_transformed_copies_by_ui_instance(self):
        self.battle()
        card = dict(definition_id="card_1", card_id="copy")
        self.peer["player"]["hand"] = [dict(card, instance_id="copy/2"), dict(card, instance_id="copy/1")]
        self.peer.update(selection="Burn", actions=[
            dict(kind="choose_cards", selection_type="Burn", min=1, max=1,
                 selected_ids=["copy/2"], instance_ids=["copy/1"]),
            dict(kind="deselect_card", selection_type="Burn", instance_id="copy/2", card_id="copy"),
        ])
        self.sync()
        state = await self.claim()
        offer = state["actions"]["choose_cards"][0]
        selected, available = state["inactive"]["hand"]
        self.assertEqual(offer["selected_ids"], [selected["instance_id"]])
        self.assertEqual(offer["instance_ids"], [available["instance_id"]])
        self.assertEqual(state["actions"]["deselect_card"][0]["instance_id"], selected["instance_id"])
        self.assertNotIn("copy/", json.dumps(state))
        denied = await self.call("act", decision_id="d1",
                                 steps=[dict(ref="choose_cards", instance_ids=offer["selected_ids"])])
        self.assertEqual(denied["status"], "rejected")
        self.assertFalse((self.root / "command.json").exists())

    @with_session
    async def test_deselect_requires_the_current_local_selected_row(self):
        self.battle()
        deck_pick = dict(kind="deselect_card", instance_id="card-a/row1")
        self.host.update(selection="Deck", actions=[dict(kind="deselect_card", selection_type="Deck",
                                                       instance_id="host/row", card_id="host")])
        self.peer.update(selection="Deck", actions=[
            dict(deck_pick, selection_type="Deck", card_id="card-a"),
            dict(kind="deselect_card", selection_type="Deck", instance_id="broken/row"),
            dict(kind="deselect_card", selection_type="Burn", instance_id="stale/hand", card_id="stale"),
        ])
        state = await self.claim()
        self.assertEqual(state["actions"], dict(deselect_card=[dict(ref="x1", instance_id="i1", selection_type="Deck")]))
        for wrong_id in ("card-a", "card-a/row2", "host/row", "stale/hand"):
            denied = await self.submit(decision_id="d1", action=dict(deck_pick, instance_id=wrong_id))
            self.assertEqual(denied["status"], "rejected")
        self.assertFalse((self.root / "command.json").exists())

        pending = asyncio.create_task(self.submit(decision_id="d1", action=deck_pick))
        request = await self.take()
        self.assertEqual((request["kind"], request["instance_id"]), ("deselect_card", "card-a/row1"))
        self.assertNotIn("card_id", request)
        self.peer.update(decision_id="d2", actions=[
            dict(kind="choose_cards", selection_type="Deck", min=0, max=1, early_finish=True,
                 selected_ids=[], instance_ids=["card-a"]),
        ])
        self.sync()
        self.write("ack", dict(request_id=request["request_id"], status="submitted"))
        result = await pending
        self.assertEqual((result["status"], result["selection"]), ("submitted", "Deck"))
        stale = await self.submit(decision_id="d1", action=deck_pick)
        self.assertEqual(stale["status"], "stale")
        self.assertFalse((self.root / "command.json").exists())

    @with_session
    async def test_reconnect_and_selection(self):
        self.battle()
        self.peer.update(selection="Deck", selection_cards=[dict(instance_id="choice", definition_id="card_2")],
                         actions=[dict(kind="choose_cards", min=1, max=1, instance_ids=["choice"])])
        state = await self.claim()
        self.assertEqual(state["selection_cards"], [dict(instance_id="i1", definition_id="card_2")])
        self.assertIn("card_2", state["definitions"])
        self.write("companion", self.peer | {"events": [None]})
        self.assertFalse((await self.call("get_state"))["connected"])
        self.host.update(run_id="next", in_battle=False, battle_id=None)
        self.peer.pop("selection")
        self.peer.pop("selection_cards")
        seal = dict(definition_id="enchtag_16", instance_id="pending-seal")
        enchant = dict(kind="choose_enchant_card", instance_id="choice", price=20)
        self.peer.update(run_id="next", phase="card_selection", in_battle=False, battle_id=None,
                         decision_id="reward", owner=None,
                         enchantment=dict(seal, price=20),
                         actions=[dict(enchant, seal=seal), dict(kind="skip_reward"), dict(kind="acknowledge_item")])
        self.sync()
        state = await self.claim()
        preview = state["actions"]["choose_enchant_card"][0]
        self.assertEqual(preview, dict(ref=preview["ref"], price=20))
        self.assertEqual(state["enchantment"]["definition_id"], seal["definition_id"])
        self.assertEqual(state["actions"]["other"], ["skip_reward", "acknowledge_item"])
        self.assertNotIn("selection_cards", state)
        outdated = await self.submit(decision_id="reward", action=enchant | {"price": 19})
        self.assertEqual(outdated["status"], "stale")
        pending = asyncio.create_task(self.submit(decision_id="reward", action=enchant))
        request = await self.take()
        self.assertEqual(request["price"], 20)
        self.write("ack", dict(request_id=request["request_id"], status="submitted"))
        result = await pending
        self.assertEqual(result["status"], "submitted")
        self.assertEqual(result["receipts"][0]["instance_id"], "choice")

    @with_session
    async def test_expired_companion_stops_wait_even_when_host_keeps_publishing(self):
        state = await self.claim()
        # Only the companion publisher stalls. Use the original file's remaining lifetime.
        os.utime(self.root / "companion.json", (time.time() - 4,) * 2)
        self.assertTrue((await self.call("get_state"))["connected"])
        self.write("host", self.host)
        async with asyncio.timeout(3):
            for until_decision in (True, False):
                state = await self.call("wait_for_change", after_revision=state["revision"],
                                        until_decision=until_decision, timeout_seconds=30)
                self.assertEqual((state["next"], state["reason"]), ("stop", "disconnected"))
                self.assertFalse(state["connected"])
                self.assertFalse(state["timed_out"])
                self.assertNotIn("snapshot_status", state)
            while (self.root / "heartbeat.json").exists():
                await asyncio.sleep(0.05)
        self.sync()
        self.assertTrue((await self.call("get_state"))["seat_claimed"])

    @with_session
    async def test_only_current_session_quit_stops_fresh_pair_and_allows_new_session(self):
        session = "a" * 32
        self.host["session_id"] = self.peer["session_id"] = session
        self.sync()
        (self.root / f"host-{'b' * 32}.quit").touch()
        state = await self.claim()
        marker = self.root / f"host-{session}.quit"
        marker.touch()
        stopped = await self.call("wait_for_change", after_revision=state["revision"],
                                  until_decision=True, timeout_seconds=0)
        self.assertFalse(stopped["timed_out"])
        self.assertEqual((stopped["next"], stopped["reason"]), ("stop", "disconnected"))
        self.assertFalse(stopped["connected"])
        self.assertFalse(stopped["seat_claimed"])
        marker.unlink()
        self.assertEqual((await self.call("get_state"))["next"], "stop")
        self.host["session_id"] = self.peer["session_id"] = "c" * 32
        self.host["run_id"] = self.peer["run_id"] = "run2"
        self.peer["owner"] = None
        self.sync()
        self.assertEqual((await self.call("get_state"))["next"], "claim")

    @with_session
    async def test_snapshot_gap_blocks_writes_and_waits_for_fresh_decision(self):
        self.battle()
        before = await self.claim()
        self.write("companion", {})
        missing = await self.call("get_state")
        self.assertEqual(missing["snapshot_status"], "unavailable")
        self.assertIsNone(missing["seat_claimed"])
        self.assertEqual(missing["actions"], {})
        denied = await self.submit(decision_id="d1",
                                 action=dict(kind="play_card", instance_id="a2", target_id="m1"))
        self.assertEqual((denied["status"], denied["reason"]), ("rejected", "snapshot_unavailable"))
        self.assertFalse((self.root / "command.json").exists())
        pending = asyncio.create_task(self.call("wait_for_change", after_revision=before["revision"],
                                                until_decision=True, timeout_seconds=2))
        await asyncio.sleep(0.12)
        self.assertFalse(pending.done())
        self.peer["decision_id"] = "fresh"
        self.sync()
        fresh = await pending
        self.assertTrue(fresh["seat_claimed"])
        self.assertEqual(fresh["decision_id"], "fresh")
        self.peer.update(manual=True, owner=None)
        self.write("companion", self.peer)
        self.write("host", {})
        taken = await self.call("wait_for_change", after_revision=fresh["revision"],
                                until_decision=True, timeout_seconds=1)
        self.assertFalse(taken["timed_out"])
        self.assertNotIn("snapshot_status", taken)
        self.assertIs(taken["seat_claimed"], False)

    @with_session
    async def test_missing_peer_snapshot_preserves_face_baseline_until_takeover(self):
        self.battle()
        card = dict(instance_id="a2", definition_id="card_1", name="法杖敲头", effect="造成5点伤害。")
        self.peer["player"].update(hand_ready=True, hand=[card], career=dict(definition_id="career_1"),
                                   statuses=[dict(definition_id="buff_flow", stacks=1)])
        before = await self.claim()
        self.assertTrue(before["decision_ready"])

        (self.root / "host.json").unlink()
        gap = await self.call_wire(self.client, "wait_for_change", after_revision=before["revision"], timeout_seconds=0)
        self.assertEqual(gap["base"], before["revision"])
        self.assertEqual((gap["next"], gap["snapshot_status"]), ("wait", "unavailable"))
        self.assertTrue({"faces", "self", "definitions", "statuses"}.isdisjoint(gap))
        waiting = self.apply_delta(before, gap)
        self.assertFalse(waiting["decision_ready"])
        self.assertEqual(waiting["actions"], {})
        self.assertEqual(waiting["self"], before["self"])

        self.write("host", self.host)
        recovery = await self.call_wire(self.client, "wait_for_change", after_revision=waiting["revision"],
                                        timeout_seconds=0)
        self.assertEqual(recovery["base"], waiting["revision"])
        self.assertTrue({"faces", "definitions", "statuses", "status_fields"}.isdisjoint(recovery))
        restored = self.apply_delta(waiting, recovery)
        self.assertNotIn("snapshot_status", restored)
        self.assertEqual(restored["next"], "act")
        self.assertTrue(restored["decision_ready"])
        self.assertEqual(restored["actions"], before["actions"])

        owner = self.peer["owner"]
        self.peer.update(owner="new-owner", manual=True)
        self.sync()
        taken = await self.call_wire(self.client, "wait_for_change", after_revision=restored["revision"],
                                     timeout_seconds=0)
        self.assertNotIn("base", taken)
        self.assertFalse(taken["seat_claimed"])
        self.assertEqual(taken["next"], "stop")

        self.peer.update(owner=owner, manual=False)
        self.sync()
        fresh = await self.call_wire(self.client, "wait_for_change", after_revision=restored["revision"], timeout_seconds=0)
        self.assertNotIn("base", fresh)
        self.assertEqual(fresh["faces"], {"f1": ["card_1", card["name"], card["effect"]]})

    @with_session
    async def test_unit_status_deltas_preserve_order_and_replace_ambiguous_rows(self):
        self.battle()
        flow = dict(definition_id="buff_flow", stacks=1)
        toxin = dict(definition_id="buff_toxin", stacks=2)
        weak = dict(definition_id="buff_weak", stacks=3)
        self.peer["player"]["statuses"] = [flow, toxin]
        enemy = dict(instance_id="m1", statuses=[flow, toxin, weak])
        self.peer["enemies"] = [enemy]
        before = await self.claim()
        self.peer["player"]["statuses"] = [dict(flow, stacks=4), toxin, weak]
        enemy["statuses"] = [flow, weak]
        self.sync()
        update = await self.call_wire(self.client, "wait_for_change", after_revision=before["revision"],
                                      timeout_seconds=0)
        self.assertEqual(update["self"]["statuses"], {"set": [["心流", 4], before["enemies"][0]["statuses"][2]]})
        self.assertEqual(update["enemies"]["m1"]["statuses"], {"drop": ["毒素"]})
        current = self.apply_delta(before, update)
        self.assertEqual(current, (await self.call("get_state")) | dict(timed_out=False))
        self.peer["player"]["statuses"].reverse()
        enemy["statuses"] = [flow, weak, weak]
        self.sync()
        changed = await self.call_wire(self.client, "wait_for_change", after_revision=current["revision"],
                                       timeout_seconds=0)
        self.assertEqual(changed["self"]["statuses"], current["self"]["statuses"][::-1])
        self.assertIsInstance(changed["enemies"]["m1"]["statuses"], list)
        self.assertEqual(self.apply_delta(current, changed), (await self.call("get_state")) | dict(timed_out=False))

    @with_session
    async def test_wait_changes_only_visible_unit_fields_and_new_events(self):
        self.battle()
        self.peer.update(enemies=[dict(instance_id="m1", hp=20, shield=3), dict(instance_id="m2", hp=8)],
                         events=[dict(seq=i, event="damage", target_id="m1", amount=1) for i in range(1, 7)])
        self.sync()
        before = await self.claim()
        self.peer["enemies"][0]["hp"] = 19
        del self.peer["enemies"][0]["shield"]
        self.peer["events"].append(dict(seq=7, event="damage", target_id="m1", amount=1))
        self.sync()
        update = await self.call_wire(self.client, "wait_for_change", after_revision=before["revision"],
                                      timeout_seconds=0)
        self.assertEqual(update["enemies"], {"m1": {"hp": 19, "removed": ["shield"]}})
        self.assertEqual(update["recent_events"]["keep"], 5)
        self.assertEqual([event["seq"] for event in update["recent_events"]["add"]], [7])
        self.assertNotIn("actions", update)
        current = self.apply_delta(before, update)
        self.assertEqual(current, (await self.call("get_state")) | dict(timed_out=False))
        self.peer["enemies"].reverse()
        self.sync()
        reordered = await self.call_wire(self.client, "wait_for_change", after_revision=current["revision"],
                                         timeout_seconds=0)
        self.assertEqual([unit["id"] for unit in reordered["enemies"]], ["m2", "m1"])

    @with_session
    async def test_act_and_wait_deltas_rebuild_the_next_window(self):
        money = dict(kind="choose_reward", instance_id="coins", reward_type="Money", expected_gain=5)
        finish = dict(kind="finish_rewards")
        self.peer["player"].update(money=13, current_build=dict(relics=[dict(definition_id="relic_1")]))
        self.peer.update(phase="rewards", decision_id="coins", actions=[money, finish], card_rewards_remaining=0)
        await self.claim()
        before = await self.call("get_state", raw=True)
        self.assertIn("relic_1", before["definitions"])
        pending = asyncio.create_task(self.call_wire(self.client, "act", decision_id=before["decision_id"],
                                                     steps=["r1"]))
        command = await self.take()
        self.peer["player"]["money"] += 5
        self.peer.update(decision_id="finish", actions=[finish])
        self.sync()
        self.write("ack", dict(request_id=command["request_id"], status="submitted"))
        paid = await pending
        self.assertEqual(paid["self"], dict(money=18))
        self.assertNotIn("definitions", paid)
        self.assertNotIn("phase", paid)
        self.assertIn(["actions", "choose_reward"], paid["removed"])
        current = self.apply_delta(before, paid)
        self.assertEqual(current["actions"], dict(other=["finish_rewards"]))
        self.assertEqual(current["receipts"][0]["money_delta"], 5)

        await self.call("get_build")
        self.peer.update(phase="item", decision_id="popup", actions=[dict(kind="acknowledge_item")])
        self.sync()
        changed = await self.call_wire(self.client, "wait_for_change", after_revision=current["revision"],
                                       timeout_seconds=0)
        self.assertNotIn("self", changed)
        self.assertIn("card_rewards_remaining", changed["removed"])
        popup = self.apply_delta(current, changed)
        self.assertEqual(popup["actions"], dict(other=["acknowledge_item"]))
        full = await self.call("get_state")
        self.assertEqual(popup, full | dict(timed_out=False))
        missed = await self.call_wire(self.client, "wait_for_change", after_revision=before["revision"],
                                      timeout_seconds=0)
        self.assertEqual(missed, popup)

    @with_session
    async def test_reward_window_hides_internal_ids_and_binds_short_ref_to_the_exact_decision(self):
        run, save = "a" * 32, "b" * 32
        window = "c" * 32
        relics = [dict(definition_id="relic_1", instance_id=f"relic-copy-{i}") for i in (1, 2)]
        for seat in self.host, self.peer:
            seat.update(run_id=run, adventure_id=save, battle_id=save + "-11", battle_number=11, phase="rewards")
            seat["player"]["career"] = dict(definition_id="career_1", instance_id="career-instance")
        self.peer["player"].update(money=13, current_build=dict(relics=relics))
        money = dict(kind="choose_reward", instance_id="money-button", reward_type="Money", expected_gain=5)
        card = dict(kind="choose_reward", instance_id="card-button", reward_type="Card",
                    text="卡牌", description="选择卡牌")
        self.peer.update(decision_id=window, actions=[money, card], card_rewards_remaining=1)
        self.sync()
        state = await self.claim()
        first = state["decision_id"]
        self.assertLess(len(first), len(window))
        self.assertEqual(state["battle_number"], 11)
        self.assertEqual((await self.call("get_state"))["decision_id"], first)
        self.peer.update(decision_id=window[:-1] + "d")
        self.sync()
        stale = await self.call("act", decision_id=first, steps=["r1"])
        self.assertEqual(stale["status"], "stale")
        self.assertNotEqual(stale["decision_id"], first)
        self.assertFalse((self.root / "command.json").exists())
        task = asyncio.create_task(self.call("act", decision_id=stale["decision_id"], steps=["r1"]))
        command = await self.take()
        self.assertEqual((command["decision_id"], command["instance_id"]), (self.peer["decision_id"], "money-button"))
        self.peer["player"]["money"] += 5
        self.peer.update(decision_id="e" * 32, actions=[card])
        self.sync()
        self.write("ack", dict(request_id=command["request_id"], status="submitted"))
        reward = await task
        self.assertEqual(reward["receipts"][0]["money_delta"], 5)
        self.assertEqual(reward["actions"]["choose_reward"], [dict(ref="r1", reward_type="Card")])
        self.assertEqual(reward["self"]["equipped_relics"], [dict(definition_id="relic_1")] * 2)
        self.assertIn("Description", reward["definitions"]["relic_1"])
        self.assertEqual(reward["definitions"]["relic_1"], state["definitions"]["relic_1"])
        for frame in (state, stale, reward, await self.call("get_build"), await self.call("get_history")):
            for key in ("run_id", "adventure_id", "battle_id", "request_id"):
                self.assertNotIn(key, frame)
            self.assertNotIn("instance_id", json.dumps(frame))
        raw = (await self.call("get_state", raw=True))["raw"]
        self.assertEqual((raw["run_id"], raw["adventure_id"], raw["battle_id"]), (run, save, save + "-11"))
        self.assertEqual(raw["actions"], [card])
        self.assertEqual((await self.call("get_build", details=True))["current_build"]["relics"], relics)

    @with_session
    async def test_reward_replaced_by_popup_reports_new_phase_without_repeating_action(self):
        self.peer.update(phase="rewards", card_rewards_remaining=0, decision_id="end",
                         actions=[dict(kind="finish_rewards")])
        self.sync()
        await self.claim()
        self.peer.update(phase="item", decision_id="item", actions=[dict(kind="acknowledge_item")])
        self.sync()
        reply = await self.submit(decision_id="end", action=dict(kind="finish_rewards"))
        self.assertEqual((reply["status"], reply["previous_phase"], reply["phase"]), ("stale", "rewards", "item"))
        self.assertEqual(reply["actions"], dict(other=["acknowledge_item"]))
        self.assertFalse((self.root / "command.json").exists())

    @with_session
    async def test_wait_until_decision_skips_map_housekeeping_and_wakes_once_for_ready(self):
        deck = dict(kind="open_deck")
        self.peer.update(phase="adventure", waiting_for_team=True, actions=[])
        before = await self.claim()
        options = dict(until_decision=True, timeout_seconds=0)
        self.peer.update(decision_id="after-shop", actions=[deck])
        self.host["player"]["money"] = 20
        self.sync()
        waiting = await self.call("wait_for_change", after_revision=before["revision"], **options)
        self.assertTrue(waiting["timed_out"])
        self.assertEqual(waiting["actions"], dict(other=["open_deck"]))
        self.assertEqual(waiting["host"]["money"], 20)

        self.peer.update(phase="map", decision_id="map", options=[dict(slot="A", text=None)],
                         actions=[deck, dict(kind="sell_relic", instance_id="r1", price=5),
                                  dict(kind="unequip_relic", instance_id="r1")])
        self.sync()
        route = await self.call("wait_for_change", after_revision=waiting["revision"], **options)
        self.assertTrue(route["timed_out"])
        self.assertEqual(route["map_nodes"], {"A": None})
        self.assertEqual((await self.call("get_state", raw=True))["raw"]["actions"], self.peer["actions"])
        self.peer["options"][0]["text"] = "森林"
        self.sync()
        changed = await self.call("wait_for_change", after_revision=route["revision"], timeout_seconds=0)
        self.assertFalse(changed["timed_out"])
        self.assertEqual(changed["map_nodes"], {"A": "森林"})

        self.peer["actions"].append(dict(kind="map_ready"))
        self.sync()
        await self.call("get_build")  # A read can observe the new decision before the waiter polls.
        self.host["player"]["money"] = 10
        self.sync()
        ready = await self.call("wait_for_change", after_revision=changed["revision"], **options)
        self.assertFalse(ready["timed_out"])
        self.assertIn("map_ready", ready["actions"]["other"])
        self.peer["options"][0]["text"] = "营地"
        self.sync()
        quiet = await self.call("wait_for_change", after_revision=ready["revision"], **options)
        self.assertTrue(quiet["timed_out"])
        self.assertGreater(quiet["revision"], ready["revision"])
        self.peer.update(phase="event", decision_id="event", actions=[dict(kind="advance_dialogue")])
        self.sync()
        event = await self.call("wait_for_change", after_revision=quiet["revision"], **options)
        self.assertFalse(event["timed_out"])
        self.assertEqual(event["decision_id"], "event")

    @with_session
    async def test_wait_until_decision_wakes_once_for_book_sale_while_waiting_for_host(self):
        self.peer.update(phase="map", decision_id="map", actions=[dict(kind="open_deck")])
        before = await self.claim()
        options = dict(until_decision=True, timeout_seconds=0)
        self.peer["actions"].append(dict(kind="sell_relic", definition_id="relic_63", instance_id="book", price=7))
        self.sync()
        sale = await self.call("wait_for_change", after_revision=before["revision"], **options)
        self.assertFalse(sale["timed_out"])
        self.host["player"]["money"] = 15
        self.sync()
        unchanged = await self.call("wait_for_change", after_revision=sale["revision"], **options)
        self.assertTrue(unchanged["timed_out"])

    @with_session
    async def test_wait_until_decision_tracks_battle_targets_and_new_windows(self):
        self.battle()
        state = await self.claim()
        options = dict(until_decision=True, timeout_seconds=0)
        self.peer["recent_emotes"] = [dict(source="companion", name="挥手", seq=1)]
        self.sync()
        own = await self.call("wait_for_change", after_revision=state["revision"], **options)
        self.assertTrue(own["timed_out"])
        self.peer["actions"][0]["targets"] = ["m2"]
        self.sync()
        targets = await self.call("wait_for_change", after_revision=own["revision"], **options)
        self.assertFalse(targets["timed_out"])
        self.assertEqual(targets["actions"]["play_card"][0]["targets"], ["m2"])
        self.peer.update(decision_id="d2", animating=True)
        self.sync()
        fresh = await self.call("wait_for_change", after_revision=targets["revision"], **options)
        self.assertFalse(fresh["timed_out"])
        self.assertEqual(fresh["decision_id"], "d2")
        self.peer["animating"] = False
        self.sync()
        settled = await self.call("wait_for_change", after_revision=fresh["revision"], **options)
        self.assertFalse(settled["timed_out"])
        self.host["restart_requested"] = True
        self.peer.update(decision_id=None, actions=[])
        self.sync()
        restart = await self.call("wait_for_change", after_revision=settled["revision"], **options)
        self.assertFalse(restart["timed_out"])
        self.assertTrue(restart["restart_requested"])

    @with_session
    async def test_wait_until_decision_skips_incomplete_battle_updates_and_returns_on_disconnect(self):
        self.battle()
        self.peer.update(decision_id=None, actions=[])
        self.peer["player"]["skills"] = [dict(instance_id="skill", definition_id="careercard_2", cooldown=1)]
        self.sync()
        before = await self.claim()
        self.assertFalse(before["decision_ready"])

        self.host["events"] = [dict(seq=1, round=2, event="submitted", kind="play_card", instance_id="h1")]
        self.sync()
        options = dict(until_decision=True, timeout_seconds=0)
        other_play = await self.call("wait_for_change", after_revision=before["revision"], **options)
        self.assertTrue(other_play["timed_out"])
        self.assertGreater(other_play["revision"], before["revision"])
        self.assertEqual(other_play["recent_events"][-1]["instance_id"], "h1")

        drawn = dict(kind="play_card", instance_id="drawn", targets=["m1"])
        self.peer.update(decision_id="drawing", actions=[drawn])
        self.peer["player"]["hand_ready"] = False
        self.sync()
        drawing = await self.call("wait_for_change", after_revision=other_play["revision"], **options)
        self.assertTrue(drawing["timed_out"])
        self.assertFalse(drawing["decision_ready"])
        self.assertGreater(drawing["revision"], other_play["revision"])
        self.assertEqual((drawing["next"], drawing["actions"]), ("wait", {}))
        self.assertFalse(drawing["self"]["hand_ready"])
        self.assertEqual(drawing["inactive"], before["inactive"])
        self.assertEqual(drawing["definitions"], before["definitions"])

        waiter = asyncio.create_task(self.call("wait_for_change", after_revision=drawing["revision"],
                                              until_decision=True, timeout_seconds=2))
        self.assertEqual((await self.call("get_state"))["revision"], drawing["revision"])
        self.peer["player"]["hand_ready"] = True
        self.sync()
        ready = await waiter
        self.assertFalse(ready["timed_out"])
        self.assertTrue(ready["decision_ready"])
        self.assertEqual((ready["decision_id"], ready["actions"]), ("drawing", dict(play_card=[dict(ref="c1", targets=["m1"])])))

        waiter = asyncio.create_task(self.call("wait_for_change", after_revision=ready["revision"],
                                              until_decision=True, timeout_seconds=2))
        self.assertEqual((await self.call("get_state"))["revision"], ready["revision"])
        self.host["connected"] = False
        self.sync()
        disconnected = await waiter
        self.assertFalse(disconnected["timed_out"])
        self.assertFalse(disconnected["connected"])
        self.assertFalse(disconnected["decision_ready"])
        repeated = await self.call("wait_for_change", after_revision=disconnected["revision"], timeout_seconds=0)
        self.assertEqual((repeated["next"], repeated["reason"], repeated["timed_out"]),
                         ("stop", "disconnected", False))

    @with_session
    async def test_wait_keeps_lease_and_allows_other_calls(self):
        state = await self.claim()
        heartbeat = self.root / "heartbeat.json"
        first = heartbeat.stat().st_mtime_ns
        waiter = asyncio.create_task(self.call("wait_for_change", after_revision=state["revision"], timeout_seconds=8))
        for _ in range(6):
            await asyncio.sleep(0.9)
            self.sync()
        self.assertGreater(heartbeat.stat().st_mtime_ns, first)
        self.assertTrue((await self.call("get_state"))["seat_claimed"])
        self.assertFalse(waiter.done())
        self.host["messages"].append(dict(source="host", seq=1, text="现在呢？"))
        self.sync()
        result = await waiter
        self.assertFalse(result["timed_out"])
        self.assertEqual(result["messages"], self.host["messages"])

    @unittest.skipUnless(os.name == "nt", "Windows file sharing")
    @with_session
    async def test_locked_snapshot_does_not_revoke_or_extend_lease(self):
        import _winapi

        self.battle()
        await self.claim()
        heartbeat = self.root / "heartbeat.json"
        for filename in ("host.json", "companion.json"):
            stamp = heartbeat.stat().st_mtime_ns
            handle = _winapi.CreateFile(str(self.root / filename), _winapi.GENERIC_READ, 0,
                                        0, _winapi.OPEN_EXISTING, 0, 0)
            try:
                locked = await self.call("get_state")
                self.assertFalse(locked["connected"])
                self.assertFalse(locked["actions"])
                play = dict(kind="play_card", instance_id="a2", target_id="m1")
                denied = await self.submit(decision_id="d1", action=play)
                self.assertEqual(denied["status"], "rejected")
                self.assertFalse((self.root / "command.json").exists())
                await asyncio.sleep(1.1)
                self.assertEqual(heartbeat.stat().st_mtime_ns, stamp)
            finally:
                _winapi.CloseHandle(handle)
            async with asyncio.timeout(2):
                while heartbeat.stat().st_mtime_ns == stamp:
                    await asyncio.sleep(0.05)
            self.assertTrue((await self.call("get_state"))["seat_claimed"])
        self.peer.update(owner=None, manual=True)
        self.sync()
        async with asyncio.timeout(1):
            while heartbeat.exists():
                await asyncio.sleep(0.05)


if __name__ == "__main__":
    unittest.main()
