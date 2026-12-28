# /// script
# requires-python = ">=3.12"
# dependencies = ["mcp==2.3.0"]
# ///
"""B1 read-only stdio probe. Run while both players are idle during the player phase."""

import argparse
import asyncio
import json
from pathlib import Path
import sys

from mcp import Client, StdioServerParameters

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from companion_bridge import read_json


SEATS = ("host", "companion")
READS = {"get_state", "get_history", "lookup_game", "get_definitions", "wait_for_change"}
WINDOW_IDS = ("run_id", "battle_id")


def window(directory, state):
    # The observer never claims a seat. Confirm animation flags on both clients and
    # the existing controller's actual playable cards, which read-only MCP hides.
    snapshots = {}
    for seat in SEATS:
        data, _ = read_json(directory / f"{seat}.json")
        player = state["self"] if seat == state["seat"] else state.get(seat)
        if seat not in state and seat != state["seat"]:
            player = next((unit for unit in state.get("allies", []) if unit.get(seat)), None)
        if (not data or data.get("seat") != seat or data.get("connected") is not True
                or any(k not in state or data.get(k) != state[k] for k in ("battle_number", "round", "stage"))
                or data.get("in_battle") is not True or data.get("animating") is not False
                or data.get("selection") or not player):
            return None
        snapshots[seat] = {k: data.get(k) for k in (
            *WINDOW_IDS, "decision_id", "actions", "events", "emotes", "recent_emotes",
        )}
        if seat != state["seat"]:
            if "hand" in player or "hand_count" in player or "pending_cards" in player:
                raise AssertionError("Another seat's private draw state is visible")
            continue
        native = data["player"]
        # The observer owns no window. Every visible card must be inactive and retain its slot.
        hand = state.get("inactive", {}).get("hand", [])
        if (state["actions"] or not isinstance(native.get("hand"), list)
                or player.get("pending_cards") != 0 or native.get("pending_cards") != 0
                or player.get("hand_count") != len(hand) or len(hand) != len(native["hand"])):
            return None
        for slot, (card, item) in enumerate(zip(hand, native["hand"]), 1):
            seal = item.get("seal")
            if seal:
                seal = {k: v for k, v in seal.items() if k != "instance_id"}
            if (card["slot"], card["id"], card["cost"], card.get("required_power", card["cost"]), card.get("seal")) != (
                    slot, item["definition_id"], item["cost"], item["required_power"], seal):
                return None
        # Check both raw and public cards for changes across repeated reads.
        snapshots[seat]["hand"] = native["hand"]
    for key in WINDOW_IDS:
        value = snapshots["host"][key]
        if not isinstance(value, str) or not value or snapshots["companion"][key] != value:
            return None
    return snapshots


def costs(cards):
    return {
        "zero": [c["instance_id"] for c in cards if c.get("cost") == 0],
        "paid": [c["instance_id"] for c in cards if (c.get("cost") or 0) > 0],
        "unknown": [c["instance_id"] for c in cards if c.get("cost") is None],
    }


async def probe(client, directory, seat):
    async def read(tool, **args):
        if tool not in READS:
            raise ValueError(tool)
        result = await client.call_tool(tool, args)
        if result.is_error:
            raise RuntimeError(f"{tool} failed: {result.content}")
        return result.structured_content

    first = await read("get_state", raw=True)
    report = {k: first.get(k) for k in ("seat", "battle_number", "round", "stage", "revision")}
    report.update(dict.fromkeys(WINDOW_IDS), result="未测", reads=1)
    if first["seat"] != seat or not first["synced"] or not first.get("in_battle") or first.get("stage") != "player":
        return report | {"reason": "需要双方均已接入且处于战斗玩家阶段"}
    start = window(directory, first)
    if not start or first["self"].get("ended") is not False:
        return report | {"reason": "有动画、待结算牌、选牌、已结束行动或两端快照不完整"}

    report.update({key: start[seat][key] for key in WINDOW_IDS})
    report["hands"] = {seat: costs(start[seat]["hand"])}
    playable = {a["instance_id"] for a in start[seat]["actions"] or [] if a["kind"] == "play_card"}
    report["playable"] = costs([c for c in start[seat]["hand"] if c["instance_id"] in playable])
    history = await read("get_history", details=True)
    ids = list(dict.fromkeys(c["definition_id"] for c in start[seat]["hand"]))
    definitions = await read("get_definitions", ids=ids)
    lookup = await read("lookup_game", query="检定")
    report.update(definitions=len(definitions["definitions"]), missing=definitions["missing"],
                  lookup_matches=lookup["total"], history_events=len(history["events"]))

    # Compare every exposed field, including full player objects, hands, effects,
    # costs, resources, statuses, pending cards, recent events, phase and revision.
    changed = set()

    def compare(snapshot):
        for key in (first.keys() | snapshot.keys()) - {"host_updated_ms", "companion_updated_ms", "timed_out"}:
            if first.get(key) != snapshot.get(key):
                changed.add(key)
        if window(directory, snapshot) != start:
            changed.add("window")

    for _ in range(9):
        await asyncio.sleep(0.13)
        compare(await read("get_state", raw=True))
        report["reads"] += 1
    final = await read("wait_for_change", after_revision=first["revision"], timeout_seconds=1)
    report["timed_out"] = final["timed_out"]
    if history != await read("get_history", details=True):
        changed.add("history")
    compare(final)
    if changed or not final["timed_out"]:
        return report | {"changed": sorted(changed), "reason": "窗口发生变化，无法排除其他操作或结算。请暂停行动并核对记录"}
    if any(final[f"{side}_updated_ms"] == first[f"{side}_updated_ms"] for side in SEATS):
        return report | {"reason": "未观察到双端快照持续更新"}
    if not lookup["total"] or not definitions["definitions"]:
        return report | {"reason": "未能核实知识库查询结果"}
    report["coverage"] = {kind: "通过" if report["playable"][kind] else "未测" for kind in ("zero", "paid")}
    if not any(report["playable"][kind] for kind in ("zero", "paid")):
        return report | {"reason": "本席未发布可用牌，不能确认可出牌时的只读行为"}
    return report | {"result": "通过" if all(report["playable"][k] for k in ("zero", "paid")) else "部分通过"}


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session", type=Path, default=ROOT / "build" / "session")
    parser.add_argument("--seat", choices=SEATS, default="companion")
    args = parser.parse_args()
    server = StdioServerParameters(command=sys.executable, args=[
        str(ROOT / "scripts" / "companion_mcp.py"), "--session", str(args.session), "--seat", args.seat,
    ])
    async with Client(server, read_timeout_seconds=10) as client:
        report = await probe(client, args.session, args.seat)
    print(json.dumps(report, ensure_ascii=False))
    return 0 if report["result"] == "通过" else 2


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(asyncio.run(main()))
