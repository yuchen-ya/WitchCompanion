# /// script
# requires-python = ">=3.12"
# dependencies = ["mcp==2.3.0"]
# ///
"""Serve the local reference over stdio. No game connection or commands."""

from mcp.server import MCPServer

import knowledge


server = MCPServer(
    "WitchCompanionKnowledge",
    instructions=(
        "只读的原版中文资料。先用 get_definitions 批量读取本局定义，再用 lookup_game 查询名称和判定。"
        "出牌前用 related_terms 核对关键词、关联状态、额外代价和延迟结算。"
        "模板数值与行动池不能说明当前效果或敌人意图。请以实战快照和已观察到的结算为准。"
    ),
)
index = knowledge.build_index()


@server.tool()
def lookup_game(query: str, offset: int = 0) -> dict[str, object]:
    """按名称、ID、效果或规则关键词搜索。related_terms 展示关联词条，精确 ID 还返回相关判定。每页最多 8 项，offset 为跳过的条数。"""
    return knowledge.lookup_game(index, query, offset)


@server.tool()
def get_definitions(ids: list[str]) -> dict[str, object]:
    """按原版大小写批量查 ID。definitions 按 ID 去重，related_terms 展开提到的关键词和状态说明，missing 列出未收录 ID。"""
    return knowledge.get_definitions(index, ids)


if __name__ == "__main__":
    server.run()
