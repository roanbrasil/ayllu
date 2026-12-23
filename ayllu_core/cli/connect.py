"""Open a coding client in the Kafka sample project, or inspect its MCP entry."""

import argparse
import json
import os
from pathlib import Path

from ayllu_core.cli.local_config import FILES, configure


def client_command(client, settings, inspect):
    if client in ("agy", "antigravity"):
        return ["agy", "mcp", "list"] if inspect else ["agy"]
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
    parser.add_argument("client", choices=[*FILES, "agy", "antigravity"])
    parser.add_argument(
        "--project", type=Path, default=Path.home() / "ayllu-kafka-demo"
    )
    parser.add_argument("--room", default="kafka-demo")
    parser.add_argument("--inspect", action="store_true")
    opts = parser.parse_args()
    if opts.client in ("agy", "antigravity"):
        if opts.room != "kafka-demo":
            parser.error("Configure custom rooms using agy mcp add")
        opts.project.mkdir(parents=True, exist_ok=True)
        os.chdir(opts.project)
        command = client_command(opts.client, {}, opts.inspect)
        os.execvp(command[0], command)
    commands = configure(opts.project, "langchain", "kafka", opts.room, strict=True)
    command = client_command(opts.client, commands[opts.client], opts.inspect)
    os.chdir(opts.project)
    os.execvp(command[0], command)
