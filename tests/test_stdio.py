"""Start the real server over stdio, as an MCP client would, and list its tools. Needs no credentials."""

import asyncio
import sys

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


def test_stdio_lists_tools(tmp_path):
    async def main():
        params = StdioServerParameters(
            command=sys.executable,
            args=["-c", "import tcd_past_papers_mcp, sys; sys.exit(tcd_past_papers_mcp.main(['serve']))"],
            env={"TCD_PAST_PAPERS_CACHE": str(tmp_path), "TCD_PAST_PAPERS_CREDENTIALS": str(tmp_path / "none")},
        )
        async with stdio_client(params) as (read, write), ClientSession(read, write) as session:
            await session.initialize()
            return {t.name for t in (await session.list_tools()).tools}

    names = asyncio.run(asyncio.wait_for(main(), 60))
    assert names == {"search_modules", "list_papers", "list_subjects", "read_paper", "save_papers", "refresh_index"}
