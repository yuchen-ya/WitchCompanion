# /// script
# requires-python = ">=3.12"
# dependencies = ["mcp==2.3.0"]
# ///
"""Exercise the loopback server against isolated native seat snapshots."""

import asyncio
import json
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

import httpx2
from mcp import Client


ROOT = Path(__file__).resolve().parents[1]
SERVER = ROOT / "scripts" / "companion_mcp.py"
SESSION = "a" * 32
PREVIOUS_SESSION = "b" * 32

sys.path.insert(0, str(SERVER.parent))
from companion_bridge import CompanionBridge


class LocalMcpTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        base = ROOT / "build" / "inspect"
        base.mkdir(parents=True, exist_ok=True)
        self.root = Path(self.enterContext(TemporaryDirectory(prefix="local-http-", dir=base))) / "ai1"
        self.root.mkdir()

    def publish(self, name, data):
        target = self.root / (name + ".json")
        temp = target.with_suffix(".tmp")
        temp.write_text(json.dumps(data), encoding="utf-8")
        deadline = time.monotonic() + 0.5
        while True:
            try:
                temp.replace(target)
                return
            except PermissionError as error:
                if getattr(error, "winerror", None) not in (5, 32) or time.monotonic() >= deadline:
                    raise
                time.sleep(0.01)

    def sync(self, *, session=SESSION, owner=None):
        common = dict(session_id=session, run_id="run1", connected=True, in_battle=False, phase="lobby")
        self.publish("host", dict(common, seat="host", player={}))
        self.publish("companion", dict(common, seat="companion", owner=owner, player={}, manual=False))

    async def launch(self, *, idle_seconds=None):
        if idle_seconds is None:
            args = [str(SERVER), "--session", str(self.root), "--local-http", SESSION]
        else:
            args = ["-c", (
                "import asyncio, sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]); "
                "import companion_mcp as m; m.HTTP_IDLE_SECONDS = float(sys.argv[4]); "
                "asyncio.run(m.run_local_http(Path(sys.argv[2]), sys.argv[3]))"
            ), str(SERVER.parent), str(self.root), SESSION, str(idle_seconds)]
        process = await asyncio.create_subprocess_exec(sys.executable, "-B", *args,
                                                       stdin=asyncio.subprocess.PIPE,
                                                       stdout=asyncio.subprocess.PIPE,
                                                       stderr=asyncio.subprocess.PIPE)

        async def stop():
            process.stdin.close()
            try:
                await asyncio.wait_for(process.wait(), 5)
            except TimeoutError:
                process.kill()
                await process.wait()

        self.addAsyncCleanup(stop)
        return process

    async def read_url(self, process):
        ready = (await asyncio.wait_for(process.stdout.readline(), 10)).decode().strip()
        self.assertTrue(bool(re.fullmatch(r"WC_URL:http://127\.0\.0\.1:\d+/[A-Za-z0-9_-]{43}", ready)),
                        "Expected one ready line with a fresh loopback URL.")
        self.assertFalse(ready.endswith(SESSION))
        return ready.removeprefix("WC_URL:")

    async def check_exit(self, process):
        self.assertEqual(await asyncio.wait_for(process.wait(), 5), 0)
        self.assertFalse((self.root / "heartbeat.json").exists())
        self.assertTrue(not await process.stdout.read(), "Unexpected output after the ready line.")
        self.assertTrue(b"127.0.0.1:" not in await process.stderr.read(), "Unexpected URL in the subprocess log.")

    async def claim(self, client):
        state = await client.call_tool("get_state", {})
        self.assertTrue(state.structured_content["seat_available"])
        pending = asyncio.create_task(client.call_tool("claim_seat", {}))
        command = self.root / "command.json"
        async with asyncio.timeout(5):
            while not command.exists():
                await asyncio.sleep(0.01)
        request = json.loads(command.read_bytes())
        command.unlink()
        self.assertEqual(request["kind"], "claim_seat")
        owner = request["client_id"]
        self.sync(owner=owner)
        self.publish("ack", dict(request_id=request["request_id"], status="ok"))
        state = await pending
        self.assertTrue(state.structured_content["seat_claimed"])
        self.assertNotIn("base", state.structured_content)
        heartbeat = self.root / "heartbeat.json"
        async with asyncio.timeout(5):
            while not heartbeat.exists():
                await asyncio.sleep(0.01)
        self.assertEqual(json.loads(heartbeat.read_bytes())["client_id"], owner)
        return heartbeat

    async def test_http_queue_receipt_keeps_the_last_state_revision_usable(self):
        self.sync()
        process = await self.launch()
        url = await self.read_url(process)
        async with Client(url, read_timeout_seconds=5) as client:
            await self.claim(client)
            first = await client.call_tool("get_state", {"raw": True})
            self.assertNotIn("base", first.structured_content)
            self.assertIn("raw", first.structured_content)
            self.assertEqual(first.structured_content["emotes"], [])
            message = await client.call_tool("send_message", {"text": "出发吧"})
            self.assertEqual(message.structured_content["status"], "queued")
            self.assertLessEqual(len(message.content[0].text.encode()), 256)
            self.assertNotIn("revision", message.structured_content)
            revision = first.structured_content["revision"]
            waited = await client.call_tool("wait_for_change", {"after_revision": revision, "timeout_seconds": 0})
            self.assertEqual(waited.structured_content, dict(base=revision, revision=revision, next="wait", timed_out=True))
            for result in (first, message, waited):
                self.assertEqual(json.loads(result.content[0].text), result.structured_content)

    async def test_paid_reserve_slot_and_reward_on_one_http_seat(self):
        self.sync()
        process = await self.launch()
        url = await self.read_url(process)
        async with Client(url, read_timeout_seconds=5) as client:
            heartbeat = await self.claim(client)
            owner = json.loads(heartbeat.read_bytes())["client_id"]
            cards = [dict(instance_id=f"candidate-{i}", definition_id="card_1", name="法杖敲头",
                          effect="造成5点伤害", rarity=1, cost=1, tags=[]) for i in range(3)]
            build = dict(deck=[dict(instance_id="keep", definition_id="card_1")],
                         reserve=[dict(instance_id="spare", definition_id="card_1")])
            player = dict(deck_count=1, deck_max=1, deck_min=1, money=22, reserve_count=1, reserve_max=1,
                          current_build=build)
            seat = dict(session_id=SESSION, run_id="run1", seat="companion", connected=True, in_battle=False,
                        manual=False, owner=owner, player=player)
            panel = dict(candidates=cards, reserve_count=1, reserve_max=1, blocked_reason="reserve_full")
            close = dict(kind="close_deck")
            remove = dict(kind="decompose_card", instance_id="spare", price=22)
            choice = dict(kind="choose_reward", instance_id="candidate-1")
            blockers = [dict(instance_id="keep", zone="deck", move="deck_min", remove="deck_min"),
                        dict(instance_id="spare", zone="reserve", move="deck_max")]

            def show(phase, decision, actions, **extra):
                self.publish("companion", dict(seat, phase=phase, decision_id=decision, actions=actions, **extra))

            async def call(tool, **args):
                result = await client.call_tool(tool, args)
                self.assertFalse(result.is_error, result.content)
                self.assertEqual(json.loads(result.content[0].text), result.structured_content)
                return result.structured_content

            async def submit(decision, action):
                step = {"ref": {"choose_reward": "r1", "decompose_card": "d1"}.get(action["kind"], action["kind"])}
                if "price" in action:
                    step["price"] = action["price"]
                pending = asyncio.create_task(call("act", decision_id=decision, steps=[step]))
                path = self.root / "command.json"
                async with asyncio.timeout(2):
                    while not path.exists():
                        await asyncio.sleep(0.01)
                command = json.loads(path.read_bytes())
                path.unlink()
                self.assertEqual({key: command[key] for key in action}, action)
                self.assertEqual(command["client_id"], owner)
                return pending, dict(request_id=command["request_id"], status="submitted")

            show("card_reward", "full", [dict(kind="open_deck")], card_reward=panel)
            full = await call("get_state")
            self.assertEqual(full["card_reward"]["blocked_reason"], "reserve_full")
            candidates = full["card_reward"]["candidates"]
            self.assertEqual([card["slot"] for card in candidates], [1, 2, 3])
            self.assertTrue(all("instance_id" not in card for card in candidates))
            pending, ack = await submit("full", dict(kind="open_deck"))
            show("deck", "pay", [remove | {"zone": "reserve"}, close], deck_blockers=blockers)
            self.publish("ack", ack)
            deck = await pending
            self.assertEqual((deck["base"], deck["decision_id"], deck["next"]), (full["revision"], "pay", "act"))
            self.assertEqual(deck["deck_blockers"], [blockers[0], dict(zone="reserve", move="deck_max", card_refs=["d1"])])
            self.assertIn("card_reward", deck["removed"])
            stale = await call("act", decision_id="pay", steps=[dict(ref="d1", price=20)])
            self.assertEqual(stale["status"], "stale")
            pending, ack = await submit("pay", remove)
            build["reserve"].clear()
            player.update(money=0, reserve_count=0)
            show("deck", "paid", [close])
            # State is already visible but the matching receipt has not arrived.
            observed = await call("get_state")
            self.assertNotIn("base", observed)
            self.assertEqual((observed["self"]["money"], observed["self"]["reserve_count"]), (0, 0))
            self.assertFalse(pending.done())
            self.publish("ack", ack)
            self.assertEqual((await pending)["status"], "submitted")
            stale = await call("act", decision_id="pay", steps=[dict(ref="d1", price=22)])
            self.assertEqual(stale["status"], "stale")
            self.assertNotIn("base", stale)
            self.assertEqual(stale["self"]["money"], 0)
            self.assertFalse((self.root / "command.json").exists())
            pending, ack = await submit("paid", close)
            panel.pop("blocked_reason")
            panel["reserve_count"] = 0
            show("card_reward", "take", [choice], card_reward=panel)
            self.publish("ack", ack)
            reward = await pending
            self.assertEqual(reward["base"], stale["revision"])
            self.assertEqual(reward["actions"]["choose_reward"][0]["slot"], 2)
            pending, ack = await submit("take", choice)
            build["reserve"].append(dict(instance_id="candidate-1", definition_id="card_1"))
            player["reserve_count"] = 1
            show("rewards", "done", [dict(kind="finish_rewards")], card_rewards_remaining=0)
            self.publish("ack", ack)
            received = await pending
            self.assertEqual(received["base"], reward["revision"])
            self.assertIn(["actions", "choose_reward"], received["removed"])
            self.assertEqual(received["card_rewards_remaining"], 0)
            self.assertEqual(received["self"], dict(reserve_count=1))
            self.assertEqual(received["receipts"][0]["received"], dict(definition_id="card_1"))
            self.assertEqual((await call("get_build", details=True))["current_build"], build)
            self.assertEqual((await call("act", decision_id="take", steps=[dict(ref="r1")]))["status"], "stale")
            self.assertFalse((self.root / "command.json").exists())

    async def test_legacy_http_reuses_controller_and_cleans_up_on_disconnect(self):
        self.sync(session=PREVIOUS_SESSION)
        process = await self.launch()
        ready_url = asyncio.create_task(self.read_url(process))
        await asyncio.sleep(0.2)
        self.assertFalse(ready_url.done())
        self.sync()
        url = await ready_url
        parsed = urlsplit(url)
        headers = {"Accept": "application/json, text/event-stream"}
        body = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
        async with httpx2.AsyncClient(trust_env=False) as http:
            for path in ("/mcp", parsed.path + "/"):
                result = await http.post(f"{parsed.scheme}://{parsed.netloc}{path}", headers=headers, json=body)
                self.assertEqual(result.status_code, 404)
            for header, value, status in (("Host", "example.invalid", 421), ("Origin", "https://example.invalid", 403)):
                result = await http.post(url, headers=headers | {header: value}, json=body)
                self.assertEqual(result.status_code, status)
        async with Client(url, mode="legacy", read_timeout_seconds=5) as client:
            heartbeat = await self.claim(client)
            greeting = await client.call_tool("send_message", {"text": "出发吧"})
            self.assertEqual(greeting.structured_content["status"], "queued")
            state = await client.call_tool("get_state", {})
            self.assertTrue(state.structured_content["seat_claimed"])
            self.assertTrue(heartbeat.exists())
        async with asyncio.timeout(3):
            while heartbeat.exists():
                await asyncio.sleep(0.01)
        # The game clears the owner after its file lease expires.
        self.sync()
        async with Client(url, mode="legacy", read_timeout_seconds=5) as client:
            self.assertTrue((await client.list_tools()).tools)
        async with Client(url, read_timeout_seconds=5) as client:
            # A reconnecting controller cannot resume another controller's delta stream.
            resumed = await client.call_tool("wait_for_change", {
                "after_revision": state.structured_content["revision"], "timeout_seconds": 0,
            })
            self.assertNotIn("base", resumed.structured_content)
            self.assertEqual(resumed.structured_content["next"], "claim")
            self.assertFalse(resumed.structured_content["seat_claimed"])
            await self.claim(client)
            process.stdin.close()
            await self.check_exit(process)

    async def test_stateless_client_releases_heartbeat_after_idle(self):
        self.sync()
        process = await self.launch(idle_seconds=0.5)
        url = await self.read_url(process)
        async with Client(url, read_timeout_seconds=5) as client:
            heartbeat = await self.claim(client)
            state = await client.call_tool("get_state", {})
            self.assertTrue(state.structured_content["seat_claimed"])
        async with asyncio.timeout(3):
            while heartbeat.exists():
                await asyncio.sleep(0.01)
        self.sync()
        async with Client(url, read_timeout_seconds=5) as client:
            await self.claim(client)
        self.sync(session=PREVIOUS_SESSION)
        await self.check_exit(process)

    async def test_host_quit_ends_copyable_url(self):
        self.sync()
        process = await self.launch()
        url = await self.read_url(process)
        async with Client(url, read_timeout_seconds=5) as client:
            await self.claim(client)
        (self.root / f"host-{SESSION}.quit").touch()
        await self.check_exit(process)


class PlanTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.bridge = CompanionBridge(self.root, {})
        self.player = dict(hp=20, max_hp=20, hand_ready=True, money=6)
        self.events = []

    def show(self, decision, offers, phase="battle", **extra):
        common = dict(connected=True, run_id="run", in_battle=phase == "battle", phase=phase)
        if phase == "battle":
            common.update(round=1, stage="player", battle_id="fight")
        self.write("host", dict(common, seat="host", player={"hand": ["secret"]}))
        self.write("companion", dict(common, seat="companion", manual=False, owner=self.bridge.client_id,
                                    decision_id=decision, actions=offers, events=self.events, player=self.player, **extra))

    def write(self, name, value):
        (self.root / (name + ".json")).write_text(json.dumps(value), encoding="utf-8")

    async def take(self, kind, decision):
        async with asyncio.timeout(1):
            while not self.bridge.command.exists():
                await asyncio.sleep(0.005)
        command = json.loads(self.bridge.command.read_bytes())
        self.bridge.command.unlink()
        self.assertEqual((command["kind"], command["decision_id"]), (kind, decision))
        return command

    def ack(self, command, status="submitted"):
        self.write("ack", dict(request_id=command["request_id"], status=status))

    def observe(self, command):
        seq = len(self.events) + 1
        data = dict(instance_id=command["instance_id"], kind=command["kind"], round=1)
        if "target_id" in command:
            data["targets"] = [command["target_id"]]
        self.events.extend([dict(data, seq=seq, event="submitted", request_id=command["request_id"]),
                            dict(data, seq=seq + 1, event="observed", submission_seq=seq)])

    async def test_food_waits_for_remaining_menu_unless_immediate(self):
        food = dict(kind="eat_food", instance_id="meal", hp_gain=4, max_hp_gain=4)
        self.show("start", [food], "rest")
        self.bridge.view()
        pending = asyncio.create_task(self.bridge.act("start", [dict(ref="food1")]))
        command = await self.take("eat_food", "start")
        self.show(None, [], "rest", animating=True)
        self.ack(command)
        await asyncio.sleep(0.05)
        self.assertFalse(pending.done())
        self.player.update(hp=24, max_hp=24)
        self.show("remaining", [dict(food, instance_id="second")], "rest")
        result = await pending
        self.assertEqual((result["next"], result["self"]["hp"], result["decision_id"]), ("act", 24, "remaining"))
        pending = asyncio.create_task(self.bridge.act("remaining", [dict(ref="food1")], wait_ms=0))
        command = await self.take("eat_food", "remaining")
        self.show(None, [], "rest", animating=True)
        self.ack(command)
        result = await asyncio.wait_for(pending, timeout=0.5)
        self.assertEqual((result["next"], result["status"]), ("wait", "submitted"))

    async def test_meals_wait_for_destroy_and_use_new_healing_quote(self):
        meals = [dict(kind="eat_food", instance_id=key, text="蛋糕", hp_gain=9, max_hp_gain=4, revives=False)
                 for key in ("first", "other", "last")]
        self.player.update(hp=13, max_hp=20)
        self.show("meal", meals, "rest")
        self.bridge.view()
        pending = asyncio.create_task(self.bridge.act("meal", [dict(ref="food1"), dict(ref="food3")]))
        command = await self.take("eat_food", "meal")
        self.player.update(hp=22, max_hp=24)
        self.show(None, [], "rest", animating=True)
        self.ack(command)
        await asyncio.sleep(0.05)
        self.assertFalse(pending.done())
        self.show("second", [dict(row, hp_gain=6) for row in meals[1:]], "rest")
        command = await self.take("eat_food", "second")
        self.assertEqual(command["instance_id"], "last")
        self.player.update(hp=28, max_hp=28)
        self.show("rest", [dict(meals[1], hp_gain=4)], "rest")
        self.ack(command)
        result = await pending
        self.assertEqual(result["observed_count"], 2)
        self.assertEqual([(row["ref"], row["hp_delta"], row["max_hp_delta"]) for row in result["receipts"]],
                         [("food1", 9, 4), ("food3", 6, 4)])

    async def test_meals_require_disappearance_and_actual_gain(self):
        meals = [dict(kind="eat_food", instance_id=key, hp_gain=4, max_hp_gain=4) for key in ("one", "two")]
        for decision, remaining, hp in (("still_here", meals, 24), ("no_heal", meals[1:], 20)):
            self.player.update(hp=20, max_hp=20)
            self.show(decision, meals, "rest")
            self.bridge.view()
            pending = asyncio.create_task(self.bridge.act(decision, [dict(ref="food1"), dict(ref="food2")]))
            command = await self.take("eat_food", decision)
            self.player.update(hp=hp, max_hp=24)
            self.show("after", remaining, "rest")
            self.ack(command)
            result = await pending
            self.assertEqual((result["status"], result["reason"], result["stopped_at"]), ("partial", "effect_unknown", 2))
            self.assertFalse(self.bridge.command.exists())

    async def test_skill_draw_preserves_original_instances_and_stale_waits_without_replay(self):
        skill = dict(kind="use_skill", instance_id="skill", popularity_cost=4)
        card = dict(kind="play_card", instance_id="original", targets=["e0"])
        last = dict(kind="play_card", instance_id="last")
        self.show("start", [skill, card, last])
        raw = self.bridge.view(raw=True)
        self.assertNotIn("secret", str(raw))
        self.assertEqual(raw["raw"]["actions"], [skill, card, last])
        pending = asyncio.create_task(self.bridge.act("start", [
            dict(ref="s1"), dict(ref="c1", target="e0"), dict(ref="c2")]))
        first = await self.take("use_skill", "start")
        self.observe(first)
        self.player["hand_ready"] = False
        self.show("draw", [last])
        self.ack(first)
        await asyncio.sleep(0.05)
        self.assertFalse(pending.done())
        self.player["hand_ready"] = True
        self.show("drawn", [last, card])
        second = await self.take("play_card", "drawn")
        self.assertEqual((second["instance_id"], second["target_id"]), ("original", "e0"))
        self.player["hand_ready"] = False
        self.show(None, [])
        self.ack(second, "stale")
        await asyncio.sleep(0.05)
        self.assertFalse(pending.done())
        self.player["hand_ready"] = True
        self.show("fresh", [last, card])
        result = await pending
        self.assertEqual((result["status"], result["next"], result["decision_id"]), ("partial", "act", "fresh"))
        self.assertEqual((result["observed_count"], result["stopped_at"]), (1, 2))
        self.assertEqual(result["not_attempted"][0]["ref"], "c2")
        self.assertFalse(self.bridge.command.exists())

    async def test_skill_cost_change_stops_before_spending(self):
        skill = dict(kind="use_skill", instance_id="skill", popularity_cost=4)
        card = dict(kind="play_card", instance_id="original")
        self.show("before", [card, skill])
        self.bridge.view()
        pending = asyncio.create_task(self.bridge.act("before", [dict(ref="c1"), dict(ref="s1")]))
        first = await self.take("play_card", "before")
        self.observe(first)
        self.show("after", [skill | {"popularity_cost": 5}])
        self.ack(first)
        result = await pending
        self.assertEqual((result["status"], result["reason"]), ("partial", "card_changed"))
        self.assertFalse(self.bridge.command.exists())

    async def test_end_turn_requires_an_explicit_legal_last_step(self):
        card = dict(kind="play_card", instance_id="card")
        end = dict(kind="end_turn")
        self.show("start", [card])
        self.bridge.view()
        for offers, refs in [
            ([card], ["c1", "end_turn"]),
            ([card, end], ["end_turn", "c1"]),
            ([card, end], ["c1", "end_turn", "end_turn"]),
            ([dict(kind="overclock", instance_id="card"), end], ["o1", "end_turn"]),
        ]:
            with self.subTest(refs=refs):
                self.show("start", offers)
                result = await self.bridge.act("start", [dict(ref=ref) for ref in refs])
                self.assertEqual((result["status"], result["receipts"]), ("rejected", []))
                self.assertFalse(self.bridge.command.exists())

    async def test_skill_card_and_finish_waits_for_observation_and_settled_hand(self):
        skill = dict(kind="use_skill", instance_id="skill")
        card = dict(kind="play_card", instance_id="card", targets=["e0"])
        end = dict(kind="end_turn")
        self.player["pending_cards"] = 0
        self.show("start", [skill, card, end], animating=False)
        self.bridge.view()
        pending = asyncio.create_task(self.bridge.act("start", [
            dict(ref="s1"), dict(ref="c1", target="e0"), dict(ref="end_turn")], wait_ms=0))
        first = await self.take("use_skill", "start")
        self.observe(first)
        self.show("next", [card, end], animating=True)
        self.ack(first)
        second = await self.take("play_card", "next")
        self.assertEqual(second["target_id"], "e0")
        self.show("unobserved", [end], animating=False)
        self.ack(second)
        await asyncio.sleep(0.04)
        self.observe(second)
        for window, animating, count, ready in [
            ("animation", True, 0, True), ("queued", False, 1, True), ("drawing", False, 0, False),
        ]:
            self.player.update(pending_cards=count, hand_ready=ready)
            self.show(window, [end], animating=animating)
            await asyncio.sleep(0.04)
        self.player["hand_ready"] = True
        self.show("settled", [end], animating=False)
        finish = await self.take("end_turn", "settled")
        self.show(None, [], stage="enemy")
        self.ack(finish)
        result = await pending
        self.assertEqual((result["status"], result["submitted_count"], result["observed_count"]), ("submitted", 3, 2))
        self.assertEqual([r["ref"] for r in result["receipts"]], ["s1", "c1", "end_turn"])

    async def test_finish_stops_on_other_choices_or_missing_evidence(self):
        card = dict(kind="play_card", instance_id="card", targets=["e0"])
        end = dict(kind="end_turn")
        steps = [dict(ref="c1", target="e0"), dict(ref="end_turn")]
        self.player["pending_cards"] = 0
        for case, reason in [
            ("play_card", "other_actions_available"), ("use_skill", "other_actions_available"),
            ("overclock", "other_actions_available"), ("selection", "selection_required"),
            ("new_round", "battle_interrupted"), ("wrong_target", "unexpected_submission"),
            ("wrong_round", "next_card_timeout"), ("unobserved", "next_card_timeout"),
            ("animating", "turn_not_settled"),
        ]:
            with self.subTest(case=case), patch("companion_bridge.NEXT_CARD_SECONDS", 0):
                self.show(case, [card, end], animating=False, emotes=[dict(instance_id="wave", name="挥手")])
                self.bridge.view()
                pending = asyncio.create_task(self.bridge.act(case, steps, end_emote={"name": "挥手"}))
                command = await self.take("play_card", case)
                if case != "unobserved":
                    self.observe(command)
                if case == "wrong_target":
                    self.events[-2]["targets"] = ["e1"]
                elif case == "wrong_round":
                    self.events[-1]["round"] = 2
                offers = [end]
                if case in ("play_card", "use_skill", "overclock"):
                    offers.append(dict(kind=case, instance_id="another"))
                extra = {"selection": "Burn"} if case == "selection" else {}
                self.show(case + "-after", offers, animating=case == "animating",
                          round=2 if case == "new_round" else 1, **extra)
                self.ack(command)
                result = await pending
                self.assertEqual((result["status"], result["reason"], result["stopped_at"]), ("partial", reason, 2))
                self.assertEqual([r["ref"] for r in result["receipts"]], ["c1"])
                receipt = result["receipts"][0]
                if case in ("wrong_target", "wrong_round", "unobserved"):
                    self.assertEqual((receipt["status"], receipt["effect_status"], receipt["target_id"]),
                                     ("submitted", "unknown", "e0"))
                    self.assertNotIn("request_id", receipt)
                self.assertEqual([r["ref"] for r in result["not_attempted"]], ["end_turn"])
                self.assertFalse((self.root / "command.send_emote.json").exists())
                if case == "animating":
                    self.assertEqual((result["next"], result["settling"]), ("wait", True))
                self.assertFalse(self.bridge.command.exists())

    async def test_stale_finish_returns_current_round_without_retry(self):
        card = dict(kind="play_card", instance_id="card")
        end = dict(kind="end_turn")
        self.player["pending_cards"] = 0
        self.show("start", [card, end], animating=False)
        self.bridge.view()
        pending = asyncio.create_task(self.bridge.act("start", [dict(ref="c1"), dict(ref="end_turn")]))
        first = await self.take("play_card", "start")
        self.observe(first)
        self.show("finish", [end], animating=False)
        self.ack(first)
        finish = await self.take("end_turn", "finish")
        self.show("reopened", [card, end], animating=False)
        self.ack(finish, "stale")
        result = await asyncio.wait_for(pending, timeout=0.5)
        self.assertEqual((result["status"], result["decision_id"], result["next"]), ("partial", "reopened", "act"))
        self.assertEqual([r["status"] for r in result["receipts"]], ["submitted", "stale"])
        self.assertEqual(result["not_attempted"], [])
        self.assertFalse(self.bridge.command.exists())

    async def test_no_ordinary_play_waits_for_passive_and_unconfirmed_blocks_resubmission(self):
        card = dict(kind="play_card", instance_id="card")
        self.show("start", [card])
        self.bridge.view()
        pending = asyncio.create_task(self.bridge.act("start", [dict(ref="c1")]))
        first = await self.take("play_card", "start")
        self.observe(first)
        self.show("early", [dict(kind="end_turn")], animating=True)
        self.ack(first)
        await asyncio.sleep(0.05)
        self.assertFalse(pending.done())
        self.show("restored", [card], animating=True)
        self.assertEqual((await pending)["decision_id"], "restored")
        pending = asyncio.create_task(self.bridge.act("restored", [dict(ref="c1")]))
        second = await self.take("play_card", "restored")
        self.show("again", [card])
        self.ack(second, "unconfirmed")
        result = await pending
        self.assertEqual(result["next"], "verify")
        self.assertEqual(result["verification"]["request_id"], second["request_id"])
        self.assertEqual((await self.bridge.act("again", [dict(ref="c1")]))["reason"], "verification_required")
        self.assertFalse(self.bridge.command.exists())
        self.observe(second)
        self.show("new", [dict(kind="end_turn")])
        verified = self.bridge.view()
        self.assertEqual((verified["next"], verified["verification"]["effect_status"]), ("act", "observed"))

    async def test_deck_plan_moves_specific_cards_then_closes_and_prepares(self):
        cards = [dict(instance_id=i, definition_id="card_1") for i in ("one", "two")]
        moves = [dict(card, kind="move_card", destination="deck") for card in cards]
        close = dict(kind="close_deck")
        build = dict(deck=[], reserve=cards.copy())
        self.player.update(current_build=build, deck_count=0, reserve_count=2, deck_max=2, reserve_max=2)
        self.show("a", [*moves, close], "deck")
        self.bridge.view()
        pending = asyncio.create_task(self.bridge.act("a", [dict(ref=r) for r in ("m2", "m1", "close_deck", "map_ready")]))
        for n, window in enumerate(("a", "b")):
            command = await self.take("move_card", window)
            card = build["reserve"].pop()
            self.assertEqual(command["instance_id"], card["instance_id"])
            build["deck"].append(card)
            self.player.update(deck_count=n + 1, reserve_count=1 - n)
            self.show(("b", "c")[n], moves[:1 - n] + [close], "deck")
            self.ack(command)
        command = await self.take("close_deck", "c")
        self.show("map", [dict(kind="map_ready")], "map")
        self.ack(command)
        command = await self.take("map_ready", "map")
        self.show(None, [], "map")
        self.ack(command)
        await asyncio.sleep(0.05)
        self.assertFalse(pending.done())
        self.show("new", [dict(kind="end_turn")])
        result = await pending
        self.assertEqual((result["submitted_count"], result["observed_count"], result["next"]), (4, 2, "act"))

    async def test_decompose_checks_whole_budget_minimum_and_exact_cards(self):
        keep, first, last = [dict(instance_id=key, definition_id="card_1") for key in ("keep", "first", "last")]
        last["seal"] = dict(instance_id="s", definition_id="seal_1")
        build = dict(deck=[keep, first], reserve=[last])
        self.player.update(current_build=build, money=4, deck_min=1, deck_count=2, reserve_count=1)
        deck = dict(first, kind="decompose_card", zone="deck", price=2)
        reserve = dict(last, kind="decompose_card", zone="reserve", price=3)
        close = dict(kind="close_deck")
        steps = [dict(ref="d1", price=2), dict(ref="d2", price=3)]
        for balance, minimum, plan in ((4, 1, steps), (5, 2, steps), (5, 1, [steps[0], dict(ref="close_deck")]),
                                       (5, 1, [steps[0], dict(ref="d2")])):
            self.player.update(money=balance, deck_min=minimum)
            self.show("deck", [deck, reserve, close], "deck")
            self.bridge.view()
            result = await self.bridge.act("deck", plan)
            self.assertEqual(result["submitted_count"], 0)
            self.assertFalse(self.bridge.command.exists())
        pending = asyncio.create_task(self.bridge.act("deck", steps))
        command = await self.take("decompose_card", "deck")
        self.assertEqual((command["instance_id"], command["price"]), ("first", 2))
        build["deck"].remove(first)
        self.player.update(money=3, deck_count=1)
        self.show("reserve", [reserve, close], "deck")
        self.ack(command)
        command = await self.take("decompose_card", "reserve")
        self.assertEqual((command["instance_id"], command["price"]), ("last", 3))
        build["reserve"].clear()
        self.player.update(money=0, reserve_count=0)
        self.show("done", [close], "deck")
        self.ack(command)
        result = await pending
        self.assertEqual(result["observed_count"], 2)
        self.assertEqual([row["money_delta"] for row in result["receipts"]], [-2, -3])

    async def test_decompose_stops_on_changed_seal_price_charge_or_card(self):
        cards = [dict(instance_id=key, definition_id="card_1") for key in ("one", "two")]
        offers = [dict(card, kind="decompose_card", zone="reserve", price=2) for card in cards]
        for decision in ("added_seal", "new_price", "no_charge", "wrong_card"):
            build = dict(deck=[], reserve=cards.copy())
            self.player.update(current_build=build, money=6, deck_count=0, reserve_count=2)
            self.show(decision, offers, "deck")
            self.bridge.view()
            pending = asyncio.create_task(self.bridge.act(decision, [dict(ref=r, price=2) for r in ("d1", "d2")]))
            command = await self.take("decompose_card", decision)
            self.player.update(money=6 if decision == "no_charge" else 4, reserve_count=1)
            build["reserve"].pop(1 if decision == "wrong_card" else 0)
            current = offers[1].copy()
            if decision == "added_seal":
                current["seal"] = dict(definition_id="seal_1")
                build["reserve"] = [dict(cards[1], seal=current["seal"])]
            if decision == "new_price":
                current["price"] = 3
            self.show("next", [current], "deck")
            self.ack(command)
            result = await pending
            self.assertEqual((result["status"], result["stopped_at"]), ("partial", 2))
            self.assertEqual(result["observed_count"], int(decision in ("added_seal", "new_price")))
            self.assertFalse(self.bridge.command.exists())

    async def test_rewards_stop_at_choice_and_require_real_gain(self):
        money = dict(kind="choose_reward", instance_id="coins", reward_type="Money", expected_gain=8)
        relic = dict(kind="choose_reward", instance_id="box", reward_type="Relic", destination="relics",
                     definition_id="relic_1")
        group = dict(kind="choose_reward", instance_id="bless", reward_type="Bless")
        self.player["current_build"] = dict(relics=[])
        self.show("a", [money, relic, group], "rewards")
        self.bridge.view()
        pending = asyncio.create_task(self.bridge.act("a", [dict(ref=r) for r in ("r1", "r2", "r3")]))
        command = await self.take("choose_reward", "a")
        self.player["money"] += 8
        self.show("b", [group, relic], "rewards")
        self.ack(command)
        command = await self.take("choose_reward", "b")
        self.assertEqual(command["instance_id"], "box")
        self.player["current_build"]["relics"].append(dict(definition_id="relic_1", instance_id="actual"))
        self.show("c", [group], "rewards")
        self.ack(command)
        command = await self.take("choose_reward", "c")
        choice = dict(kind="choose_reward", instance_id="choice")
        self.show("choose", [choice], "blessing")
        self.ack(command)
        result = await pending
        self.assertEqual((result["observed_count"], result["phase"]), (3, "blessing"))
        self.assertEqual(result["receipts"][1]["received"], dict(definition_id="relic_1"))
        self.assertEqual(self.bridge.get_build(details=True)["current_build"]["relics"][0]["instance_id"], "actual")
        self.show("retry", [money, group], "rewards")
        pending = asyncio.create_task(self.bridge.act("retry", [dict(ref="r1"), dict(ref="r2")]))
        command = await self.take("choose_reward", "retry")
        self.show("changed", [group], "rewards")
        self.ack(command)
        result = await pending
        self.assertEqual(result["reason"], "effect_unknown")
        receipt = result["receipts"][0]
        self.assertEqual((receipt["ref"], receipt["effect_status"]), ("r1", "unknown"))
        for key in ("request_id", "instance_id", "ack_ms"):
            self.assertNotIn(key, receipt)
        self.assertFalse(self.bridge.command.exists())

    async def test_finish_rewards_requires_all_rows_and_explicit_matching_popup(self):
        money = dict(kind="choose_reward", instance_id="coins", reward_type="Money", expected_gain=8)
        extra = dict(money, instance_id="bonus", expected_gain=5)
        relic = dict(kind="choose_reward", instance_id="box", reward_type="Relic", destination="relics",
                     definition_id="relic_1")
        self.bridge.index["relic_1"] = dict(name="铃铛", kind="遗物")
        self.player["current_build"] = dict(relics=[])
        finish = dict(kind="finish_rewards")
        self.show("start", [money, relic, extra, finish], "rewards", card_rewards_remaining=0)
        self.bridge.view()
        skipped = await self.bridge.act("start", [dict(ref="r1"), dict(ref="finish_rewards")])
        self.assertEqual(skipped["submitted_count"], 0)
        self.assertFalse(self.bridge.command.exists())
        steps = [dict(ref=r) for r in ("r1", "r3", "r2", "acknowledge_item", "finish_rewards")]
        pending = asyncio.create_task(self.bridge.act("start", steps, wait_ms=0))
        command = await self.take("choose_reward", "start")
        self.player["money"] += 8
        self.show("coin", [extra, relic, finish], "rewards", card_rewards_remaining=0)
        self.ack(command)
        command = await self.take("choose_reward", "coin")
        self.assertEqual(command["instance_id"], "bonus")
        self.player["money"] += 5
        self.show("relic", [relic, finish], "rewards", card_rewards_remaining=0)
        self.ack(command)
        command = await self.take("choose_reward", "relic")
        self.show(None, [], "item", animating=True)
        self.ack(command)
        await asyncio.sleep(0.05)
        self.assertFalse(pending.done())
        self.player["current_build"]["relics"].append(dict(definition_id="relic_1", instance_id="actual"))
        self.show("popup", [dict(kind="acknowledge_item", text="铃铛\n说明")], "item")
        command = await self.take("acknowledge_item", "popup")
        self.show("empty", [finish], "rewards", card_rewards_remaining=0)
        self.ack(command)
        command = await self.take("finish_rewards", "empty")
        self.show(None, [], "map")
        self.ack(command)
        result = await pending
        self.assertEqual((result["submitted_count"], result["observed_count"]), (5, 3))
        self.assertEqual([row["money_delta"] for row in result["receipts"][:2]], [8, 5])

    async def test_finish_rewards_stops_at_new_reward_or_popup(self):
        money = dict(kind="choose_reward", instance_id="coins", reward_type="Money", expected_gain=8)
        finish = dict(kind="finish_rewards")
        for phase in ("rewards", "item"):
            self.show(phase, [money, finish], "rewards", card_rewards_remaining=0)
            self.bridge.view()
            pending = asyncio.create_task(self.bridge.act(phase, [dict(ref="r1"), dict(ref="finish_rewards")]))
            command = await self.take("choose_reward", phase)
            self.player["money"] += 8
            if phase == "rewards":
                self.show("new", [dict(money, instance_id="bonus"), finish], "rewards", card_rewards_remaining=0)
            else:
                self.show("popup", [dict(kind="acknowledge_item", text="物品")], "item")
            self.ack(command)
            result = await pending
            self.assertEqual((result["status"], result["stopped_at"]), ("partial", 2))
            self.assertFalse(self.bridge.command.exists())

    async def test_pick_then_open_only_a_previously_seen_group(self):
        cards = [dict(instance_id=key, definition_id="card_1") for key in ("one", "two")]
        choices = [dict(card, kind="choose_reward") for card in cards]
        reward = dict(candidates=cards, reserve_count=0, reserve_max=4)
        known = dict(instance_id="known", text="卡牌")
        for group in ("other", "known"):
            self.player.update(current_build=dict(reserve=[]), reserve_count=0)
            self.show(group, choices, "card_reward", card_reward=reward, after_card_reward_cards=[known])
            view = self.bridge.view()
            self.assertEqual(view["after_card_reward_cards"], [dict(ref="reward_card1", text="卡牌")])
            blind = await self.bridge.act(group, [dict(ref="r1"), dict(ref="r2")])
            self.assertEqual(blind["submitted_count"], 0)
            pending = asyncio.create_task(self.bridge.act(group, [dict(ref="r1"), dict(ref="reward_card1")]))
            command = await self.take("choose_reward", group)
            self.assertEqual(command["instance_id"], "one")
            self.player.update(current_build=dict(reserve=cards[:1]), reserve_count=1)
            self.show(None, [], "card_reward", animating=True)
            self.ack(command)
            await asyncio.sleep(0.05)
            self.assertFalse(pending.done())
            self.show("list", [dict(known, instance_id=group, kind="choose_reward", reward_type="Card")],
                      "rewards", card_rewards_remaining=1)
            if group == "other":
                self.assertEqual((await pending)["status"], "partial")
                self.assertFalse(self.bridge.command.exists())
                continue
            command = await self.take("choose_reward", "list")
            self.assertEqual(command["instance_id"], "known")
            self.show("new", choices[1:], "card_reward", card_reward=dict(reward, candidates=cards[1:], reserve_count=1))
            self.ack(command)
            result = await pending
            self.assertEqual((result["observed_count"], result["phase"]), (2, "card_reward"))
            self.assertFalse(self.bridge.command.exists())

    async def test_blessing_only_acknowledges_matching_item_and_opens_named_group(self):
        self.bridge.index["blessing_1"] = dict(name="士兵", kind="祝福")
        for title in ("别的物品", "士兵"):
            self.player["current_build"] = dict(blessings=[])
            choice = dict(kind="choose_reward", instance_id="offer")
            card = dict(instance_id="card-group", text="三选一")
            self.show(title, [choice], "blessing", after_blessing_cards=[card])
            state = self.bridge.view()
            group = state["after_blessing_cards"][0]["ref"]
            pending = asyncio.create_task(self.bridge.act(title, [
                dict(ref="r1"), dict(ref="acknowledge_item"), dict(ref=group)]))
            command = await self.take("choose_reward", title)
            self.player["current_build"]["blessings"].append(dict(instance_id="received", definition_id="blessing_1"))
            self.show("popup", [dict(kind="acknowledge_item", text=title + "\n说明")], "item")
            self.ack(command)
            if title != "士兵":
                self.assertEqual((await pending)["reason"], "unexpected_item")
                self.assertFalse(self.bridge.command.exists())
                continue
            command = await self.take("acknowledge_item", "popup")
            self.show("list", [dict(card, kind="choose_reward", reward_type="Card")], "rewards")
            self.ack(command)
            command = await self.take("choose_reward", "list")
            self.assertEqual(command["instance_id"], "card-group")
            self.show("pick", [dict(kind="open_deck")], "card_reward",
                      card_reward=dict(candidates=[], reserve_count=0, reserve_max=2))
            self.ack(command)
            self.assertEqual((await pending)["submitted_count"], 3)


if __name__ == "__main__":
    unittest.main()
