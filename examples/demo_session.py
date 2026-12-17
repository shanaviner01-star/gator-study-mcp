"""Starts the server over stdio (exactly how Claude Desktop runs it) and calls a few tools.

    python examples/demo_session.py
"""
import asyncio
import json
import sys

from mcp import StdioServerParameters
from mcp.client import Client


async def main() -> None:
    server = StdioServerParameters(command=sys.executable, args=["-m", "gator_mcp"])
    async with Client(server) as c:
        tools = (await c.list_tools()).tools
        print(f"Connected. {len(tools)} tools: {', '.join(t.name for t in tools)}\n")
        for name, args in [("whats_next", {"limit": 3}),
                           ("explain_priority", {"assignment": "exam 2 normalization"}),
                           ("what_if_hours", {"weekday_hours": 5, "weekend_hours": 6})]:
            r = await c.call_tool(name, args)
            body = r.structured_content or json.loads(r.content[0].text)
            print(f">>> {name}({args})\n{json.dumps(body, indent=2)}\n")


asyncio.run(main())
