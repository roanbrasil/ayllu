"""Open a coding client in the Kafka sample project, or inspect its MCP entry."""

import argparse
import json
import os
from pathlib import Path

from ayllu_core.cli.local_config import FILES, configure


def client_command(client, settings, inspect):
    command = [client]
    if client == "codex":
        # Project settings may be inactive until the user trusts this directory.
        launcher = json.dumps(settings["command"], ensure_ascii=False)
        args = json.dumps(settings["args"])
        command.extend(
            [
                "-c",
                f"mcp_servers.ayllu-langchain-kafka={{command={launcher},args={args}}}",
            ]
        )
    if inspect:
        command.extend(
            ["mcp", "list"]
            if client == "gemini"
            else ["mcp", "get", "ayllu-langchain-kafka"]
        )
    return command


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("client", choices=FILES)
    parser.add_argument(
        "--project", type=Path, default=Path.home() / "ayllu-kafka-demo"
    )
    parser.add_argument("--room", default="kafka-demo")
    parser.add_argument("--inspect", action="store_true")
    opts = parser.parse_args()
    commands = configure(opts.project, "langchain", "kafka", opts.room, strict=True)
    command = client_command(opts.client, commands[opts.client], opts.inspect)
    os.chdir(opts.project)
    os.execvp(command[0], command)
