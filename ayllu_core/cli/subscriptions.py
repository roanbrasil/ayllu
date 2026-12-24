"""Check local Claude and Codex login methods without sending model requests."""

import json
import os
import subprocess
import sys

EXCLUDE = (
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_AUTH_TOKEN",
    "ANTHROPIC_BASE_URL",
    "CLAUDE_CODE_OAUTH_TOKEN",
    "CLAUDE_CODE_USE_BEDROCK",
    "CLAUDE_CODE_USE_VERTEX",
    "CLAUDE_CODE_USE_FOUNDRY",
    "OPENAI_API_KEY",
    "CODEX_API_KEY",
    "OPENAI_BASE_URL",
    "GEMINI_API_KEY",
    "GOOGLE_API_KEY",
    "GOOGLE_GENAI_USE_VERTEXAI",
)


def preflight():
    """Remove inherited API overrides from the Guardian and all its children."""
    for key in EXCLUDE:
        os.environ.pop(key, None)
    commands = {
        "claude": ["claude", "auth", "status"],
        "codex": ["codex", "login", "status"],
    }
    for role, cmd in commands.items():
        try:
            result = subprocess.run(
                cmd,
                check=True,
                capture_output=True,
                text=True,
                timeout=15,
                stdin=subprocess.DEVNULL,
            )
            if role == "claude":
                data = json.loads(result.stdout)
                valid = (
                    isinstance(data, dict)
                    and data.get("loggedIn") is True
                    and data.get("authMethod") == "claude.ai"
                )
            else:
                lines = (result.stdout + "\n" + result.stderr).splitlines()
                valid = any(line.strip() == "Logged in using ChatGPT" for line in lines)
        except (ValueError, OSError, subprocess.SubprocessError):
            valid = False
        if not valid:
            raise ValueError(
                f"{role} account login could not be confirmed. Guardian startup stopped."
            )
    return "Claude account and ChatGPT login confirmed"


if __name__ == "__main__":
    try:
        print(preflight())
    except ValueError as error:
        sys.exit(str(error))
