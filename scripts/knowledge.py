"""Build and query WitchCompanion's local Chinese game reference, without starting Unity."""

import argparse
from collections import Counter
import csv
import json
from pathlib import Path
import re
import sys


ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "reference" / "game-data"
RAW = DATA / "raw"
RULES = ROOT / "docs" / "rules.md"

GROUPS = {
    "职业": "career",
    "职业技能": "careercard",
    "卡牌": (
        "blood burningcard card combo counterattackcard Crowdfundingcard cursecard "
        "elementscard healcard luckycard nocard onlinecard perceivecard ReturnAgain "
        "ritualcard shadowcard SpellCard timekeeper universalcard veilcard"
    ),
    "状态": "buff SpecialBuff",
    "敌人": "enemy",
    "敌人行动": "enemycard",
    "遗物": "relic CrowdFundingRelic",
    "祝福": "blessing CrowdfundingBlessing",
    "火漆": "enchtag Crowdfundingenchtag",
    "难度": "Hard",
    "命运": "destiny",
    "卡包": "cardpack",
    "关键词": "keyword",
    "伙伴": "Partner FightPartner",
    "伙伴行动": "PartnerCard",
}

# Only literal numeric parameters are useful out of combat. Never evaluate scripts.
BASE_VALUE = re.compile(
    r'AddDescription\(\s*"(\d+)"\s*,\s*"([^"]+)"\s*,\s*"(-?\d+(?:\.\d+)?)"\s*\)'
)
EFFECT_FIELDS = (
    "Description", "Description1", "Description2", "BackDescription",
    "Action1", "Action2", "Passive1", "Passive2",
)
TEXT_FIELDS = ("Title", "Type", "BackName", "Rarity") + EFFECT_FIELDS
NUMERIC_FIELDS = (
    "Expend", "SanMax", "Hp", "Attack", "Defend", "ActionCount", "UpperBound",
    "ReducePerTurn", "ReducePerAttacked", "ReducePerUse",
)


