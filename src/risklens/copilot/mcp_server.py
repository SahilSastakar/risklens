"""MCP server with three read-only tools over the gold data and the policies.

uv run --group copilot python -m risklens.copilot.mcp_server
"""

from __future__ import annotations

from mcp.server.mcpserver import MCPServer

from risklens.copilot import tools
from risklens.copilot.data import connect
from risklens.copilot.search import openai_client, search_policy

server = MCPServer("risklens")
con = connect()


@server.tool()
def metric(name: str, group_by: str | None = None, region: str | None = None) -> list[dict]:
    """A governed risk metric, optionally grouped or filtered by region."""
    return tools.run_metric_query(con, name, group_by, {"region": region} if region else None)


@server.tool()
def explain(transaction_id: str) -> dict:
    """Why one payment got its decision."""
    return tools.explain_decision(con, transaction_id)


@server.tool()
def policy(question: str) -> list[dict]:
    """Search the fraud policies."""
    return search_policy(openai_client(), question)


if __name__ == "__main__":
    server.run()
