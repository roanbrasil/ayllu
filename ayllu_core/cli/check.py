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
        peers = {}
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
            peers[member] = session
        if broker == "p2p":
            for _ in range(40):
                statuses = [
                    (await s.call_tool("peer_status", {})).structuredContent
                    for s in peers.values()
                ]
                if all(
                    len(r["subscribers"]) >= 2 and len(r["discovered"]) >= 2
                    for r in statuses
                ):
                    break
                await asyncio.sleep(0.25)
            else:
                raise RuntimeError("Mesh did not converge")
        for member, session in peers.items():
            if member == "codex":
                result = await session.call_tool(
                    "discuss", {"thread": "demo", "text": message}
                )
                if result.isError:
                    raise RuntimeError("Could not publish the test message")
            else:
                if broker in ("p2p", "chaski"):
                    for _ in range(25):
                        page = await session.call_tool("inbox", {"after": 0})
                        if (page.structuredContent or {}).get("result"):
                            break
                        await asyncio.sleep(0.2)
                    result = page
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
    if broker == "p2p":
        return
    print(f"./ayllu web --broker {broker} --room {room}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--broker", choices=["kafka", "chaski", "p2p"], default="kafka")
    asyncio.run(check(parser.parse_args().broker))
