"""Send one synthetic message across three MCP sessions in a fresh room."""

import argparse
import asyncio
import sys
import uuid
from contextlib import AsyncExitStack

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from ayllu_core.runtime.team import ROOT


async def check(broker):
    room = "check-" + uuid.uuid4().hex[:12]
    message = "Review the checkout retry limit"
    async with AsyncExitStack() as stack:
        for member in ("codex", "claude", "gemini"):
            params = StdioServerParameters(
                command=sys.executable,
                args=[
                    "-m",
                    "ayllu_core",
                    "mcp",
                    member,
                    "--broker",
                    broker,
                    "--room",
                    room,
                ],
                cwd=str(ROOT),
            )
            streams = await stack.enter_async_context(stdio_client(params))
            session = await stack.enter_async_context(ClientSession(*streams))
            await session.initialize()
            if member == "codex":
                result = await session.call_tool(
                    "discuss", {"thread": "demo", "text": message}
                )
                if result.isError:
                    raise RuntimeError("Could not publish the test message")
            else:
                result = await session.call_tool("inbox", {"after": 0})
                rows = (result.structuredContent or {}).get("result", [])
                if result.isError or not any(
                    row.get("agent") == "codex"
                    and row.get("text") == message
                    and row.get("thread") == "demo"
                    for row in rows
                ):
                    raise RuntimeError(f"{member} did not receive the test message")
    print(f"{broker} OK · codex sent one message · claude and gemini received it")
    print(f"./ayllu web --broker {broker} --room {room}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--broker", choices=["kafka", "chaski"], default="kafka")
    asyncio.run(check(parser.parse_args().broker))
