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
        "模板数值与行动池不能说明当前效果或敌人意图。请以实战快照和已观察到的结算为准。"
    ),
)
index = knowledge.build_index()


@server.tool()
def lookup_game(query: str, offset: int = 0) -> dict[str, object]:
    """按名称、ID、效果或规则关键词搜索。精确 ID 一并返回相关判定。每页最多 8 项，offset 为跳过的条数。"""
    return knowledge.lookup_game(index, query, offset)


@server.tool()
def get_definitions(ids: list[str]) -> dict[str, object]:
    """批量查区分大小写的定义 ID。返回去重后的 definitions 和未收录的 missing。"""
    return knowledge.get_definitions(index, ids)


if __name__ == "__main__":
    server.run()