def read_table(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = csv.DictReader(stream)
        next(rows)  # Field descriptions, skipped by GameConfigData too.
        result = {}
        for row in rows:
            if not row["Id"]:
                continue
            key = row["Id"].replace("*", "")
            if key in result:
                raise ValueError(f"Duplicate Id {key} in {path}")
            result[key] = row
        return result


def plain(text):
    return " ".join(re.sub(r"</?[a-zA-Z][^>]*>", " ", text).split())


def entry_for(kind, key, row):
    entry = {"id": key, "kind": kind, "name": row.get("Name") or row.get("Keywords") or key}
    for field in TEXT_FIELDS:
        if row.get(field):
            entry[field] = plain(row[field])
    for field in NUMERIC_FIELDS:
        if row.get(field):
            entry[field] = int(row[field])
    if row.get("CanZero"):
        entry["CanZero"] = row["CanZero"] == "TRUE"

    if kind == "职业":
        entry["skills"] = [row[k].replace("*", "") for k in ("Skill1", "Skill2") if row[k]]
    if kind in ("卡牌", "遗物", "祝福", "火漆"):
        entry["pack"] = row.get("PackBelong") or "cardpack_1"
    if kind in ("卡牌", "职业技能") and row.get("Tag"):
        entry["keywords"] = ["keyword_" + tag.strip() for tag in row["Tag"].split(",")]
    if row.get("CardList"):
        entry["action_pool"] = [action.strip() for action in row["CardList"].split(",") if action.strip()]

    template = entry.get("Description", "") + entry.get("BackDescription", "")
    values = {}
    script = row.get("InitScript") or ""
    assignments = Counter(re.findall(r'AddDescription\(\s*"(\d+)"', script))
    for index, label, value in BASE_VALUE.findall(script):
        token = "{" + str(int(index) - 1) + "}"
        if token in template and assignments[index] == 1:
            values[token] = {"kind": label, "value": float(value) if "." in value else int(value)}
    if values:
        entry["base_values"] = values
    return entry


def link_terms(index):
    # Match the longest name first so 使魔化 never implies 魔化. A keyword and
    # a status can share a name. Some templates use {buff_id} instead of a name.
    by_text = {}
    summaries = {}
    fields = ("id", "kind", "name", "Description", "related_rules")
    for key, entry in index.items():
        if entry["kind"] in ("关键词", "状态"):
            by_text.setdefault(entry["name"], []).append(key)
            by_text["{" + key + "}"] = [key]
            summaries[key] = {field: entry[field] for field in fields if field in entry}
    pattern = re.compile("|".join(re.escape(term) for term in sorted(by_text, key=len, reverse=True)))

    for key, entry in index.items():
        if entry["kind"] == "规则":
            continue
        tags = entry.get("keywords", [])
        related = {tag: summaries[tag] for tag in tags}
        texts = [entry[field] for field in EFFECT_FIELDS if field in entry]
        # A configured keyword may be the only mention of a delayed status.
        texts.extend(index[tag]["Description"] for tag in tags)
        for term in pattern.findall(" ".join(texts)):
            for ref in by_text[term]:
                related[ref] = summaries[ref]
        related.pop(key, None)
        if related:
            entry["related_terms"] = list(related.values())


def build_index():
    index = {}
    for kind, tables in GROUPS.items():
        for table in tables.split():
            texts = read_table(RAW / "text" / f"{table}.csv")
            if table in ("keyword", "cardpack"):
                configs = texts
            else:
                configs = read_table(RAW / f"{table}.csv")
                if texts.keys() != configs.keys():
                    raise ValueError(f"Config and translation IDs differ in {table}")
            for suffix, config in configs.items():
                key = f"{table}_{suffix}"
                index[key] = entry_for(kind, key, texts[suffix] | config)

    pack_lists = {"卡牌": "cards", "遗物": "relics"}
    for entry in index.values():
        if entry["kind"] in pack_lists:
            pack = index[entry["pack"]]
            pack.setdefault(pack_lists[entry["kind"]], []).append(entry["id"])

    for section in RULES.read_text(encoding="utf-8").split("\n## ")[1:]:
        title, body = section.split("\n", 1)
        key = "rule_" + title
        index[key] = {"id": key, "kind": "规则", "name": title, "Description": body.strip()}
        linked_ids = set(re.findall(r"`([A-Za-z0-9_]+)`", body))
        for entry in index.values():
            if entry["id"] in linked_ids or (entry["kind"] in ("关键词", "状态") and entry["name"] in title):
                entry.setdefault("related_rules", []).append(key)
    link_terms(index)
    return index


def _summary(entry):
    return {k: v for k, v in entry.items() if k not in ("cards", "relics", "related_terms", "action_pool")}


def _lookup_rank(entry, term):
    if term == entry["id"].casefold():
        return -1
    names = [entry[k].casefold() for k in ("id", "name", "BackName", "Title") if k in entry]
    if term in names:
        return 0
    if any(term in name for name in names):
        return 1
    if any(term in str(entry.get(k, "")).casefold() for k in TEXT_FIELDS + ("kind",)):
        return 2


def lookup_game(index, query, offset=0, *, details=True):
    term = query.replace("*", "").strip().casefold()
    if not term or offset < 0:
        raise ValueError("请提供名称、ID 或关键词，offset 必须非负")
    matches = []
    for entry in index.values():
        rank = _lookup_rank(entry, term)
        if rank == -1:
            results = [entry if details else _summary(entry)] + [index[k] for k in entry.get("related_rules", [])]
            return {"total": len(results), "results": results[offset:offset + 8]}
        if rank is not None:
            matches.append((rank, entry))
    matches.sort(key=lambda item: item[0])
    results = []
    for rank, entry in matches[offset:offset + 8]:
        if details:
            results.append(entry)
        elif rank == 0:
            results.append(_summary(entry))
        else:
            results.append({k: entry[k] for k in ("id", "name", "kind", "BackName", "Expend") if k in entry})
    return {"total": len(matches), "results": results}


def lookup_private_stock(index, ids, kind, query, offset=0, *, details=False):
    if offset < 0:
        raise ValueError("offset 必须非负")
    term = query.replace("*", "").strip().casefold()
    if term in ("卡牌", "遗物") and term != kind:
        return {"total": 0, "results": []}
    matches = []
    for key in dict.fromkeys(ids):
        entry = index[key] if key in index else {"id": key, "name": key, "kind": kind}
        rank = 0 if not term or term == kind else _lookup_rank(entry, term)
        if rank == -1:
            matches = [(rank, entry)]
            break
        if rank is not None:
            matches.append((rank, entry))
    matches.sort(key=lambda item: item[0])
    fields = ("id", "name", "Expend", "Description", "Description1", "Description2", "BackName", "BackDescription", "base_values")
    return {"total": len(matches), "results": [
        entry if details else {key: entry[key] for key in fields if key in entry}
        for _, entry in matches[offset:offset + 8]
    ]}


def get_definitions(index, ids, *, details=True):
    definitions = {}
    missing = []
    for key in dict.fromkeys(item.replace("*", "") for item in ids):
        if key in index:
            definitions[key] = index[key] if details else _summary(index[key])
        else:
            missing.append(key)
    return {"definitions": definitions, "missing": missing}


def snapshot_ids(value):
    if isinstance(value, list):
        for child in value:
            yield from snapshot_ids(child)
    elif isinstance(value, dict):
        for key, child in value.items():
            if key == "definition_id" or (key == "effect_id" and child != "unknown"):
                yield child
            elif key == "status_changes" and isinstance(child, dict):
                yield from child
            else:
                yield from snapshot_ids(child)


def cli_state_ids(state):
    """A public decision also has short 'id' fields. Unit IDs are targets, never definitions."""
    yield from snapshot_ids(state)
    for face in state.get("faces", {}).values():
        if isinstance(face, list):
            yield face[0]
        elif "id" in face:
            yield face["id"]
    for field in ("actions", "inactive"):
        groups = state.get(field)
        if isinstance(groups, dict):
            for rows in groups.values():
                for item in rows:
                    if isinstance(item, dict) and item.get("id"):
                        yield item["id"]
    for side in ("enemies", "allies"):
        for unit in state.get(side, []):
            for intent in unit.get("visible_intents", []):
                if isinstance(intent, dict) and intent.get("id"):
                    yield intent["id"]
    statuses = state.get("statuses")
    if isinstance(statuses, dict):
        columns = state.get("status_fields", {}).get("definitions")
        id_column = columns.index("id") if columns else "id"
        for rule in statuses.values():
            yield rule[id_column]


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("query", nargs="?", help="名称、ID 或效果关键词")
    action.add_argument("--ids", nargs="+", help="批量读取原版 ID")
    action.add_argument("--state", type=Path, help="用 JSON 快照中的 definition_id 关联定义")
    action.add_argument("--export", action="store_true", help="导出本地 knowledge.json")
    parser.add_argument("--offset", type=int, default=0, help="搜索时跳过的条数")
    args = parser.parse_args()
    if not RAW.is_dir():
        parser.error("缺少本机数据，请先运行 scripts/extract_game_tables.py，见 docs/knowledge.md")
    index = build_index()
    if args.export:
        path = DATA / "knowledge.json"
        path.write_text(json.dumps(index, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        result = {"total": len(index), "counts": Counter(e["kind"] for e in index.values())}
    elif args.state:
        state = json.loads(args.state.read_text(encoding="utf-8-sig"))
        result = {"state": state, **get_definitions(index, cli_state_ids(state))}
    elif args.ids:
        result = get_definitions(index, args.ids)
    else:
        result = lookup_game(index, args.query, args.offset)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
