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
        "用 details=true 展开 related_terms 核对关键词、关联状态、额外代价和延迟结算。"
        "模板数值与行动池不能说明当前效果或敌人意图。请以实战快照和已观察到的结算为准。"
    ),
)
index = knowledge.build_index()


@server.tool()
def lookup_game(query: str, offset: int = 0, details: bool = False) -> dict[str, object]:
    """按名称、ID、效果或规则搜索。精确 ID 附相关判定，宽搜列摘要。details=true 展开全文。每页 8 项，offset 跳过条数。"""
    return knowledge.lookup_game(index, query, offset, details=details)


@server.tool()
def get_definitions(ids: list[str], details: bool = False) -> dict[str, object]:
    """按原版大小写批查 ID。details=true 展开卡包清单、行动池和 related_terms。missing 列未收录 ID。"""
    return knowledge.get_definitions(index, ids, details=details)


if __name__ == "__main__":
    server.run()
