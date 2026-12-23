# Local collaboration lab

Start the brokers and the MCP server using the [setup guide](../README.md). Restart existing MCP clients to discover the new tools. Install the second model with `ollama pull qwen2.5-coder:7b` or set AYLLU_PEER to another local tag. AYLLU_MODEL selects the first model.

## Discuss a design

Ask your client to “Use Ayllu debate to compare two strategies for detecting duplicate events. Keep the disagreements visible.” The first two calls see only the goal. The second model critiques the first proposal, then the first model summarizes both proposals and the critique. Four calls are metered. Inspect the returned thread in the dashboard. A summary has no authority to change the score or approve a patch.

## Decide whether the participants agree

Call the MCP debate tool with `consensus=true` for six local calls. Each model writes an independent draft, reviews its peer and submits a revised proposal. Both see the same revisions before voting. A unanimous vote selects one revision. A split vote, an abstention, an invalid answer or an interrupted participant leaves the decision at `needs_review`. Even unanimous decisions have `verified=false`. Check the proposed test before acting.

Run the same discussion from the repository root with a running broker.

```sh
.venv/bin/python debate.py "How should a worker handle a duplicate delivery?" --room design
```

To use two or three external clients, explicitly append `--remote codex claude gemini`. Each participant makes three calls using its routine model. These calls send the goal and discussion to the selected providers and can incur charges. The MCP tool stays local. The CLI prints a report with participant labels, drafts, revisions and votes. Exit code 0 indicates agreement. Review the thread in Activity for token counts and failures. No branch changes or approvals follow a vote.

## Compare candidates

Run this from the Ayllu directory in Bash. Each invocation uses a fresh trial ID. A rejected answer returns status 1. Check the broker log for failure details.

```bash
for i in 1 2 3; do
  .venv/bin/python trial.py --kind patch
  .venv/bin/python trial.py --kind patch --peer
done
.venv/bin/python trial.py --kind patch --auto --budget 150
```

The equivalent prompts after collecting evidence are “Use Ayllu recommend for kind patch with budget 150” and “Use Ayllu benchmark for kind patch with budget 150.” Only benchmark launches a model. It chooses among local models. Recommendation may include explicitly tested remote routine aliases. Their scores refer to the requested route, which may resolve to different provider models over time.

The three fixtures have separate records.

| Kind | Acceptance check |
|---|---|
| order | Exact JSON array after ascending sort and deduplication |
| reverse | Same check with descending sequence numbers |
| patch | Replace subtraction with addition in a Python function. Match the expected syntax tree without executing model output |

Repeated fixtures measure consistency on one input. They cannot establish the best model for an unfamiliar coding problem. The general coordinate tool still follows the configured tier policy.

## How a decision works

Every attempt is recorded once in .state/evidence.db for its broker, room, runtime, fixture, agent and model. Only the trial runner writes these records. Replayed messages and model claims cannot improve a score. The dashboard summarizes recent broker events separately, so its counts may include older checks that predate the database.

Candidates qualify after three attempts and at least one pass. Rank by (passes + 1) / (attempts + 2), then prefer fewer tokens per pass. This second metric includes failed attempts. With a budget, exclude candidates with missing counts or an estimate above the limit. A previous average cannot guarantee a ceiling on the next response. Without a budget and with no qualified candidate, try the first under-sampled model. Run explicit peer trials to explore alternatives. There is no automatic exploration after qualification.

## Isolate concurrent work

```bash
.venv/bin/python workspace.py docs-review codex claude --repo /path/to/repo
```

Each member gets a branch and a checkout outside the source tree, starting at the same committed HEAD. Open each client in its assigned path. Uncommitted files stay in the original checkout. Save the printed base commit, then check for overlaps.

```bash
.venv/bin/python workspace.py docs-review codex claude --repo /path/to/repo --check BASE_COMMIT
```

An empty object means no shared changed paths. Exit status 1 indicates overlapping paths. The check includes commits, staged and unstaged changes, deletions and non-ignored untracked files. It cannot detect incompatible interfaces in different files. Review and merge manually. Git worktrees share repository metadata and do not sandbox running processes. If creation stops partway through, inspect git worktree list before retrying.

## Ask agents to edit isolated branches

Use this for small changes to existing files in a trusted Git repository. Start with a local model. From the Ayllu directory, create a scratch repository and give the local agent one change.

```sh
demo=$(mktemp -d)
git init -q "$demo/calculator"
printf 'def total(x, y):\n    return x - y\n' > "$demo/calculator/math_demo.py"
git -C "$demo/calculator" add math_demo.py
git -C "$demo/calculator" commit -qm "Add calculator fixture"
cat > "$demo/jobs.json" <<'JSON'
{
  "local": {
    "file": "math_demo.py",
    "goal": "Change return x - y to return x + y"
  }
}
JSON
.venv/bin/python engineering.py addition "$demo/jobs.json" --repo "$demo/calculator"
git -C "$demo/calculator-ayllu/addition/local" diff
git -C "$demo/calculator" status --short
```

Expect the operator to change in the first checkout and a clean status in the original. The CLI leaves edits unstaged on branch ayllu/addition/local. Review the diff and run your own tests before committing. Use a new task slug to retry and keep the earlier attempt for comparison.

For parallel work, add entries keyed by codex, claude or gemini. Give each agent a distinct tracked file relative to the repository root. Each configured CLI receives the entire assigned file from the committed HEAD and the goal. Remote providers may charge for those requests. The local path uses Ollama and LangGraph, which saves prompts and responses in .state/graph.db.

Each model proposes a single exact replacement. Ayllu checks that the old text occurs once, parses Python and JSON changes, runs git diff --check, and checks file ownership. Files must be regular UTF-8 text files of at most 32,000 bytes. These checks cannot establish behavioral correctness. A failed check returns exit code 1 and leaves the worktrees available for inspection. A failed agent does not cancel successful peers. The report includes provider usage when available. This command runs locally and does not submit a cluster plan or merge any branch.
