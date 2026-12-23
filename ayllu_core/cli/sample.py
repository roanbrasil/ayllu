"""Set up a Kafka practice room and replay a three-way conversation over MCP."""

import argparse
import asyncio
import json
import subprocess
import tempfile
import uuid
from contextlib import AsyncExitStack
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from ayllu_core.cli.local_config import configure
from ayllu_core.collaboration.aap import decision
from ayllu_core.collaboration.memory import rank_verified

MESSAGES = {
    "codex": "How should we retry delivery of a checkout event?",
    "gemini": "Retry twice with backoff. Keep the same event ID.",
    "claude": "Simulate a timeout and verify the order appears only once.",
}


async def conversation(project, room):
    commands = configure(project, "langchain", "kafka", room, strict=True)
    thread = "retry-" + uuid.uuid4().hex[:8]
    async with AsyncExitStack() as stack:
        sessions = {}
        for member, command in commands.items():
            streams = await stack.enter_async_context(
                stdio_client(StdioServerParameters(**command, cwd=str(project)))
            )
            session = await stack.enter_async_context(ClientSession(*streams))
            await session.initialize()
            sessions[member] = session
        start = None
        seen = []
        for member, message in MESSAGES.items():
            reply = await sessions[member].call_tool(
                "discuss", {"thread": thread, "text": message}
            )
            if reply.isError:
                raise RuntimeError(f"{member} could not post")
            event = reply.structuredContent
            if start is None:
                start = event["cursor"] - 1
            seen.append(event["id"])
            print(member, message)
        for member, session in sessions.items():
            result = await session.call_tool("inbox", {"after": start})
            if (
                result.isError
                or [
                    e["id"]
                    for e in result.structuredContent["result"]
                    if e["thread"] == thread
                ]
                != seen
            ):
                raise RuntimeError(f"Incomplete conversation for {member}")
    print(f"All three MCP sessions read the same messages on ayllu-{room} / {thread}")
    return thread


def bridge(binary, thread):
    def call(*args, data=""):
        return subprocess.run(
            [binary, *args],
            text=True,
            input=data,
            capture_output=True,
            check=True,
            timeout=15,
        ).stdout

    record = decision(
        {
            "thread": thread,
            "participants": {
                label: (name, "scripted") for label, name in zip("ABC", MESSAGES)
            },
            "vote": {"A": "B", "B": "B", "C": "B"},
            "status": "consensus",
            "winner": "B",
        }
    )
    peer = json.loads(call("describe"))
    peer["bindings"] = ["unknown", "kafka-value@1"]
    binding = json.loads(call("negotiate", data=json.dumps(peer)))["binding"]
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "peer.json"
        path.write_text(json.dumps(peer))
        wire = call("pack-for", path, data=json.dumps(record))
    if json.loads(call("unpack", binding, data=wire)) != record:
        raise RuntimeError("Decision changed")
    peer["supports"].remove("report-only")
    try:
        call("negotiate", data=json.dumps(peer))
    except subprocess.CalledProcessError as error:
        if error.stderr.strip() != "missing_capability":
            raise
    else:
        raise RuntimeError("Peer without report-only was accepted")
    print(f"Decision preserved via {binding}. Missing report-only correctly rejected.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--project", type=Path, default=Path.home() / "ayllu-kafka-demo"
    )
    parser.add_argument("--room", default="kafka-demo")
    parser.add_argument(
        "--protocol", type=Path, help="Path to a trusted AI Native Protocol CLI"
    )
    parser.add_argument("--memory", action="store_true")
    args = parser.parse_args()
    project = args.project.resolve()
    thread = asyncio.run(conversation(project, args.room))
    if args.protocol:
        bridge(args.protocol.resolve(), thread)
    if args.memory:
        rows = [
            {"goal": "Recover access after forgetting a password"},
            {"goal": "Sort inventory by supplier"},
        ]
        print("Sample search", rank_verified(rows, "reset login credentials"))
    print(f"Open codex, gemini and claude in separate terminals in {project}")
    print(f"./ayllu web --broker kafka --room {args.room}")
