"""Exercise the Rust CLI and the installed MCP Python SDK without network access."""

import json
import subprocess
from pathlib import Path

from mcp.types import CallToolResult

ROOT = Path(__file__).resolve().parent


def convert(data, *args):
    return subprocess.run(
        [ROOT / "target/debug/ayllu-ai-native", *args],
        input=data,
        stdout=subprocess.PIPE,
        check=True,
    ).stdout


def main():
    sample = (ROOT.parent / "aap/split.json").read_bytes()
    mcp = "mcp@2025-11-25"
    wire = convert(sample, "pack", f"unsupported,{mcp}")
    result = CallToolResult.model_validate_json(wire)
    assert result.structuredContent["binding"] == mcp
    source = mcp
    for target in ("a2a@1.0", "kafka-value@1", "chaski-payload@1"):
        wire = convert(wire, "bridge", source, target)
        source = target
    assert json.loads(convert(wire, "unpack", source)) == json.loads(sample)
    print("Decision preserved across all four bindings")


if __name__ == "__main__":
    main()
