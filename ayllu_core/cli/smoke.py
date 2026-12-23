"""Exercise three independent stdio clients and a real local model."""

import asyncio
import json
import sys
import uuid
from contextlib import AsyncExitStack

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from ayllu_core.runtime.team import route


async def run(backend, engine):
    room = "check-" + uuid.uuid4().hex[:8]
    async with AsyncExitStack() as stack:

        async def client(name):
            params = StdioServerParameters(
                command=sys.executable,
                args=[
                    "-m",
                    "ayllu_core",
                    "mcp",
                    name,
                    "--broker",
                    backend,
                    "--engine",
                    engine,
                    "--room",
                    room,
                ],
            )
            pipes = await stack.enter_async_context(stdio_client(params))
            session = await stack.enter_async_context(ClientSession(*pipes))
            await session.initialize()

            async def call(tool, **kwargs):
                r = await session.call_tool(tool, kwargs)
                assert not r.isError, r.content
                return r.structuredContent

            return call

        a, b, c = [await client(n) for n in ("codex", "claude", "gemini")]
        event = await a("discuss", text="Review README spelling.")
        assert (await b("inbox"))["result"][0]["id"] == event["id"]
        await b("discuss", text="Use a dictionary.")
        assert len((await c("inbox", after=event["cursor"]))["result"]) == 1
        await c("discuss", text="Keep product names.")
        plan = await a(
            "coordinate", economy=True, goal="Ask Codex to correct the README spelling."
        )
        assert plan["result"][0]["kind"] == "assignment"
        assert json.loads(plan["result"][0]["text"])["tier"] == "routine"
        summary = await c(
            "coordinate",
            goal="Summarize the discussion in one sentence.",
            summarize=True,
        )
        assert summary["result"][0]["kind"] == "summary"
        stats = (await b("usage"))["result"]
        assert len(stats) == 2 and all(r["inputs"] and r["outputs"] for r in stats)
        print(backend, engine, room, stats, flush=True)


async def main():
    assert (
        route({"claude": {"tier": "advanced", "task": "x"}})["claude"]["model"]
        == "sonnet"
    )
    for backend in ("chaski", "kafka"):
        for engine in ("langchain", "sinew"):
            await run(backend, engine)


if __name__ == "__main__":
    asyncio.run(main())
