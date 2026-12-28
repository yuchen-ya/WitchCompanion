# /// script
# requires-python = ">=3.12"
# dependencies = ["mcp==2.3.0", "tiktoken==0.14.0"]
# ///
"""Replay the 0.6.0 Antigravity study. Feed a local .system_generated directory.

Measures expanded snapshots before session deltas and face references.
Reads archived client outputs, never executes recorded actions or reads files named
by the transcript. Only step numbers, tool names and aggregate measurements leave
the replay. Joined returns are counterfactuals, not observed client timings.
"""

import argparse
import asyncio
from collections import Counter
from copy import deepcopy
from datetime import datetime
import json
from pathlib import Path, PureWindowsPath
import sys

import tiktoken

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from companion_bridge import CompanionBridge, resolve_plan
from companion_compact import action_refs, compact_build, compact_history, compact_snapshot, decision_ref
from companion_mcp import Step, tool_result
import knowledge_mcp


ENCODING = tiktoken.get_encoding("o200k_base")
INDEX = knowledge_mcp.index
ROUND = range(59, 114)
WAITS = {79: 83, 87: 91, 99: 103, 107: 111}
RESUME = (24, 25, 26, 27, 29)


def compact(body):
    return json.dumps(body, ensure_ascii=False, separators=(",", ":"))


def tokens(text):
    return len(ENCODING.encode_ordinary(text))


def measure(body):
    result = tool_result(body)
    text = result.content[0].text
    structured = compact(result.structured_content)
    assert structured == text
    sdk = result.model_dump_json(by_alias=True, exclude_none=True)
    return Counter(calls=1, bytes=len(text.encode()), text=tokens(text),
                   structured=tokens(structured), sdk=tokens(sdk))


def transcript(root):
    with (root / "logs/transcript_full.jsonl").open(encoding="utf-8") as stream:
        rows = {row["step_index"]: row for row in map(json.loads, stream)}
    calls = {}
    reads = {}
    turns = {}
    for step in range(17, 164):
        row = rows[step]
        if row["type"] != "PLANNER_RESPONSE":
            continue
        turns[step] = row
        for offset, call in enumerate(row["tool_calls"], 1):
            number = step + offset
            args = call["args"]
            if call["name"] == "read_file":
                target = int(PureWindowsPath(args["Path"]).parent.name)
                assert "output was large and was saved" in rows[target]["content"]
                assert compact(calls[target][2]) in rows[number]["content"]
                reads[target] = step
            elif call["name"] == "call_mcp_tool":
                data = (root / "steps" / str(number) / "output.txt").read_bytes()
                body = json.loads(data)
                assert compact(body).encode() == data
                calls[number] = args["ToolName"], args["Arguments"], body
    for name, start, end in (("play", 17, 164), ("round1", 59, 114)):
        subset = [row for i, row in turns.items() if start <= i < end]
        elapsed = datetime.fromisoformat(rows[end]["created_at"]) - datetime.fromisoformat(rows[start]["created_at"])
        print(name, dict(seconds=int(elapsed.total_seconds()), responses=len(subset),
                         reads=sum(start <= i < end for i in reads),
                         read_only=sum(all(t["name"] == "read_file" for t in r["tool_calls"]) for r in subset),
                         **{k: sum(r[k] for r in subset) for k in ("input_tokens", "output_tokens", "cache_read_tokens")}))
    return calls, reads


def restore(body):
    """Expand fields shared in 0.6.0. Do not guess missing raw game state."""
    state = deepcopy(body)
    old = state.pop("definitions", {})
    state.pop("hints", None)
    player = state[state["seat"]] or {}
    hand = {card["instance_id"]: card for card in (player.get("hand") or [])}
    actions = []
    for row in state["actions"]:
        if "offers" in row:
            base = {k: v for k, v in row.items() if k != "offers"}
            actions.extend(base | offer for offer in row["offers"])
        elif row["kind"] == "play_card":
            card = hand[row["instance_id"]]
            actions.append({k: card[k] for k in ("definition_id", "cost", "required_power")} | row)
        else:
            actions.append(row)
    state["actions"] = actions
    if state["phase"] == "deck":
        # Each archived deck lists every card's instance, definition and source zone.
        build = {}
        for zone in ("deck", "reserve"):
            items = [dict(definition_id=a["definition_id"], instance_id=a["instance_id"])
                     for a in actions if a.get("zone") == zone and a["kind"] == "decompose_card"]
            assert len(items) == len({item["instance_id"] for item in items}) == player[zone + "_count"]
            build[zone] = items
        player["current_build"] = build
    for unit in [state["host"], state["companion"], *state.get("enemies", []), *state.get("allies", [])]:
        for status in (unit or {}).get("statuses", []):
            definition = old.get(status["definition_id"], {})
            if "upper_bound" in definition:
                status["upper_bound"] = definition["upper_bound"]
    state["definitions"] = {key: INDEX[key] for key in old}
    return state


