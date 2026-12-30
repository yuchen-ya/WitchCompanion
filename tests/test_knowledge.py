# /// script
# requires-python = ">=3.12"
# dependencies = ["mcp==2.3.0"]
# ///
"""Query the local reference over stdio and the CLI, without a game session."""

import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from mcp import Client, StdioServerParameters


SERVER = Path(__file__).resolve().parents[1] / "scripts" / "knowledge_mcp.py"


def terms(entry):
    return {term["id"]: term["Description"] for term in entry["related_terms"]}


class KnowledgeTest(unittest.IsolatedAsyncioTestCase):
    def test_state_resolves_action_skill_intent_and_status_but_not_unit_targets(self):
        example = SERVER.parents[1] / "docs" / "example-state.json"
        output = subprocess.check_output([sys.executable, SERVER.with_name("knowledge.py"), "--state", example])
        result = json.loads(output)
        self.assertEqual(set(result["definitions"]), {
            "card_1", "card_2", "card_4", "career_1", "career_14", "careercard_18", "careercard_19",
            "relic_24", "enemy_10001", "enemycard_defence", "buff_toxin",
        })
        self.assertEqual(result["missing"], [])

    def test_state_finds_removed_status_in_visible_change(self):
        change = {"instance_id": "m1", "status_changes": {"buff_weak": [2, None]}}
        state = {"recent_events": [{"event": "visible_change", "changes": [change]}]}
        with TemporaryDirectory() as directory:
            path = Path(directory) / "state.json"
            path.write_text(json.dumps(state), encoding="utf-8")
            output = subprocess.check_output([sys.executable, SERVER.with_name("knowledge.py"), "--state", path])
        result = json.loads(output)
        self.assertEqual(set(result["definitions"]), {"buff_weak"})
        self.assertEqual(result["missing"], [])

    async def test_card_costs_and_delayed_effects(self):
        params = StdioServerParameters(command=sys.executable, args=[str(SERVER)])
        async with Client(params) as client:
            result = await client.call_tool("lookup_game", {"query": "魔能之心", "details": True})
            self.assertFalse(result.is_error, result.content)
            heart = result.structured_content["results"][0]
            self.assertEqual(heart["Expend"], 2)
            self.assertIn("回合结束时失去9999生命值2次", terms(heart)["buff_eclipse"])

            ids = ["timekeeper_12", "timekeeper_11", "Crowdfundingcard_74", "careercard_14"]
            result = await client.call_tool("get_definitions", {"ids": ids})
            summaries = result.structured_content["definitions"]
            self.assertTrue(all("related_terms" not in entry for entry in summaries.values()))
            self.assertEqual(set(summaries), set(ids))
            result = await client.call_tool("get_definitions", {"ids": ids, "details": True})
            self.assertFalse(result.is_error, result.content)
            definitions = result.structured_content["definitions"]
            self.assertEqual(set(definitions), set(ids))
            # 封装 names the status directly. 时之魔能 only names it via 刹那.
            for key in ("timekeeper_12", "timekeeper_11"):
                self.assertIn("回合结束时，结算", terms(definitions[key])["buff_timelock"])
            flower = terms(definitions["Crowdfundingcard_74"])
            self.assertIn("不少于30", flower["buff_rebirth"])
            self.assertIn("本次冒险获得永久加强", flower["keyword_Ascension"])

            familiar = terms(definitions["careercard_14"])
            self.assertIn("buff_Demonization", familiar)
            self.assertNotIn("buff_eclipse", familiar)


if __name__ == "__main__":
    unittest.main()
