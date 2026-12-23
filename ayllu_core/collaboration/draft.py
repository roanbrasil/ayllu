"""Turn the Kafka handoff into a local edit in a disposable Git worktree."""

import json
import subprocess
from pathlib import Path

from ayllu_core.collaboration import engineering


def handoff(team, agent, text, stage, thread):
    sent = team.bus.send(agent, text, stage, thread)
    rows = team.bus.read(sent["cursor"] - 1)
    if not rows or rows[0] != sent:
        raise ValueError("Broker did not return the published event")
    return rows[0]["text"]


def draft(team, request, summary, remaining, repo, name, propose=engineering.propose):
    thread = request["thread"]
    used = 0

    def local_edit(agent, prompt):
        nonlocal used
        if len(prompt.encode()) + 512 > remaining:
            raise ValueError("Insufficient budget for edit")
        raw, model, usage = propose(agent, prompt)
        counts = [usage.get(k) for k in ("input_tokens", "output_tokens")]
        if any(type(n) is not int or n < 0 for n in counts):
            raise ValueError("Missing edit usage")
        used = sum(counts)
        team.record(agent, model, *counts, thread, "edit", 0)
        if used > remaining:
            raise ValueError("Edit budget exceeded")
        raw = raw.strip().removeprefix("```json").removesuffix("```").strip()
        return raw, model, usage

    goal = request["text"] + "\nAdvisory summary from the discussion: " + summary
    job = {"local": {"file": name, "goal": goal}}
    result = engineering.run(repo, thread, job, generate=local_edit)
    root = Path(result["paths"]["local"])
    ready = result["ready_for_review"]
    if ready and name.endswith(".rs"):
        # Parse as stdin so rustfmt never follows external module paths.
        check = subprocess.run(
            [
                "rustfmt",
                "--edition",
                "2024",
                "--config",
                "skip_children=true",
                "--emit",
                "stdout",
            ],
            input=(root / name).read_bytes(),
            capture_output=True,
            check=False,
            timeout=20,
            cwd=root,
        )
        ready = check.returncode == 0 and check.stdout == (root / name).read_bytes()
    status = "draft_ready" if ready else "draft_failed"
    team.bus.send(
        "local",
        json.dumps(
            {
                "file": name,
                "base": result["base"],
                "branch": result["branches"]["local"],
                "tokens": used,
            }
        ),
        status,
        thread,
    )
    return {"status": status, "worktree": str(root), "tokens": used}