def validate(state, view):
    """The current frame alone must contain usable references, targets, costs and effects."""
    player = state[state["seat"]]
    for source, rows in view.get("inactive", {}).items():
        for row in rows:
            face = player[source][row["slot"] - 1]
            assert "ref" not in row and row["id"] == face["definition_id"]
            for key in ("name", "cost", "effect", "cooldown", "popularity_cost"):
                assert row.get(key) == face.get(key)
    if view["next"] != "act":
        assert not view["actions"] and not view["decision_ready"]
        return
    refs = action_refs(state["actions"])
    assert view["seat_claimed"] and view["decision_id"] == state["decision_id"]
    visible = {}
    for kind, group in view["actions"].items():
        for item in group:
            if kind == "other":
                visible[item] = {"kind": item}
            else:
                if "same_as" in item:
                    original = visible[item["same_as"]]
                    assert original["kind"] == kind == "play_card" and "same_as" not in original
                    item = original | item
                visible[item["ref"]] = {"kind": kind} | item
    assert len(visible) == len(refs) == len(state["actions"])
    for ref, offer in refs.items():
        row = visible[ref]
        for key in ("kind", "targets", "price", "destination", "zone", "reward_type", "popularity_cost"):
            assert row.get(key) == offer.get(key)
        if offer["kind"] in ("play_card", "use_skill"):
            source = "hand" if offer["kind"] == "play_card" else "skills"
            face = player[source][row["slot"] - 1]
            assert face["instance_id"] == offer["instance_id"]
            assert row["id"] == face["definition_id"]
            for key in ("name", "effect", "cost", "cooldown", "popularity_cost"):
                assert row.get(key) == offer.get(key, face.get(key))
            if "required_power" in offer:
                assert row.get("required_power", row["cost"]) == offer["required_power"]
    if not state.get("in_battle"):
        return
    fields = view.get("status_fields", {})
    rules = {label: dict(zip(fields["definitions"], row)) for label, row in view.get("statuses", {}).items()}
    rules_by_id = {rule["id"]: rule for rule in rules.values()}
    units = [player, *state["enemies"], *state["allies"]]
    for unit, current in zip(units, [view["self"], *view["enemies"], *view["allies"]], strict=True):
        assert unit["instance_id"] == current["id"]
        for key in ("hp", "max_hp", "shield", "power"):
            if key in unit:
                assert current[key] == unit[key]
        for status, values in zip(unit["statuses"], current["statuses"], strict=True):
            key = status["definition_id"]
            item = dict(zip(fields["units"], values))
            rule = rules_by_id[item["definition_id"]] if item.get("definition_id") else rules[item["name"]]
            assert rule["id"] == key and rule["type"] == INDEX[key]["Type"]
            assert str(rule["rarity"]) == str(INDEX[key]["Rarity"])
            assert rule.get("effect") == INDEX[key].get("Description")
            assert rule.get("rules") == INDEX[key].get("related_rules")
            assert item["name"] == status.get("name", INDEX[key]["name"])
            assert item["stacks"] == status["stacks"] and item.get("decay") == status.get("reduce_per_turn")
            assert item.get("cap", rule.get("cap")) == status.get("upper_bound")
            for field in ("reduce_per_attacked", "reduce_per_use", "overmagic", "spell_chain", "next_spells"):
                assert item.get(field) == status.get(field)


def translate(state, args):
    assert state["decision_id"] == args["decision_id"]
    refs = {(a["kind"], a.get("instance_id")): ref for ref, a in action_refs(state["actions"]).items()}
    actions = [args["action"]] if "action" in args else [dict(kind="play_card", **card) for card in args["cards"]]
    steps = []
    for action in actions:
        ref = refs[action["kind"], action.get("instance_id")]
        step = {"ref": ref}
        if "target_id" in action:
            step["target"] = action["target_id"]
            assert step["target"] in action_refs(state["actions"])[ref]["targets"]
        steps.append(Step(**step).model_dump(exclude_none=True))
    plan, _, failure = resolve_plan(state, steps)
    assert not failure and plan == actions
    return dict(decision_id=args["decision_id"], steps=steps)


def validate_receipts(body, view, request):
    assert view["status"] == body["status"]
    expected = body.get("receipts", [body] if "request_id" in body else [])
    for before, after in zip(expected, view["receipts"], strict=True):
        for key in ("status", "submission_seq", "observation_seq"):
            assert before.get(key) == after.get(key)
        verified = view.get("verification", {}).get("request_id") == before["request_id"]
        if verified:
            assert "request_id" not in after
        elif (before["status"] == "unconfirmed" or "receipt_source" in before
              or (view.get("snapshot_status") == "unavailable" and before.get("effect_status") != "observed")):
            assert before["request_id"] == after["request_id"]
        else:
            assert "request_id" not in after
    if expected:
        steps = view["receipts"] + view.get("not_attempted", [])
        assert [item["ref"] for item in steps] == [item["ref"] for item in request["steps"]]
        assert len({r["request_id"] for r in expected}) == len(expected)


