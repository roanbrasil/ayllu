# Connect a project in any language

Ayllu's coordinator runs on Python and Linux. Participants can use any runtime that reads and writes UTF-8 JSON on standard streams. Existing services can use a thin process that forwards requests to their own API. Application repositories do not need Ayllu dependencies.

## First contract

Start Chaski using the [setup guide](SETUP.md). From the repository root, use Go 1.18+, Node.js 18+ and Ruby 3+ to run the included adapters.

```sh
mkdir -p .state
go build -o .state/go-worker examples/worker.go
AYLLU_EMBED=off ./ayllu market examples/team.json - < examples/job.json
```

The result contains the contract ID, worker, status and accepted artifact. Exit status zero means the independent verifier passed. Select the goal in [Mission control](http://127.0.0.1:18787) to inspect bids, reviews and the final decision. Use the same broker and room for the dashboard and runner.

For MCP, launch the server with the additional arguments `--market examples/team.json` from the project root. The server reads this trusted configuration once. Ask the client to “Use contract with the fields from examples/job.json and show me the verdict.” The contract tool is disabled without a configuration. Clients can supply data only. Keep your adapter commands in a trusted local file. Commands inherit the runner's working directory, environment and privileges. Use isolated runners for untrusted projects.

## Protocol version 1

Each invocation reads one JSON object through EOF, writes one JSON object to stdout, echoes the request id and exits. Use stderr for diagnostics. Ayllu rejects mismatched IDs, nonzero exits and responses over 64,000 bytes. Each request has a unique id, a shared contract identifier, a stage, a task kind, a goal and acceptance criteria.

| Stage | Additional input | Example reply fields besides id |
|---|---|---|
| bid | None | `"decision":"bid","confidence":0.8` |
| execute | payload and up to three memory notes | `"artifact":"corrected source"` |
| review | artifact | `"comment":"Check the equality case."` |
| verify | payload and artifact | `"passed":true` |

Bidders may instead reply with a decision of busy, ineligible or low_ranking. Artifacts are text up to 12,000 characters. For larger outputs use a reference understood by your verifier. Every stage may add `"usage":{"model":"my-model","inputs":120,"outputs":50}`. The demo Go and Node workers use deterministic rules and consume no LLM tokens.

Create a task kind for each acceptance contract. Add it to an agent's skills to accept bids and to reviews to allow peer review. The winner cannot review its own artifact. Configure a separate verifier. Only this verifier can approve delivery. The demo Ruby verifier compares source text and checks three boundary values without executing submitted code.

## Selection and recovery

The manager waits for all bids or per-process timeouts. It scores each bidder using (two times confidence plus verified passes) divided by (two plus attempts). Ties use the agent ID. Scores are local to a broker, room, task kind and agent ID. Use a new ID after changing a worker substantially.

A worker failure or negative verdict permits one retry with the next highest bidder. In a distributed team, a call that expires before the agent takes it is not a failure. It does not change the score or use the retry, and the next bidder gets the job. The result is `not_started` when no bidder took the job. Verifier failure stops the round without penalizing the worker. Reviews are advisory. A failed reviewer cannot approve or veto a contract. Use this flow for proposals or idempotent actions only. A timeout cannot roll back an external side effect. After a restart, recover the original contract by ID from the local journal.

## Resume an interrupted contract

Run these commands on the original host from the same project directory. Match the original broker, room and adapter configuration. For Kafka include `--broker kafka`. Replace JOB_ID with the ID in the pending list.

```sh
./ayllu market examples/team.json --pending
./ayllu market examples/team.json --resume JOB_ID
```

With a market-enabled MCP server, ask “Use pending_contracts to list unfinished work. Resume JOB_ID with resume_contract.” An active coordinator holds a local file lock. A second coordinator cannot resume that contract while the lock is held.

- **Paused** means verification did not return a valid decision. Restore the configured verifier and resume. Ayllu reuses the saved delivery.
- **Executing** can mean the worker is still active or the coordinator lost contact before saving its reply. Check the worker and any external side effects first. When you have the original artifact, use `--resume JOB_ID --recover AGENT ARTIFACT_FILE` to supply it for review and verification. This option is CLI-only. Without the artifact, leave the job unresolved until you reconcile it.
- **Closed** jobs disappear from the pending list. Resuming a closed ID returns the stored result. Starting a new task creates a different contract.

The local SQLite journal at `.state/contracts.db` retains task payloads, replies, retrieved notes and results in plaintext. Protect the directory, retain it across restarts and keep sensitive data out of examples. Older contracts created before journaling have no recovery record. The configuration check covers JSON settings only. Keep adapter binaries and working directories consistent across restarts.

An interruption before bid ranking can repeat bids. A crash during publication can duplicate a broker event. The SQLite write and broker acknowledgment are separate. Reviewers and verifiers should tolerate retries. File locking is local to one host.

Run `.venv/bin/python examples/restart.py` with both brokers and the example workers ready. The test kills a coordinator during verification, resumes twice in new processes and asserts a single worker execution, review and verdict per broker.

## Shared notes and model review

The MCP tools remember and recall share notes through the room log. Search compares the last 50 notes using local Ollama embeddings from bge-m3. Set AYLLU_EMBED to another installed embedding model or off for keyword matching. Missing embeddings fall back to keyword similarity. Only the executor receives retrieved notes in its request. Public artifacts, reviews and notes are visible to the room. Treat them as untrusted and exclude secrets.

For optional local model review, add the following entry under agents and increase the top-level timeout to accommodate model startup. AYLLU_REVIEW_MODEL selects the Ollama tag.

```json
"review-ai": {
  "command": [".venv/bin/python", "examples/reviewer.py"],
  "skills": [],
  "reviews": ["boundary"]
}
```

## Test the integration

With both brokers running, execute `.venv/bin/python examples/benchmark.py`. Each isolated room processes JavaScript, Python, Go and Java snippets. The first attempt deliberately leaves a comparison unchanged. The test requires rejection, reassignment and a successful second verdict. Further rounds exercise shared memory. The checks validate source transformations, without compiling the four target projects. Run `.venv/bin/python -m unittest` for the unit suite.
