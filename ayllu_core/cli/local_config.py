"""Create per-project client settings without replacing existing files."""

import argparse
from pathlib import Path
import json


root = Path(__file__).resolve().parents[2]
launcher = str(root / "ayllu")

parser = argparse.ArgumentParser()
parser.add_argument(
    "engine", nargs="?", choices=["langchain", "sinew"], default="langchain"
)
parser.add_argument("broker", nargs="?", choices=["chaski", "kafka"], default="chaski")
options = parser.parse_args()
engine, broker = options.engine, options.broker
name = "ayllu-" + engine + "-" + broker
for client, filename in [
    ("codex", ".codex/config.toml"),
    ("claude", ".mcp.json"),
    ("gemini", ".gemini/settings.json"),
]:
    path = root / filename
    args = ["mcp", client, "--engine", engine, "--broker", broker]
    path.parent.mkdir(exist_ok=True)
    if path.exists():
        print("Preserving", path)
        continue
    if client == "codex":
        data = f"[mcp_servers.{name}]\ncommand = {json.dumps(launcher)}\nargs = {json.dumps(args)}\n"
    else:
        data = json.dumps(
            {"mcpServers": {name: dict(command=launcher, args=args)}}, indent=2
        )
    with path.open("x") as out:
        out.write(data)
