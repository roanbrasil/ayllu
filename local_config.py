"""Create per-project client settings without replacing existing files."""
from pathlib import Path
import json
import sys

root = Path(__file__).resolve().parent
python = str(root / ".venv/bin/python")
engine, broker = sys.argv[1:] or ("langchain","chaski")
if engine not in ("langchain","sinew") or broker not in ("chaski","kafka"):
    raise ValueError("Expected langchain or sinew and chaski or kafka")
name = "ayllu-" + engine + "-" + broker
for client, filename in [("codex",".codex/config.toml"),("claude",".mcp.json"),("gemini",".gemini/settings.json")]:
    path = root / filename
    args = [str(root / "ayllu.py"),client,"--engine",engine,"--broker",broker]
    path.parent.mkdir(exist_ok=True)
    if path.exists():
        print("Preserving", path)
        continue
    if client=="codex":
        data = f"[mcp_servers.{name}]\ncommand = {json.dumps(python)}\nargs = {json.dumps(args)}\n"
    else:
        data = json.dumps({"mcpServers":{name:dict(command=python,args=args)}},indent=2)
    with path.open("x") as out:
        out.write(data)
