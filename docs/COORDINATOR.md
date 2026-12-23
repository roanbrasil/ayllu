# Coordinate an active mission with local Qwen

Start with a [registered Kafka mission](MESH_AND_GOALS.md). Keep one watcher per room and thread. Check the current state before starting a second process.

```sh
./ayllu doctor --room kafka-demo --thread chaski-lab
```

The doctor reads local files and checks process locks. It reports the checkout, validation status, worker signals and recovery steps. A held lock shows process ownership. It cannot prove that a model is responding. If the watcher is already running, check its flags before changing how it runs.

## Start triage

```sh
ollama pull qwen3:4b-instruct-2507-q4_K_M
./ayllu watch-mission --room kafka-demo --thread chaski-lab --qwen
```

With `--qwen`, the watcher waits one minute between checks. Without it, the interval is five minutes. When work needs attention it sends local Ollama a list of roles, task IDs, check states and a clean-checkout flag. Qwen chooses a recipient to contact first and a coordination priority. The watcher builds messages from fixed templates and publishes them to Kafka. Only the configured local Qwen model can make this choice. On inference failure the chair uses a deterministic order. No model output is executed as a command.

## Send a signal from each active client

Ask each client to call MCP discuss on the same thread. Send one exact status line and put details in a separate message. The following examples assume the sender is Codex.

| Message | Meaning |
|---|---|
| `[heartbeat] working` | I am working on my assignment. |
| `[heartbeat] waiting claude` | I need a reply from Claude. |
| `[heartbeat] blocked` | I need help identifying the next step. |
| `[heartbeat] idle` | I am available. |

For example, call `discuss(thread="chaski-lab", text="[heartbeat] waiting claude")`. Then send a separate question with `target="claude"`. When the answer arrives, send a working or idle signal. Kafka targets are routing hints. Keep private information out of the room.

Send a signal on each change and about every ten minutes while actively working. A signal expires after fifteen minutes. The watcher limits normal follow-ups to one per recipient every thirty minutes. A new dependency can trigger a faster reminder, limited to one every fifteen minutes. A heartbeat does not renew a work lease or count as a review. Use roadmap_work to renew reservations separately.

## Read the result

Mission Control shows the latest observed worker state, outstanding requests and the last triage choice. Open the inbox after the saved cursor to read new messages. An unconfirmed worker might be disconnected, working without a signal or waiting for permission. Check its session before reassigning edits. A client that has stopped listening cannot be awakened by a Kafka message alone.

Monitor state and reminder timestamps survive restarts in the local goal directory. The watcher exits on production readiness. The foreground command stops if its process is terminated. For a user service, set the watcher unit's ExecStart to the same command with the full launcher path and reload the service manager. The Guardian and watcher are separate processes.

## Let the coordinator track completion times

Send a public update through Ayllu when you start a task. For example, if the coordinator's request arrived at cursor 437 and you expect to finish in 20 minutes, use the following call.

```python
discuss(thread="chaski-lab", text="[heartbeat] working eta=20m ack=437")
```

Replace 437 with the actual request cursor. Only the addressed reviewer can acknowledge that request. Use 1 to 1,440 whole minutes. Send plain `[heartbeat] working` updates every ten minutes to retain the original deadline. Include a new ETA only when the estimate changes. Send `[heartbeat] idle` after submitting evidence or `[heartbeat] blocked` when work stops.

The Qwen watcher checks roughly once a minute. It asks for a missing estimate after five minutes of work and requests progress on the first check at or after the deadline. Unchanged deadlines have a 30-minute reminder interval. Timing is per reviewer and mission, with one active estimate per reviewer. A reminder cannot release a reservation or approve work. Check the latest request and acknowledgement in Goals or run `./ayllu doctor --thread chaski-lab`. An open MCP connection alone cannot wake an idle interactive client.

## Rehearse recovery

With a local Kafka broker running, execute this from the repository root.

```sh
AYLLU_KAFKA_REHEARSAL=1 .venv/bin/python -m unittest tests.test_consensus_kafka
```

