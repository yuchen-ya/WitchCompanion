# /// script
# requires-python = ">=3.12"
# dependencies = ["mcp==2.3.0"]
# ///
"""Query the local reference over stdio, without a game session."""

from pathlib import Path
import sys
import unittest

from mcp import Client, StdioServerParameters


SERVER = Path(__file__).resolve().parents[1] / "scripts" / "knowledge_mcp.py"


def terms(entry):
    return {term["id"]: term["Description"] for term in entry["related_terms"]}


class KnowledgeTest(unittest.IsolatedAsyncioTestCase):
    async def test_card_costs_and_delayed_effects(self):
        params = StdioServerParameters(command=sys.executable, args=[str(SERVER)])
        async with Client(params) as client:
            result = await client.call_tool("lookup_game", {"query": "魔能之心"})
            self.assertFalse(result.is_error, result.content)
            heart = result.structured_content["results"][0]
            self.assertEqual(heart["Expend"], 2)
            self.assertIn("回合结束时失去9999生命值2次", terms(heart)["buff_eclipse"])

            ids = ["timekeeper_12", "timekeeper_11", "Crowdfundingcard_74", "careercard_14"]
            result = await client.call_tool("get_definitions", {"ids": ids})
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
