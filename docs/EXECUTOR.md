# Run a draft through a worktree

The executor takes a local plan, reserves a roadmap idea, asks a model for a single edit and runs a named check on a separate Git branch. Passing the check queues a peer review. The operator still controls integration.

## Try the complete loop in a temporary project

From the Ayllu checkout, run the deterministic example. It uses a temporary repository, a small validation fixture and a fixed model response. It needs no Kafka server or model credentials.

```sh
PYTHONPATH=. .venv/bin/python scripts/draft-demo.py
```

The example changes a counter from 1 to 2, checks the file contents and verifies that the original still says 1. Expect `status` to be `draft`, with both `review_requested` and `original_unchanged` true. The request stays in the temporary outbox. The temporary checkout is removed at exit.

To use an actual local model, start Ollama and run the following commands.

```sh
ollama pull qwen3:4b-instruct-2507-q4_K_M
PYTHONPATH=. .venv/bin/python scripts/draft-demo.py --qwen
```

The example exits if the local model is unavailable. It never switches to a paid provider. The normal mission executor can use external providers.

## Run a mission

1. [Register a Kafka mission and start validation](MESH_AND_GOALS.md). In Mission Control, choose an open roadmap idea. Record its ID, assigned role and full Git commit. The live checkout must be clean.
2. Write the plan outside the target checkout. Replace the example commit, idea ID, filename and test below. The file must be a tracked UTF-8 file of at most 32,000 bytes. Use a separate job for each idea.
3. Check the plan yourself. The model receives the selected file and goal. The command runs with the operator's permissions in the draft worktree. A Git worktree shares the host and repository metadata. Run untrusted projects in a disposable environment without production access. Never take commands from a broker message.

```json
{
  "base": "0123456789abcdef0123456789abcdef01234567",
  "jobs": {
    "idea-example": {
      "owner": "codex",
      "file": "examples/counter.py",
      "goal": "Update the documentation example to initialize the counter at 2.",
      "check": ["python3", "-I", "-c", "from pathlib import Path; assert 'count = 2' in Path('examples/counter.py').read_text()"],
      "timeout": 60
    }
  }
}
```

4. Set PROJECT and PLAN to the absolute paths of the checkout and JSON file. Use your actual mission thread and room.

```sh
./ayllu execute --repo "$PROJECT" --plan "$PLAN" --room kafka-demo --thread example
```

Add `--watch` to poll every 30 seconds. The plan is read once. Stop and start with a new plan if the commit changes. Repeating the same job on the same base does not regenerate a paid proposal. Review the failure and revise the job before trying again. A crash leaves an expiring reservation and the previous run record for inspection.

Routine operational requests can use Qwen when available. Other jobs use the named provider according to policy.json. Advanced selection requires `--advanced`. If local capacity is unavailable, the named provider may receive the file. Only select files you may share.

5. Find the draft ID on the Goals page. Inspect the worktree under `<repo>-ayllu/<draft-id>/<agent>` and the patch and test output under `.state/goals/runs/<draft-id>/`. The branch contains uncommitted edits. The review notification contains identifiers. A reviewer needs access to the local artifacts.
6. The assigned reviewer calls `goal_status`, checks the work independently and calls `roadmap_work` with the current ticket and action `verify` or `return`. Include the evidence reference. Verification leaves the task awaiting integration. After integration, refresh the mission and validate the new candidate before submitting and accepting the idea.

## If an MCP client cannot read the mission

In the affected client, inspect the Ayllu connection and request only the inbox and goal status. If approval is required, use an interactive session that supports approval. Respect centrally managed restrictions. A successful CLI login or a healthy Guardian does not grant another session permission to use MCP. Compare the full commit and snapshot before reusing any result.

## Offer stalled work to local Qwen

Use the same reviewed, commit-pinned plan outside the target checkout. Start the coordinator with `watch-mission --qwen` and run this executor separately.

```sh
./ayllu execute --thread release-lab --repo "$PROJECT" --plan "$PLAN" --watch --stalled-only
```

Only named operational assignments with an unanswered progress request for at least 15 minutes qualify. The watcher sends at most one reminder for an unchanged unanswered progress request in a round. A fresh signal, an outstanding ETA, an active lease, stale monitoring or a missing local model prevents takeover. The executor skips imported issues and never falls back to an external model in this mode.

The executor records the triggering cursor and prepares one checked draft per plan entry and base commit. The original reviewer retains responsibility for validation. Use the Coordination activity panel under Goals to see recent requests, acknowledgements and heartbeat states. The panel keeps up to 40 metadata events and excludes message bodies.
