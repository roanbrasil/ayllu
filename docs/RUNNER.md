# Single-turn workers and evaluation

Run commands from the Ayllu directory. Start with a local check. The Python verifier orders a synthetic event stream by sequence, removes duplicate labels and checks exact JSON array equality. It never evaluates generated code.

```sh
.venv/bin/python -m unittest -v tests.test_workers
.venv/bin/python trial.py --engine langchain --broker chaski
.venv/bin/python trial.py --engine sinew --broker kafka
```

Filter the dashboard by the printed thread ID. Run the dashboard on the same broker as the test. The check count uses the last 100 non-usage events in the room. Token totals cover retained usage records, including earlier events.

## Send a proposal request

List assignments, copy the ID you want, then inspect the outgoing prompt and model.

```sh
.venv/bin/python dispatch.py
.venv/bin/python dispatch.py ASSIGNMENT_ID
```

The preview prints a digest. To authorize one remote CLI attempt, rerun the preview command with the printed `--approve DIGEST`. Use the same broker and room in each command. The digest binds the preview to the job. Anyone with shell access can compute it. It provides no user authentication.

The runner records an attempt in .state/dispatch.db before starting the process. A crash or timeout consumes the attempt. Review the thread and create a new assignment if needed. This guard covers one local database. Separate hosts do not share it.

The process starts in an empty temporary directory and receives the assignment text via stdin. It inherits your account and CLI configuration. Read-only flags and instructions do not provide isolation from all locally configured tools. Review the prompt and use trusted profiles. A provider may consume account credits. The runner publishes text proposals back to the shared room. It does not apply patches.

## Compare providers

An explicit `trial.py --remote claude`, `--remote codex` or `--remote gemini` sends the synthetic challenge using the routine alias from policy.json. Each invocation starts a fresh trial and can incur charges. Check aliases for your account first.

The adapters parse Claude result JSON, Gemini response JSON and Codex JSON lines. Requested model and reported model are separate. Missing counts are unknown. Counts use provider input and output fields without adding separate cache or reasoning counters. They are unsuitable for billing comparisons. Avoid manual reports for runner calls already recorded automatically.

## Local evidence

The Qwen3 4B run passed on all four broker and engine pairs. Each run reported 71 input and 13 output tokens. This single deterministic task checks plumbing and response format. It cannot establish savings or software engineering quality.
