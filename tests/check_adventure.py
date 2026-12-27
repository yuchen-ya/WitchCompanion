"""Audit completed battle archives offline. Battle results do not establish a run clear."""

import argparse
from collections import Counter
import json
from pathlib import Path
import sys


SEATS = ("host", "companion")
RESULTS = ("win", "loss", "escaped", "restarted")


def read(path):
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(value, dict):
        raise ValueError("expected a JSON object")
    return value


def check_sequence(rows, key):
    if not isinstance(rows, list):
        raise ValueError(f"missing or invalid {key}")
    for seq, row in enumerate(rows, 1):
        if not isinstance(row, dict) or type(row.get("seq")) is not int or row["seq"] != seq:
            raise ValueError(f"{key} entry {seq} must have seq={seq}")


def check_battle(path, adventure, number, seat):
    battle = read(path)
    for key, expected in (("adventure_id", adventure), ("battle_id", f"{adventure}-{number}"), ("seat", seat)):
        if battle.get(key) != expected:
            raise ValueError(f"{key}={battle.get(key)!r}, expected {expected!r}")
    if not isinstance(battle.get("run_id"), str) or not battle["run_id"]:
        raise ValueError("missing run_id")

    events = battle.get("events")
    check_sequence(events, "events")
    submitted = {}
    observed = set()
    result = None
    counts = Counter()
    for event in events:
        seq = event["seq"]
        if type(event.get("elapsed_ms")) is not int or event["elapsed_ms"] < 0:
            raise ValueError(f"seq={seq} invalid elapsed_ms")
        kind = event.get("event")
        if kind == "submitted":
            if event.get("kind") not in ("play_card", "use_skill"):
                raise ValueError(f"seq={seq} invalid action kind")
            for key in ("instance_id", "definition_id", "card_id"):
                if key == "card_id" and key not in event:
                    continue
                if not isinstance(event.get(key), str) or not event[key]:
                    raise ValueError(f"seq={seq} missing {key}")
            if "targets" in event:
                targets = event["targets"]
                if not isinstance(targets, list) or not targets or not all(isinstance(t, str) and t for t in targets):
                    raise ValueError(f"seq={seq} invalid targets")
            submitted[seq] = event
            counts[event["kind"]] += 1
        elif kind == "observed":
            ref = event.get("submission_seq")
            if type(ref) is not int or ref not in submitted:
                raise ValueError(f"seq={seq} no prior submission for submission_seq={ref!r}")
            if ref in observed:
                raise ValueError(f"seq={seq} duplicate observation for submission_seq={ref}")
            # Older fights in a resumed adventure may omit card_id on both sides.
            for key in ("kind", "definition_id", "instance_id", "card_id", "targets"):
                if event.get(key) != submitted[ref].get(key):
                    raise ValueError(f"seq={seq} {key} differs from submission_seq={ref}")
            observed.add(ref)
        elif kind == "battle_result":
            if result is not None or event.get("outcome") not in RESULTS:
                raise ValueError(f"seq={seq} duplicate or invalid battle_result")
            result = event["outcome"]
        elif kind == "burned":
            if not event.get("card_id") or not event.get("definition_id"):
                raise ValueError(f"seq={seq} burned card has no identity")
            counts["burned"] += 1
        elif kind == "health_interrupted":
            if event.get("reason") not in ("health_critical", "resurrecting"):
                raise ValueError(f"seq={seq} invalid health interruption")
        elif kind in ("damage", "hit_display"):
            if type(event.get("amount")) is not int or event["amount"] <= 0 or not event.get("target_id"):
                raise ValueError(f"seq={seq} missing hit amount or target")
            if kind == "hit_display" and event.get("effect_id") != "unknown":
                raise ValueError(f"seq={seq} replay does not identify a triggering effect")
        elif kind not in ("visible_change", "overclock"):
            raise ValueError(f"seq={seq} unknown event {kind!r}")
    missing = submitted.keys() - observed
    if missing:
        raise ValueError(f"missing observations for submissions {sorted(missing)}")
    if result is None:
        raise ValueError("missing battle_result" if events else "empty archive, no verified result")
    counts["observed"] = len(observed)
    return battle["run_id"], result, counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session", type=Path, required=True, help="directory containing journal.json")
    root = parser.parse_args().session
    try:
        journal = read(root / "journal.json")
        adventure, completed = journal.get("adventure_id"), journal.get("completed")
        if not isinstance(adventure, str) or not adventure or type(completed) is not int or completed < 0:
            raise ValueError("invalid adventure_id or completed")
        check_sequence(journal.get("messages"), "messages")
    except (OSError, ValueError) as error:
        print(f"journal.json: {error}", file=sys.stderr)
        return 1

    results = Counter()
    totals = {seat: Counter() for seat in SEATS}
    for number in range(1, completed + 1):
        records = {}
        for seat in SEATS:
            path = root / f"battle-{number}-{seat}.json"
            try:
                records[seat] = check_battle(path, adventure, number, seat)
            except (OSError, ValueError) as error:
                print(f"{path.name}: {error}", file=sys.stderr)
        if len(records) != 2:
            continue
        # A new room can resume a save. Compare room IDs only within the same battle.
        if records["host"][:2] != records["companion"][:2]:
            print(f"battle-{number} (run_id, result) mismatch: host={records['host'][:2]}, "
                  f"companion={records['companion'][:2]}", file=sys.stderr)
            continue
        results[records["host"][1]] += 1
        for seat in SEATS:
            totals[seat].update(records[seat][2])

    unverified = completed - results.total()
    print(f"adventure_id={adventure} messages={len(journal['messages'])} completed={completed} unverified={unverified}")
    print("verified battles:", " ".join(f"{key}={results[key]}" for key in RESULTS))
    for seat, counts in totals.items():
        print(f"{seat}: play_card={counts['play_card']} use_skill={counts['use_skill']} "
              f"observed={counts['observed']} burned_events={counts['burned']}")
    return int(unverified > 0)


if __name__ == "__main__":
    sys.exit(main())
