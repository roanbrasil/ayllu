"""Create project-scoped client settings without replacing existing files."""

import argparse
import json
import re
from pathlib import Path

from ayllu_core.runtime.team import ROOT

FILES = {
    "codex": ".codex/config.toml",
    "gemini": ".gemini/settings.json",
    "claude": ".mcp.json",
}


def configure(project, engine, broker, room, *, strict=False):
    if not re.fullmatch(r"[a-z][a-z0-9-]{0,48}", room):
        raise ValueError("Invalid room slug")
    project = project.resolve()
    name = f"ayllu-{engine}-{broker}"
    commands = {}
    files = {}
    for client, filename in FILES.items():
        path = project / filename
        if path.is_symlink() or path.parent.is_symlink():
            raise ValueError(f"Refusing linked settings at {path}")
        command = str(ROOT / "ayllu")
        args = ["mcp", client, "--engine", engine, "--broker", broker, "--room", room]
        commands[client] = {"command": command, "args": args}
        if client == "codex":
            data = f"[mcp_servers.{name}]\ncommand = {json.dumps(command, ensure_ascii=False)}\nargs = {json.dumps(args)}\n"
        else:
            data = json.dumps({"mcpServers": {name: commands[client]}}, indent=2) + "\n"
        if path.exists():
            if strict and path.read_text() != data:
                raise ValueError(
                    f"Existing settings differ at {path}. Choose a new --project directory."
                )
            print("Preserving", path)
        else:
            files[path] = data
    for path, data in files.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("x") as out:
            out.write(data)
        print("Created", path)
    return commands


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "engine", nargs="?", choices=["langchain", "sinew"], default="langchain"
    )
    parser.add_argument(
        "broker", nargs="?", choices=["chaski", "kafka", "p2p"], default="chaski"
    )
    parser.add_argument("--project", type=Path, default=ROOT)
    parser.add_argument("--room", default="studio")
    options = parser.parse_args()
    configure(options.project, options.engine, options.broker, options.room)
