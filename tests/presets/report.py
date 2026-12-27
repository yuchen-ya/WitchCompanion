"""Summarize one preset battle from two QA snapshots or its saved battle logs."""

import argparse
from collections import Counter
import json
from pathlib import Path
import sys


SEATS = ("host", "companion")
OUTCOMES = {"win", "loss", "escaped", "restarted"}


def read(path):
    try:
        value = json.loads(path.read_text(encoding="utf-8-sig"))
    except ValueError as error:
        raise ValueError(f"{path}: {error}") from error
    if not isinstance(value, dict):
        raise ValueError(f"{path}: expected a JSON object")
    return value


def shared_id(rows, key):
    value = rows["host"].get(key)
    if not isinstance(value, str) or not value or rows["companion"].get(key) != value:
        raise ValueError(f"host and companion must have the same {key}")
    return value


def summarize_events(row, label):
    events = row.get("events")
    if not isinstance(events, list):
        raise ValueError(f"{label}: missing events")
    plays = {}
    burned = []
    outcome = None
    for seq, event in enumerate(events, 1):
        if not isinstance(event, dict) or type(event.get("seq")) is not int or event["seq"] != seq:
            raise ValueError(f"{label}: invalid event sequence at {seq}")
        kind = event.get("event")
        if kind == "submitted" and event.get("kind") == "play_card":
            plays[seq] = {"submitted": event, "observed": None}
        elif kind == "observed" and type(event.get("submission_seq")) is int:
            play = plays.get(event["submission_seq"])
            if play is not None:
                if play["observed"] is not None or any(
                    event.get(key) != play["submitted"].get(key)
                    for key in ("kind", "definition_id", "instance_id", "card_id", "targets")
                ):
                    raise ValueError(f"{label}: inconsistent observation at seq={seq}")
                play["observed"] = event
        elif kind == "burned":
            burned.append(event)
        elif kind == "battle_result":
            if outcome is not None or event.get("outcome") not in OUTCOMES:
                raise ValueError(f"{label}: duplicate or invalid battle_result at seq={seq}")
            outcome = event["outcome"]
    return {
        "outcome": outcome,
        "submitted_count": len(plays),
        "observed_count": sum(play["observed"] is not None for play in plays.values()),
        "burned_count": len(burned),
        "plays": list(plays.values()),
        "burned": burned,
    }


def report(session, archived_battle):
    catalog = read(Path(__file__).with_name("decks.json"))
    presets = {seat: read(session / f"preset-{seat}.json") for seat in SEATS}
    snapshots = {seat: read(session / f"{seat}.json") for seat in SEATS}
    match = shared_id(presets, "match")
    if match not in catalog["matches"]:
        raise ValueError(f"unknown preset match: {match!r}")
    run = shared_id(presets, "run_id")
    if shared_id(snapshots, "run_id") != run:
        raise ValueError("the seat snapshots are from a different run than the preset")
    shared_id(snapshots, "session_id")
    adventure = shared_id(snapshots, "adventure_id")

    number = snapshots["host"].get("battle_number") if archived_battle is None else archived_battle
    if type(number) is not int or number <= 0:
        raise ValueError("no battle available")
    if number <= snapshots["host"].get("resumed_battles", 0):
        raise ValueError(f"battle {number} predates this preset run")
    battle_id = f"{adventure}-{number}"

    seats = {}
    for seat in SEATS:
        preset = presets[seat]
        snapshot = snapshots[seat]
        name = catalog["matches"][match][seat]
        if preset.get("seat") != seat or snapshot.get("seat") != seat:
            raise ValueError(f"{seat}: wrong seat identity")
        deck = preset.get("deck")
        if (preset.get("applied") is not True or not isinstance(deck, list)
                or not all(isinstance(card, str) for card in deck)
                or Counter(deck) != catalog["decks"][name]):
            raise ValueError(f"{seat}: applied deck does not match {name!r} in decks.json")
        initial_deck = Counter(deck)
        current_deck = Counter(card["definition_id"] for card in snapshot["player"]["current_build"]["deck"])

        filename = f"{seat}.json" if archived_battle is None else f"battle-{number}-{seat}.json"
        battle = snapshot if archived_battle is None else read(session / filename)
        if archived_battle is None and battle.get("battle_number") != number:
            raise ValueError(f"{filename}: expected battle_number={number}")
        for key, expected in (("run_id", run), ("adventure_id", adventure), ("battle_id", battle_id), ("seat", seat)):
            if battle.get(key) != expected:
                raise ValueError(f"{filename}: {key}={battle.get(key)!r}, expected {expected!r}")
        seats[seat] = {
            "preset": name,
            "applied_deck": initial_deck,
            "current_deck_added": current_deck - initial_deck,
            "current_deck_removed": initial_deck - current_deck,
            **summarize_events(battle, filename),
        }

    host, companion = (seats[seat]["outcome"] for seat in SEATS)
    if host and companion and host != companion:
        raise ValueError(f"{battle_id}: outcomes disagree (host={host}, companion={companion})")
    status = "finished" if host and companion else "pending_confirmation" if host or companion else "unfinished"
    return {
        "match": match, "run_id": run, "battle_id": battle_id,
        "source": "snapshots" if archived_battle is None else "archive",
        "status": status, "outcome": host if status == "finished" else None, "seats": seats,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session", type=Path, required=True, help="QA directory containing preset-host.json")
    parser.add_argument("--battle-number", type=int, help="read this archived battle; omit for the current snapshots")
    args = parser.parse_args()
    try:
        result = report(args.session, args.battle_number)
    except (OSError, KeyError, TypeError, ValueError) as error:
        print(f"Presets report: {error}", file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