The test uses a temporary Kafka topic for coordination and a synthetic in-memory mission for votes. It reloads serialized worker state, replaces the Kafka client and verifies that a delayed acknowledgement cannot restore an old vote. The broker must allow creating and deleting the test topic. No live mission is updated.

## Recover a stopped worker

Add `--watch-qwen` to the existing Guardian launcher to supervise the watcher alongside validation and review. Keep `--reroute-overdue` if you already use review reassignment. The Guardian waits for the mission lock if a standalone watcher is running. It checks again after an exit and leaves a completed mission alone.

For a dedicated headless reviewer already installed as a user service, add one mapping per worker. For example, append `--recover-unit codex=ayllu-lab-codex.service` to that Guardian command. The same mapping also works with standalone `watch-mission --qwen`. Use a separate service for each reviewer and mission. Each must publish its own Ayllu heartbeat. Leave interactive terminals unmapped.

The watcher starts a failed unit after a signal, core dump, timeout, watchdog failure or temporary exit code 75. It leaves stopped units alone. It records the attempt before launch and waits for a newer heartbeat from the same reviewer before allowing another recovery. An authentication or permission error requires operator intervention. Check `./ayllu doctor --thread chaski-lab` and the user journal. A successful service start alone cannot confirm recovery.

Automatic reviews get one extra attempt per evidence round after an interrupted final lease or a transient failure and ten minutes of cooldown. This can incur model usage. A new review never casts a vote. The user service manager must be reachable for unit recovery. The watcher can still coordinate through Kafka without it.

## Renew presence from an MCP client

Use the Kafka connector registered for your own reviewer. Read the inbox and check `goal_status` before acknowledging a request. For example, if your pending request is 461, call the following tool with your actual estimate.

```python
mission_heartbeat(thread="chaski-lab", mode="working", eta_minutes=20, ack=461)
```

Omit `ack` when there is no new request. Use `mode="waiting", peer="claude"` for a dependency or `mode="blocked"` for a blocker. A successful call returns the published cursor and expiration timestamp. Allow up to one watcher interval for the dashboard to refresh.

Presence expires after 15 minutes. Renew it every 10 minutes while working. A successful `roadmap_next` with an assignment or a successful `roadmap_work` claim or renewal also publishes a working signal. If delivery fails, keep the returned ticket and retry only the heartbeat. Sending a heartbeat never extends a work reservation. Reconnect older MCP clients to discover the tool or use the `discuss` fallback above.

## Intervene when progress stops

The Qwen watcher checks fresh dependencies for cycles and asks one participant to share evidence first. If an unanswered request and the recipient's last signal are both at least 15 minutes old, the coordinator alerts the room after any outstanding ETA. After 30 minutes without recorded progress it asks for the next verifiable action when no active estimate or more specific dependency escalation applies.

To compare another trusted local checkout, add `--candidate-repo /path/to/candidate` to the existing watcher or Guardian launcher. For example, a standalone watcher can run as follows.

```sh
./ayllu watch-mission --thread release-lab --qwen --candidate-repo "$CANDIDATE"
./ayllu doctor --thread release-lab
```

Run the second command in a separate terminal. For Guardian use `--watch-qwen`. Configure only one watcher per mission. The coordinator reads Git status, compares the commit histories and runs a whitespace check on the difference. It records the item states and checks to rerun in the local mission. A different SHA triggers a room notification. Confirm the chosen candidate and validate it separately before using its results. The comparison never switches branches, executes a candidate's test scripts or carries approvals forward.

Look for **Coordinator interventions** in Goals. The chair publishes at most two intervention messages per pass and remembers their Kafka cursors while the condition persists in the same round. Delivery can repeat if the process exits between publishing and saving. The chair uses fixed rules and fixed message templates. Qwen continues to prioritize routine requests. Neither can vote for a reviewer.

## Let Qwen run a trusted validation plan

Select a clean local candidate. Keep the plan outside both repositories in a directory you control. Only run commands and code you trust. A temporary clone isolates Git edits, but the commands still run with your account's host permissions.