class RecordedBridge(CompanionBridge):
    """Replace only game I/O and missing inter-card frames. No live session paths."""

    def __init__(self, prior, result, later=None):
        super().__init__(Path(), INDEX, prior["seat"])
        self.state = prior
        self.result = result.copy()
        self.later = later
        self.replies = list(self.result.pop("receipts", []))
        if not self.replies:
            fields = ("request_id", "status", "reason", "ack_ms", "effect_status", "submission_seq", "observation_seq")
            self.replies.append({k: self.result.pop(k) for k in fields if k in self.result})
        for key in ("status", "reason", "submitted_count", "observed_count", "followup_ms"):
            self.result.pop(key, None)

    async def _request(self, kind, decision_id, **params):
        receipt = self.replies.pop(0).copy()
        if "kind" in receipt:
            assert receipt.pop("kind") == kind
            for key, value in params.items():
                assert receipt.pop(key) == value
        return receipt

    async def _wait_next_card(self, start, before, receipt, next_play, original):
        # 0.6.0 recorded all ACKs but no intermediate hand. Feed the next ACK only
        # for steps actually attempted after an observed play, never infer success.
        assert receipt["effect_status"] == "observed" and self.replies

    def refresh(self):
        if self.replies:
            return
        if self.state is not self.result and self.state is not self.later:
            self.state = self.result
        elif self.later is not None:
            self.state = self.later

    def _snapshot(self, **result):
        assert not self.replies
        if self.later is not None:
            assert self.state is self.later
        data = self.state.copy()
        data[self.seat] = {k: v for k, v in data[self.seat].items() if k != "current_build"}
        data.pop("timed_out", None)
        result.pop("followup_ms", None)  # Local replay clock is not a game measurement.
        return compact_snapshot(data | result)


async def replay(calls):
    states, views, requests = {}, {}, {}
    joined = {}
    # Use a fixed 12-digit starting number so measurements are reproducible.
    windows = {}

    def public_window(data):
        if not data.get("decision_id"):
            return data
        key = data["decision_id"]
        number = windows.setdefault(key, 100000000000 + len(windows))
        return data | {"decision_id": decision_ref(key, number)}

    for number, (name, args, body) in calls.items():
        if "phase" in body:
            previous = states[next(reversed(states))] if states else None
            state = states[number] = restore(public_window(body))
            if name in ("submit_action", "submit_cards"):
                request = translate(previous, public_window(args))
                requests[number] = request | {"steps": [s["ref"] if len(s) == 1 else s for s in request["steps"]]}
                bridge = RecordedBridge(previous, state)
                views[number] = await bridge.act(**request, wait_ms=0)
                validate_receipts(body, views[number], request)
                if number in WAITS:
                    later = restore(public_window(calls[WAITS[number]][2]))
                    joined[number] = await RecordedBridge(previous, state, later).act(**request)
                    validate_receipts(body, joined[number], request)
                    validate(later, joined[number])
            else:
                views[number] = compact_snapshot(state)
            validate(state, views[number])
        elif name == "get_build":
            views[number] = compact_build(body, INDEX)
        elif name == "get_history":
            views[number] = compact_history(body, INDEX)
        elif name == "get_definitions":
            views[number] = knowledge_mcp.get_definitions(**args)
        elif name == "lookup_game":
            views[number] = knowledge_mcp.lookup_game(**args)
        else:
            views[number] = body
    return states, views, requests, joined


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    args = parser.parse_args()
    calls, reads = transcript(args.root)
    states, views, requests, joined = asyncio.run(replay(calls))
    original = {i: measure(body) for i, (_, _, body) in calls.items()}
    formatted = {i: measure(view) for i, view in views.items()}
    merged = formatted.copy()
    for first, second in WAITS.items():
        merged[first] = measure(joined[first])
        del merged[second]
        print("projected wait", first, second, dict(merged[first]))
    print("step tool read old_B new_B old_text new_text old_struct new_struct old_sdk new_sdk")
    for i, (name, _, _) in calls.items():
        print(i, name, int(i in reads), *(table[i][field] for field in ("bytes", "text", "structured", "sdk")
                                         for table in (original, formatted)))
    battle = [i for i in reads if i in states and states[i]["in_battle"]]
    print("battle offers", Counter(a["kind"] for i in battle for a in states[i]["actions"]))
    action_ids = [i for i in battle if i in requests]
    print("battle requests", len(action_ids), sum(tokens(compact(calls[i][1])) for i in action_ids),
          sum(tokens(compact(requests[i])) for i in action_ids))
    for label, ids in (("resume", RESUME), ("battle", battle), ("round1", ROUND), ("play", calls)):
        for scenario, table in (("original", original), ("format", formatted), ("projected", merged)):
            samples = [table[i] for i in ids if i in table]
            print(label, scenario, dict(sum(samples, Counter())), "max_B", max(s["bytes"] for s in samples))


if __name__ == "__main__":
    main()
