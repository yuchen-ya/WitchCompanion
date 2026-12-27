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
from urllib.parse import urlsplit

import httpx2
from mcp import Client


ROOT = Path(__file__).resolve().parents[1]
SERVER = ROOT / "scripts" / "companion_mcp.py"
SESSION = "a" * 32
PREVIOUS_SESSION = "b" * 32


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
            first = await client.call_tool("get_state", {})
            self.assertEqual(first.structured_content["emotes"], {})
            message = await client.call_tool("send_message", {"text": "出发吧"})
            self.assertEqual(message.structured_content["status"], "queued")
            self.assertLessEqual(len(message.content[0].text.encode()), 256)
            self.assertNotIn("revision", message.structured_content)
            waited = await client.call_tool("wait_for_change", {
                "after_revision": first.structured_content["revision"], "timeout_seconds": 0,
            })
            self.assertEqual(waited.structured_content, dict(first.structured_content, timed_out=True))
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
                return result.structured_content

            async def submit(decision, action):
                pending = asyncio.create_task(call("submit_action", decision_id=decision, action=action))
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
            self.assertEqual((await call("get_state"))["card_reward"], panel)
            pending, ack = await submit("full", dict(kind="open_deck"))
            show("deck", "pay", [remove | {"zone": "reserve"}, close], deck_blockers=blockers)
            self.publish("ack", ack)
            deck = await pending
            self.assertEqual(deck["deck_blockers"], blockers)
            self.assertNotIn("card_reward", deck)
            stale = await call("submit_action", decision_id="pay", action=remove | {"price": 20})
            self.assertEqual(stale["status"], "stale")
            pending, ack = await submit("pay", remove)
            build["reserve"].clear()
            player.update(money=0, reserve_count=0)
            show("deck", "paid", [close])
            # State is already visible but the matching receipt has not arrived.
            observed = await call("get_state")
            self.assertEqual((observed["companion"]["money"], observed["companion"]["reserve_count"]), (0, 0))
            self.assertFalse(pending.done())
            self.publish("ack", ack)
            self.assertEqual((await pending)["status"], "submitted")
            self.assertEqual((await call("submit_action", decision_id="pay", action=remove))["status"], "stale")
            self.assertFalse((self.root / "command.json").exists())
            pending, ack = await submit("paid", close)
            panel.pop("blocked_reason")
            panel["reserve_count"] = 0
            show("card_reward", "take", [choice], card_reward=panel)
            self.publish("ack", ack)
            self.assertEqual((await pending)["card_reward"]["candidates"], cards)
            pending, ack = await submit("take", choice)
            build["reserve"].append(dict(instance_id="candidate-1", definition_id="card_1"))
            player["reserve_count"] = 1
            show("rewards", "done", [dict(kind="finish_rewards")], card_rewards_remaining=0)
            self.publish("ack", ack)
            received = await pending
            self.assertEqual(received["card_rewards_remaining"], 0)
            self.assertEqual(received["companion"]["money"], 0)
            self.assertEqual((await call("get_build"))["current_build"], build)
            self.assertEqual((await call("submit_action", decision_id="take", action=choice))["status"], "stale")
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


if __name__ == "__main__":
    unittest.main()