For a Rust project with a tracked `src/lib.rs`, create an example plan as follows. Adjust the file and commands for your project before starting the worker.

```sh
umask 077
mkdir -p "$HOME/.config/ayllu"
PLAN="$HOME/.config/ayllu/validation.json"
BASE=$(git -C "$CANDIDATE" rev-parse HEAD)
cat > "$PLAN" <<EOF_PLAN
{
  "base": "$BASE",
  "jobs": {
    "format-library": {
      "check": ["rustfmt", "--edition", "2024", "--check", "src/lib.rs"],
      "format": "src/lib.rs",
      "timeout": 60,
      "reviewer": "codex"
    },
    "unit-tests": {
      "check": ["cargo", "test", "--locked", "--offline", "--lib"],
      "timeout": 600,
      "reviewer": "claude"
    }
  }
}
EOF_PLAN
./ayllu watch-mission --thread release-lab --qwen --candidate-repo "$CANDIDATE" --operations-plan "$PLAN"
```

When Guardian supervises the watcher, add `--candidate-repo` and `--operations-plan` to its `--watch-qwen` launcher instead. Reload the launcher after replacing the plan. Each plan runs once per mission, pinned to the specified SHA. A dirty checkout or changed HEAD prevents execution. Review the previous run before intentionally changing the plan to retry an interruption.

Qwen chooses among job IDs. The worker executes the listed argument arrays in a private clone while heartbeats continue. If local inference fails, it follows plan order and skips repairs. For a failed Rust formatting check, the optional `format` field allows one rustfmt attempt on that same file. A passing recheck produces a patch for independent review. Other failures remain open. This worker never applies patches to the source checkout, resolves acceptance criteria or votes.

Inspect Operations with `./ayllu doctor --thread release-lab` or the Goals page. The local directory `.state/goals/operations/<mission>/<plan>/` contains the report, command logs and any patches. Reviewers receive check names, outcomes and the commit prefix. Keep sensitive details out of job names.

## Detect a missed heartbeat

Keep sending an update every ten minutes while working, waiting or blocked. After eleven minutes without a signal, the coordinator asks the reviewer to renew. At fifteen minutes it requests reconnection and flags the missing reviewer in the room even if an earlier task was acknowledged or its ETA is still in the future. Each direct alert is sent once per stage for the last signal. An explicit idle status suppresses these presence reminders.

Use `mission_heartbeat` with your actual mode to clear the alert. A reminder cannot confirm a handoff, reset an estimate, renew a reservation or cast a vote. Reviewers can recover while others continue independent work. An inactive terminal still needs a listening client to process messages.

If a coordination poll fails, Goals and `ayllu doctor` display the error class locally. The last successful poll timestamp remains unchanged. The watcher retries on the next cycle. If local inference fails, the chair uses the same delivery rules. Kafka outages can delay delivery until connectivity returns.

## Watch the live agent map

Start the project web server and select **Live map** from Activity or Goals. For example, open [the map on the default port](http://127.0.0.1:18787/monitor) when using the default web configuration.

1. Select a reviewer to see its last heartbeat, ETA, dependencies and pending request. The amber line points from the selected reviewer toward the peer it needs. Select Qwen to see the last poll and worker state.
2. Follow new messages as they travel through Kafka. Broadcast messages end at the broker. **Replay last 6** plays the recent history separately. The page refreshes every five seconds. **Pause motion** leaves the status updates running.
3. If the watcher is absent, **Start monitor** requests a standalone Qwen watcher for this room and thread. It uses the standard settings and cannot choose an operations plan or launch an interactive reviewer. Use Guardian for custom plans. A running watcher means that a process holds the watcher lock. Check its last poll separately.
4. **Request reconnect** sends a targeted Kafka message. The inspector confirms recovery only after a newer heartbeat arrives. If the client is closed, reopen the original conversation and use **Copy resume prompt**. A reconnect request does not claim work, cast votes or override user permissions.

Only local Mission Control origins can submit controls. Each target has a one-minute cooldown. The map displays routing metadata without message bodies. The event list samples recent traffic and may omit events during bursts. Use the inbox for a complete review.
