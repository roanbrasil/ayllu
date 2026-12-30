# Named reviews and recovery

On a Kafka mission, use `goal_status` to read the current revision. Claim a feature with `roadmap_next`, then renew the ticket with `roadmap_work` before its 20-minute lease expires. Send a real `mission_heartbeat` every ten minutes during work. After a claim or renewal, Ayllu pings the MCP client every five minutes. A successful ping and Kafka publication can extend the same active ticket until 15 minutes after the later of the ETA or one hour after the last explicit report. The ETA stays fixed so Qwen can follow up on delays. A ping confirms connectivity only. It cannot approve work, recover an expired ticket or restore an interactive terminal.

When the candidate is clean and monitored, Codex can call `roadmap_work` with the following arguments. Replace the placeholders with the values from this mission.

```json
{
  "thread": "chaski-lab",
  "item": "idea-example",
  "revision": "<full revision>",
  "ticket": "<claim ticket>",
  "action": "submit",
  "evidence": "<tested commit, command and observed result>",
  "reviewers": ["claude", "gemini"]
}
```

Choose one reviewer for a single check or two for independent checks. The sender stays available until both receipts arrive. Each named peer reads the ticket from goal_status, calls roadmap_work with action `acknowledge`, then independently runs checks and sends `accept` or `return` with evidence. Omit reviewers after submission. One return reopens work. Every named reviewer must accept before the feature closes. Release votes remain separate. A snapshot change invalidates the ticket.

Open the Live Map and select a reviewer to see pending receipts and reviews. The Kafka goal_update event carries the item and target names. Evidence stays in the local store. Qwen prioritizes requests. The watcher alerts the submitter after 15 minutes without receipt or review. Keep the existing reviewer requirement when a peer disconnects.

## Recover a disconnected client

Restart the MCP clients and Guardian after upgrading. Add these options to the existing Guardian launch command for the local kafka-demo profile.

```sh
--watch-qwen --reconnect-client codex --reconnect-client gemini --reconnect-client claude
```

For a single recovery pass while the watcher is running, use the following command.

```sh
./ayllu reconnect --thread chaski-lab --client gemini --once
```

The supervisor reserves up to three check-ins per expired signal for transient failures, retrying after three and six minutes. It skips stale watcher data, known reviewer errors, idle peers and completed missions. After five minutes of continuous blockage or an expired signal, a bounded CLI session reviews the evidence for its role and names the missing check and owner. The monitor shows recovery reviews separately from the interactive worker. A review cannot clear a blocker or cast a vote. It cannot restore the previous terminal's working memory. Confirm a new heartbeat in the map before relying on presence. If no signal arrives within three minutes, inspect the client's login and MCP permissions. For Gemini the session requests access to inbox, goal_status and discuss only. Never grant blanket tool access to resolve a failed check-in.

## Short conversations

Call `channel_send(thread="chaski-lab", recipients=["claude","gemini"], text="Candidate 8 ready?", request=True)`. One Kafka event asks both peers. Each answers the sender with `channel_send(thread="chaski-lab", recipients=["codex"], text="Hold. Awaiting C1.", reply_to=123)`. Replace 123 with the question cursor.

Use one line and up to 40 words. Lead with the answer. Include an evidence reference or the next owner only when useful. Both questions and answers share this limit. The default chat envelope is 1 KiB. Set AYLLU_CHAT_KIB to change it within AYLLU_MESSAGE_KIB (default 8 KiB, maximum 1024 KiB).

Call `channel_read` with both names for a pair or all three for multicast. Save the returned after value per conversation, including empty pages. These are filters on one shared topic. All room readers can see the traffic. Keep private findings elsewhere.

Qwen can prioritize unanswered questions after ten minutes. The watcher tracks up to 128 open questions and removes each recipient separately when they respond. Replies never count as votes or heartbeats. Use `goal_status(compact=True)` with next_offset for large missions. Restart existing MCP and watcher processes to load these changes.

## Find the next owner

Run `./ayllu goal next --thread chaski-lab` or add `--format json`. Compare the monitored commit, proposed candidate and operations SHA before acting. The Live Map shows the same warnings under the coordinator. Each reviewer can select their name for assigned actions.

Resolve findings with evidence from the shared snapshot. Submit roadmap tickets for independent acceptance. Then each reviewer uses goal_review with action recommend. Each recommendation changes the round, so refresh goal_status before every recommendation and vote. Once all three independent recommendations exist and no blockers remain, each reviewer decides whether to approve the same round. Generated recommendations never satisfy this requirement.

## Follow a mission in the browser

- Open **Activity** and select a conversation. **Edit description & roles** saves a short purpose and a role label for each participant in the local room. This changes display text only. Open **Event details** to read the original message.
- In **Live map**, select an agent to see who needs a response. Moving bars mean working, a clock means waiting, and the scanning circle means the watcher is polling. Select Qwen for the last recorded routing decision and its source. The watcher can use a fallback when the model is unavailable.
- In **Goals**, use **New shared goal** to register an outcome and one measurable requirement per line. Use a new conversation ID to preserve an existing goal. Start the web server and Guardian with that thread to monitor it.
- To populate **Configure operational checks**, start the web server with the same trusted `--candidate-repo` and `--operations-plan` as Guardian. Select the checks and save a separate plan. Apply the displayed options the next time you launch Guardian. Refresh the approved catalog when the candidate changes. Saving never runs commands or transfers approvals.
- Enable **Check MCP connection** by passing `--reconnect-client gemini` to the web server for the kafka-demo profile. The same option accepts codex or claude. An expired client can run one bounded check. Wait three minutes before a manual retry. A successful probe verifies the connection only. Resume the original interactive client to keep working.

The theme switch applies to all three pages in the same browser. Pause motion on the map to keep receiving updates without animations.

## Pin an operations run

For missions with a trusted operations plan, first stop the watcher and finish outstanding assignments. Check that the monitored repository and candidate checkout are clean at the same commit. Keep the plan outside both repositories, writable only by its owner. Its `base` must be the full commit ID.

```sh
./ayllu goal pin --thread chaski-lab --room kafka-demo \
  --commit "$(git -C "$PROJECT" rev-parse HEAD)" \
  --candidate-repo "$CANDIDATE" --operations-plan "$PLAN"
```

Restart the Guardian with the same candidate and plan. Pinning creates a new run and clears previous recommendations and approvals. Prior operations reports remain in the local mission file under `previous_runs`. The command never switches a branch. A different checkout, modified plan or dirty candidate blocks approval. Correct the inputs and pin again. Older operations reports without a run ID require a fresh run. Missions without operations checks can continue without pinning.

Read `candidate_issue` and `assistance` in MCP `goal_status`. The monitor shows the operator warning and the current follow-up owner. A follow-up asks for help without transferring a lease. Circular waits trigger assistance immediately. A request with no answer or handoff without a receipt triggers assistance after 15 minutes. The coordinator asks one available reviewer, waits 15 minutes, then tries one alternate before escalating to the operator. If nobody is available it escalates immediately. A ping or lease renewal alone does not count as progress.

### Isolate a mission from development branches

For missions with an operations plan, stop the Guardian and watcher before changing the validation checkout. Use the full SHA agreed by reviewers. The example takes the current committed revision of a registered project. Uncommitted edits stay in the development checkout.

```sh
SHA=$(git -C "$PROJECT" rev-parse HEAD)
CANDIDATE=$(./ayllu goal isolate --thread chaski-lab --commit "$SHA")
./ayllu guardian --thread chaski-lab --repo "$PROJECT" --plan "$CHECKS" \
  --watch-qwen --candidate-repo "$CANDIDATE" --operations-plan "$PLAN"
```

Keep both trusted plans outside the repositories. Set the operations plan base to the selected SHA. Guardian resolves the original project to the detached checkout and runs the validation loop there. After the first cycle, bind the check definitions in another terminal.

```sh
./ayllu goal pin --thread chaski-lab --commit "$SHA" \
  --candidate-repo "$CANDIDATE" --operations-plan "$PLAN"
```

The monitor labels the independent development HEAD. A branch switch there leaves the mission untouched. Selecting the same clean checkout again returns its path and preserves votes. Selecting another commit archives the prior run and requires fresh checks and a new pin. Old clones remain on disk for inspection. Each clone consumes storage for a full local copy. Restart the web server with the selected candidate and plan if it was already running.

## Closing a mission

Upgrade all writers first. On a fresh mission, before claims, resolutions or votes, run the following from the trusted operator account. Repeat --maintainer for each private criterion. Enabling closure starts a new review round.

```sh
./ayllu goal closure --thread pilot --maintainer C1
./ayllu goal next --thread pilot
```

Use MCP `closure_status` or Mission Control to see the next action. Agents claim criteria and findings with `roadmap_next`, submit evidence with `roadmap_work` and name independent reviewers. A reviewer acknowledges the handoff and accepts or returns the submission. The implementer and the finding author cannot accept it. A changed validation snapshot invalidates prior closure evidence.

For C1, complete the private review outside the broker. Record only its non-sensitive receipt ID using the current full commit and round from goal status.

```sh
./ayllu goal signoff --thread pilot --item C1 --commit "$SHA" --round "$ROUND" --reference "$RECEIPT"
```

The local command trusts the operator account. It cannot authenticate a maintainer independently. Restrict shell and state access accordingly.

| Stage | Required action |
|---|---|
| validation_blocked | Restore live checks on a clean, matching candidate. |
| work_pending | Close every remaining item with evidence. |
| ready_for_review | Collect independent recommendations from all three reviewers. |
| ready_for_approval | Collect all three votes in the current round. |
| production_ready | All mission gates passed. Deployment remains separate. |

The coordinator sends compact notices when the stage, counts or short commit changes. Item counts measure progress. Every mandatory gate must pass, even at 100% closure. This policy adapts the [Google SRE launch checklist approach](https://sre.google/sre-book/reliable-product-launches/) to Ayllu.

## Guardian validation assignments

With branch recovery enabled, add `--assignment-plan /private/assignments.json` to Guardian. Store this operator-owned file outside both repositories, with mode 0600. Use the active manifest's full commit and operations plan digest. For example, replace the two placeholders below.

```json
{
  "base": "<manifest.commit>",
  "plan": "<manifest.plan>",
  "items": {
    "C2": {"owner": "codex", "check": "task-lifecycle", "reviewer": "claude"}
  }
}
```

After validation passes, a single local worker can claim an untouched peer item and repeat the named approved check in a temporary clone. It records the log digest and requests independent review. The local identity identifies automation. A passing check alone cannot close an item. Failed checks release the lease. Inspect the run before manually reclaiming failed work. A changed SHA or operations digest requires a refreshed assignment file and Guardian restart.

The clone isolates Git changes only. Checks run with the operator's OS permissions. Use trusted code and plans in a restricted environment. The reconnect client remains read-only. The assignment file cannot supply arbitrary commands or grant approval rights.

## Evidence deadlines and automatic peer review

Set a mission token budget with enough remaining capacity for a reservation before enabling progress. Start Guardian in branch mode with `--progress-plan /private/progress.json`. This delegates named evidence reviews to the configured model CLIs and sends open peer task descriptions to local Qwen for planning. Use only descriptions appropriate for the configured providers. Maintainer items are excluded. Use a private, operator-owned file outside both checkouts. Restart Guardian with a refreshed file on a new commit or operations plan.

```json
{
  "base": "<full commit>",
  "plan": "<operations digest>",
  "items": {
    "C2": {
      "task": "<digest of the exact criterion text>",
      "checks": ["task-lifecycle"],
      "tests": ["an_agent_can_refuse_a_task"]
    }
  }
}
```

Use the Python helper `ayllu_core.coordination.goals.digest` on the criterion string. List every required test for the actual criterion. The example shows the format for a refusal-only requirement. Only use automatic item acceptance where the named tests establish the whole criterion. Logs must contain passing Rust test names. Reviewers receive test names and task text, so detailed behavioral or performance review may require further evidence. Never use model suggestions as executable commands.

Qwen groups related work by check. The local executor reuses successful results from the current validation run. Unmapped items receive a request for an evidence plan and remain open. Existing draft reviews and multiple-reviewer requirements stay intact. Heartbeats and renewals do not reset the 20-minute progress window. A reminder is due after 15 minutes. For longer work, call `roadmap_work` with `checkpoint` and new, inspectable evidence, either `commit:<full sha>` from the mission repository or `file:<name> under .state/checkpoints/<ticket>/`. Each distinct checkpoint restarts the window, up to 12 per claim and four hours total. Use a new nonempty regular artifact up to 16 MiB, or a descendant commit with a changed tree. It must be newer than the claim. Ayllu checks that it exists, not that it is good. Reviewers still judge the result.

At expiry the next coordinator pass hands the work to the eligible peer with the fewest open tasks, or replaces a single stalled reviewer. Each peer receives a task at most once. After that the item waits for the operator, with no further messages or model calls until someone claims it or its evidence or candidate run changes. Monitor shows the time to reassignment and the ETA that the working agent declared, or unknown.

The first model call uses the standard tier. A failed call or inconclusive review can escalate after five minutes to the advanced tier when `AYLLU_ADVANCED=1` is set, under the existing token budget. The same role and model cannot repeat an identical request after an inconclusive result. If a client reports missing login, a blocked sandbox or a missing program, Ayllu stops calling it for an hour, keeps the task's attempts and asks the operator to restore access. Run Guardian outside another agent's sandbox, because that sandbox can hide the login or make the client's own directory read-only. Each item permits at most six automatic worker attempts per candidate run, including access errors. Qwen can retry a failed planning batch twice. Token reservations limit admission, but actual usage can exceed the forecast. Production votes and maintainer sign-off always remain separate.

## Check account logins before Guardian starts

For a team using Claude and Codex account logins, run the following as the user who runs Guardian, in the same environment as the service.

```sh
.venv/bin/python -m ayllu_core.cli.subscriptions
```

Add `--account-logins` to the Guardian command in the service launcher to repeat this check at startup. The process removes inherited API keys and provider overrides listed in `ayllu_core/cli/subscriptions.py` before starting workers. It calls only the two local login status commands. An unavailable CLI, timeout, unrecognized output or API key login stops startup without printing provider output. The parent shell remains unchanged.

This checks Claude and Codex login methods at startup. It does not certify Google authentication, provider billing settings, overage charges, future logins or file permissions. A CLI can report a valid login and still lack permission to create its working files. Keep the service PATH explicit. Keep any previous coordinator stopped before starting another for the same mission.

## Balance reviews and pause an exhausted provider

Omit `reviewers` on MCP submission to request one independent reviewer. The router excludes the worker and finding author, prefers reachable peers and balances outstanding work. Ties use optional mission review_profiles (skills by item kind and numeric cost), previous approvals of the same kind and a stable item hash. These are scheduling hints. An automated handoff can move once after 15 minutes without a live reviewer. The progress watchdog can also move a stalled review. A replacement must acknowledge the ticket. Two requested approvals still require both reviewers.

### Use Spark 1 for local coordination

The example assumes a trusted SSH alias spark-1 with a verified host key, noninteractive login, Ollama on remote loopback and qwen3:30b-a3b installed. The host receives mission prompts. Use a machine authorized for the repository. Run from the repository root.

```bash
ssh -o BatchMode=yes -o StrictHostKeyChecking=yes spark-1 ollama list
install -Dm644 examples/spark/ayllu-spark.service ~/.config/systemd/user/ayllu-spark.service
install -Dm644 examples/spark/spark.conf ~/.config/systemd/user/ayllu-guardian.service.d/spark.conf
systemctl --user daemon-reload
systemctl --user start ayllu-spark
curl --fail --retry 4 --retry-connrefused http://127.0.0.1:21434/api/tags
OLLAMA_HOST=http://127.0.0.1:21434 .venv/bin/python examples/spark/probe.py qwen3:30b-a3b
systemctl --user restart ayllu-guardian
```

The probe prints synthetic cases with expected and actual verdicts, generated token counts and elapsed seconds. Check the output before restarting. SSH reconnects after failures. The profile sets AYLLU_PAUSED_AGENTS=gemini for the Guardian, including its Antigravity worker. Set the same environment variable on separate MCP servers and restart them for matching routing. Explicit assignments may wait when no independent replacement exists. Local Qwen assists with planning and summaries. It cannot sign for Gemini. Private sign-off and final unanimous approval remain required.

When credits return, remove the AYLLU_PAUSED_AGENTS line from the installed spark.conf and reload and restart the Guardian. To revert the entire profile remove that drop-in, reload, restart the Guardian and stop ayllu-spark.

## Replace an unavailable final juror

A provider pause affects scheduling. Changing voting authority requires an explicit operator decision. Upgrade and restart every mission writer first, including MCP servers and the Guardian. Older processes assume the default panel. Inspect the current round and confirm that an independent local client is available before replacing a member.

```bash
./ayllu goal jury --thread chaski-lab
./ayllu goal jury --thread chaski-lab --round ROUND_FROM_OUTPUT \
  --replace gemini --with local --model qwen3:30b-a3b \
  --reason "Weekly provider quota exhausted"
./ayllu goal next --thread chaski-lab
```

Configure the dedicated local review client to launch this MCP server.

```bash
./ayllu mcp local --broker kafka --room kafka-demo --juror-model qwen3:30b-a3b
```

The model label is operator-configured and must match the seat. It provides no remote attestation. The command starts a tool server only. A separate client running that model must inspect the evidence and submit its own recommendation and vote through goal_review. Automated summaries have no voting authority. Keep the review session independent of execution.

Rotation archives prior recommendations and votes in local mission state. The audit records both panels, model labels, reason, time, revision and rounds. The operator command omits archived ballot bodies from its output. All three current jurors must recommend again and approve the same round. Existing task evidence, validation requirements and private sign-off remain in force. Returning Gemini requires a fresh round too. Use the latest round with `--replace local --with gemini --reason "Quota restored"` and omit the model argument.

### Preauthorize a single substitution

The Guardian can evaluate one local replacement after each successful coordination cycle. This feature starts disabled. It requires a Guardian with Qwen monitoring and a separate MCP client configured with the matching `--juror-model`. Use the latest round from `goal jury` to arm the policy.

```bash
./ayllu goal jury-policy --thread chaski-lab --round ROUND_FROM_OUTPUT \
  --replace gemini --model qwen3:30b-a3b --after-minutes 60 \
  --reason "Weekly quota interruption"
./ayllu goal jury --thread chaski-lab
```

The delay defaults to 60 minutes and accepts 15 to 10080 minutes. The Guardian starts timing when it observes a configured provider pause, an active client access block or a previously observed heartbeat that expired while both other jurors remain reachable. For heartbeat loss the delay starts after the heartbeat TTL. A recovery or a change of cause resets the timer. No inference is needed for this decision.

The standby client reads the latest round from goal_status and calls `jury_standby` with thread, epoch and ready set to true every five minutes while able to review. Set ready to false to withdraw. Readiness expires after ten minutes or when the round changes. The lease is a client declaration. Ollama availability alone cannot prove a reviewer is listening.

| Policy state | Meaning |
|---|---|
| armed | Monitoring for a qualifying interruption |
| waiting | Delay in progress |
| candidate_unavailable | Validation worker, checkout or pinned run needs attention |
| manual_decision | Existing ballots or unresolved rejection prevent automatic replacement |
| waiting_for_standby | The local client needs a current lease and must be unpaused |

A successful manual or automatic rotation consumes the policy. The current panel stays in place when the original provider recovers. This prevents repeated ballot resets. Inspect the audit with `goal jury`. To cancel a pending authorization use the current round.

```bash
./ayllu goal jury-policy --thread chaski-lab --round ROUND_FROM_OUTPUT \
  --disable --reason "Provider restored"
```

### Run a dedicated Ollama juror

Use a separate process for the local seat. The coordinator and this juror can share a model and therefore share failure modes. The juror starts each inference with a fresh prompt, receives no peer ballots and cannot call tools through its response. Its scope is the recorded evidence. It does not rerun tests or attest to the identity of a model behind an endpoint.

With the Spark tunnel running, a mission budget configured and a policy armed or a local seat assigned, inspect the connection from the repository root.

```bash
./ayllu local-juror --thread chaski-lab --model qwen3:30b-a3b \
  --host http://127.0.0.1:21434 --once
./ayllu goal jury --thread chaski-lab
```

Inspection makes no inference or vote. An unassigned client exits the single check before contacting Ollama. The default Kafka room is kafka-demo. Use the same KAFKA_BOOTSTRAP environment as the Guardian. The MCP server runs as a child over stdio. The local goal file is authoritative and Kafka carries usage and mission notifications.

**Voting authority.** Adding `--participate` authorizes real recommendations and votes for the local seat. The following service includes that flag. Install it only when an independent session with this model should participate. Use the matching thread as the instance name.

```bash
install -Dm644 examples/spark/ayllu-local-juror@.service ~/.config/systemd/user/ayllu-local-juror@.service
systemctl --user daemon-reload
systemctl --user enable --now ayllu-local-juror@chaski-lab
journalctl --user -u ayllu-local-juror@chaski-lab -n 15 --no-pager
```

The process checks every minute. An installed model and available token reservation capacity are necessary for standby. The ten-minute lease expires after the process stops. Once seated, the juror waits for clean validation and resolved items. It must produce a new decision for the approval phase after all independent recommendations arrive. A wrong commit, incomplete list of checks or items, truncated response or model refusal withholds endorsement. The operator can inspect the last turn through `goal jury`. A hold suppresses repeat calls on unchanged evidence in the same phase. Evidence packets above 12,000 JSON bytes require scope reduction. Private sign-off references stay out of the packet.

Actual usage is settled even for stale responses. If the model connection drops before counts return, inspect the pending reservation with `goal budget` and reconcile measured usage before retrying. The service restarts on process failure. To stop it, run `systemctl --user disable --now ayllu-local-juror@chaski-lab`. Stopping the service does not change the seated jury.

### Provider failover during managed progress

The Guardian records provider failures per mission and CLI identity. Antigravity uses the Gemini seat. Failed CLI diagnostics and structured error envelopes are classified locally. Successful answers mentioning quota errors do not change provider health. The mission records the category and next eligible attempt time without retaining the raw diagnostic.

| Signal | Initial wait |
|---|---|
| Quota or credits exhausted | 1 hour |
| Request rate limit | 5 minutes |
| Service unavailable | 2 minutes |
| Authentication required, local policy block or missing CLI | 1 hour |

Repeated quota, rate or availability failures double the wait up to 24 hours. These are local retry intervals. The provider may reset credits later. The next eligible work request tests recovery without a separate billable probe. A valid response clears the cooldown. Unknown token counts still require reconciliation.

With managed progress enabled, a failed planning call can hand off unclaimed work. A single unacknowledged review assigned by the scheduler can move to an eligible peer. The transfer keeps the original evidence and ticket. Automatic selection excludes the owner, finding author, executor, previously attempted reviewers and unavailable peers. The replacement acts under its own identity on a subsequent cycle. Explicitly named reviewers, dual reviews and accepted work remain protected. When no replacement is available the item waits under the existing call cap. A successful heartbeat alone does not restore access.

Check Mission Control or `./ayllu doctor --thread chaski-lab` for the error category and retry delay. Restore login or permissions for access errors. A provider cooldown can inform an armed jury policy. It does not authorize a vote, waive private sign-off or change the final panel by itself.

## Agent supervision

Use `./ayllu doctor --thread chaski-lab` or open `/monitor` to inspect the
validator, local juror and active assignments. A heartbeat confirms connectivity.
The assignment clock starts at claim and advances on verified checkpoints.
Check the last proof age before reassigning a stalled task.

When following a branch, add `--follow-branch main --watch-qwen` to the
Guardian configuration and optionally specify an existing approved user unit
with `--recover-unit codex=ayllu-lab-codex.service`. Recovery targets only
configured services after transient failures. A missing heartbeat alone does
not launch an interactive CLI. Resolve missing units, authentication and policy
blocks separately. Paused providers stay paused.

A validator that stops completing polls gets the sum of the trusted check
timeouts (180 seconds per unspecified timeout) plus 300 seconds. Repeated
failures delay restarts from 30 seconds up to 15 minutes. After interruption,
only matching expired local verification tickets without checkpoints are
eligible for a single retry. Inspect remaining blocked tickets manually.

To supervise a participating local juror, install or update the user service
from `examples/spark/ayllu-local-juror@.service` and reload the user manager.
Its 240-second watchdog receives a signal after a completed MCP cycle.
A second participant for the same mission exits with code 73 without restarting.

## Adaptive routing for Guardian progress plans

Set the following in the Guardian environment after configuring a mission token
budget and a trusted progress plan. Use exact installed tags from a trusted
local Ollama server or a loopback tunnel to the Spark.

```sh
export AYLLU_ADAPTIVE_ROUTING=1
export OLLAMA_HOST=http://127.0.0.1:21434
export AYLLU_QWEN_SMALL=qwen3:4b-instruct-2507-q4_K_M
export AYLLU_QWEN_LARGE=qwen3:30b-a3b
```

For uncached coverage planning the router checks /api/tags. Five or more items
or keywords such as failover and security favor the large model. Smaller queues
and budget warnings favor the small model. AYLLU_MODEL is the fallback, so set
it to a small installed model if resource limits matter. Missing inventory
uses the bounded rules fallback. Installed tags do not guarantee free GPU memory.

For individual gaps the first simple planning call uses the owner's routine tier.
Independent evidence review starts at standard. Only retries with AYLLU_ADVANCED=1
and no budget warning can escalate. Antigravity retains its pinned model.
The monitor shows the requested model and reason. This heuristic does not
estimate token savings or change jury membership. Unset AYLLU_ADAPTIVE_ROUTING
to restore fixed routing on subsequent calls. Existing coverage stays cached.

## Learn from local coverage plans

Set `AYLLU_MODEL_INTELLIGENCE=1` alongside `AYLLU_ADAPTIVE_ROUTING=1`
in the Guardian environment. Leave it unset for complexity-based routing.
Open Assignment progress and escalation in the monitor to inspect the last
planner call. The mission plan JSON exposes the pre-call statistics under
`planner.stats` and the most recent measurement under `planner`.

The last 96 observations stay in mission state, without prompts or responses.
Model tags are split by inventory digest when available. Use immutable tags
when your endpoint omits digests. Routine and complex batches rank separately.
Each labeled call scores the fraction of task descriptions with matching
trusted contracts whose proposed check sets match exactly. Unlabeled tasks
are excluded. This measures check selection only. Reviewers and production
votes remain independent.

Once labels exist, ordinary planning calls sample less-used eligible models.
After three labeled calls per available model, rank by mean exact-match rate,
then response availability, then lower mean tokens and elapsed milliseconds.
This minimum is a heuristic. Different batches can differ in difficulty.
Two consecutive failures pause that model for five minutes across both
classes. A budget warning bypasses sampling and ranking. Inventory checks,
token reservations and the existing retry limits still apply. No additional
model calls are scheduled for learning.

## Reuse equivalent coverage plans

For a trusted Guardian environment with adaptive routing and a private progress
plan, configure a permission scope that identifies the effective access policy.

```sh
export AYLLU_ADAPTIVE_ROUTING=1
export AYLLU_SEMANTIC_PLANS=1
export AYLLU_PERMISSION_SCOPE=chaski-readonly-v1
```

Change the scope whenever grants or tenant boundaries change. The Guardian
does not discover permissions automatically. Unset AYLLU_SEMANTIC_PLANS to
disable reuse. A missing scope or model digest disables cross-request hits.

Equivalence here means identical acceptance contracts. For example, “check
recovery” and “verify restart behavior” can reuse a mapping if each description
has its own trusted task digest and both require the same checks and named
tests. Text similarity alone grants nothing. Each new batch must match the
prior batch's owners, checks and tests, project, mission, commit, check plan,
permission scope, complexity class and planner model version. Every item must
be peer-eligible. A response with missing or extra checks cannot seed the cache.

The mission retains up to 64 fingerprints with timestamps and token counts.
They expire for lookup after one hour. Existing in-run coverage is separate.
A hit reconstructs check names from the current contract. No test results,
review decisions or votes are reused. Actual execution and evidence checks
remain required. The monitor and plan_reuse report batch hits and estimated
tokens avoided based on the original planner call. These estimates never
credit the token budget or add model performance samples.

## Poll mission changes with less context

Use the Kafka MCP tool `goal_delta` for recurring status checks. Keep the
current page and cursor together per installation, room, agent, thread and
offset. Start with `goal_delta(thread="pilot", offset=0)`. Follow each
page's next_offset until null. On subsequent polls pass that page's cursor.

1. If reset is true, discard that page and initialize it from set.
2. Replace each top-level field present in set. Merge the separate items
   patch by ID, replacing whole entries and deleting null entries. A removal
   means the item left this page. It may have moved to another page.
3. Save the returned cursor after applying the update. A response with only
   cursor and reset=false means the projected state is unchanged.
4. Revisit all pages when paging changes. Discard pages beyond the new end.
   Omit cursor whenever the client no longer holds the corresponding page.

A new candidate, validation run, revision, jury or voting round resets the
page. Each MCP server keeps up to 256 recent page fingerprints in memory.
Unknown cursors, eviction and server restarts recover with a fresh page.
Routine heartbeat timestamps are omitted. Peer expiry and missed estimates
still appear. Use inbox_delta with its own broker cursor for messages.

The details fingerprint signals changes including evidence and votes. Fetch
goal_status for the actual records before deciding, claiming or voting.
A delta is a current snapshot difference and cannot reconstruct intermediate
events. An unchanged poll grants no approval and does not renew a lease.

## Inspect managed token usage

Open **Monitor → Token intelligence** on a mission with a configured token
budget. The same settled total appears by agent, requested model and item.
Do not add those columns together. A fallback can execute a different model
from the one reserved. Pending reservations remain separate from spending.

Guardian review calls and single-item planning calls carry the task ID.
For an external MCP turn, use
`reserve_tokens(thread="pilot", model="my-model", item="C2")` and settle
the returned reservation with measured counts via `report_tokens`. Only
start on a reserved response. Omit item for shared turns. Earlier records,
multi-item calls and untagged work stay in Shared / unattributed.

Review retries are a subset of spending worth inspecting. They can be
necessary after incomplete evidence. Unconfirmed reservations indicate
missing measurements. Estimated plan reuse savings never credit the budget.

With three or more completed peer items with positive attributed usage, the
monitor estimates additional work using their mean tokens per item. It
subtracts each open item's recorded usage from that mean, floored at zero,
and compares the sum to the available balance after reservations. Pending
work can make this comparison conservative. Task sizes can differ, and future
shared calls, maintainer actions and final votes are outside the estimate.
This indicator cannot authorize a model call or change a mission budget.

## Guardian cost control

Set `AYLLU_COST_CONTROL=1` in the Guardian environment for a mission with a
configured token budget. Enable `AYLLU_ADAPTIVE_ROUTING=1` and configure
AYLLU_QWEN_SMALL to prefer the smaller installed local planner under pressure.
Unset AYLLU_COST_CONTROL to restore the previous policy on subsequent cycles.

| Mode | Trigger | Guardian behavior |
| --- | --- | --- |
| Normal | Funded without pressure | Use trusted task-to-check mappings directly. Skip model selection for one recipient or one operation. |
| Conserve | Budget warning, denied reservation or projected shortfall | Order reminders and checks deterministically, defer optional format repairs, avoid advanced review escalation and send missing evidence requests directly to owners. |
| Protect | Less than two base reservations left | Also defer unmapped coverage planning. Reconsider deferred plans when funding recovers. |

Each mode includes the preceding rules. The existing admission check still
applies to every managed model call. Required reviews can wait for funding.
These rules neither reserve capacity for final votes nor change the jury.
The ordered checks still execute. No planner output is proof of completion.

Monitor → Token intelligence shows the last recorded mode, cumulative skipped
decisions and last reason. These counts describe routing decisions and do not
estimate tokens saved. A gap notice is deduplicated for the same owner, run,
task and evidence. A manual budget increase can restore optional work on the
next cycle. External interactive sessions retain their own spending policies.

## Recover an unavailable MCP client

Use the existing Guardian reconnect allowlist in the kafka-demo room. The
client check-in remains a bounded read-only review. It cannot claim work,
vote, change the jury or renew another session's heartbeat.

| Signal | Recovery behavior |
| --- | --- |
| MCP check-in timeout or unavailable provider/model | Wait at least 120 seconds before a provider retry. |
| Rate limit | Wait at least 300 seconds. |
| Exhausted quota | Wait at least one hour. Actual provider resets may take longer. |
| Missing executable, rejected permissions or failed authentication | Restore the affected client environment. The same signal does not automatically trigger another login attempt. |
| Operator pause | Both automatic and manual MCP launches stay blocked until the pause is removed. |

Transient provider delays double on consecutive failures up to 24 hours.
The independent reconnect limit remains three automatic attempts per stale
signal. Both timers must allow the attempt. An expired transient error can
permit a probe even when the old error still appears in the mission. A
configured failed user service still needs a fresh heartbeat to rearm.

Mission Control shows the error class and cooldown. Raw provider diagnostics
stay out of mission history. A successful CLI exit alone cannot clear the
provider error. The recovery message must match the current attempt's
reference, role, thread and time window, and the mission and round must still
match. This reference correlates messages. It does not authenticate a sender.
Check worker presence and evidence separately before accepting any work.

## Run an approved operational edit with Guardian

Add `--implementation-plan ~/.config/ayllu/implementation.json` to an existing
Guardian invocation with `--follow-branch main`, `--watch-qwen` and a trusted
operations plan. Configure a mission token budget and an available local Qwen
through loopback Ollama first. Keep the implementation plan outside both
checkouts, owned by the operator with mode 0600. Replace the example SHA with
the exact validated commit. The idea ID, goal and owner must match the roadmap.

```json
{
  "base": "0123456789abcdef0123456789abcdef01234567",
  "jobs": {
    "idea-doc-count": {
      "owner": "codex",
      "goal": "Update documentation example to use count = 2",
      "file": "docs/sample.py",
      "check": ["python3", "-I", "-c", "from pathlib import Path; assert Path('docs/sample.py').read_text().strip() == 'count = 2'"],
      "timeout": 30
    }
  }
}
```

The check runs with the Guardian user's permissions in a separate worktree.
Git isolates changes but provides no OS sandbox. Use a trusted check that
reads generated content as data, or invoke an isolated test runner. Keep
credentials and private files out of the target. The model receives the
approved goal and contents of one tracked text file up to 32 KB.

Guardian schedules one eligible draft at a time after candidate checks pass.
A local model proposes a short plan and a single replacement in one metered
call. Missing local capacity leaves work queued. There is no remote fallback.
The original checkout remains untouched. A failed attempt leaves diagnostics
for inspection. An identical job on the same commit is attempted only once.
Inspect the existing draft before changing the plan or selecting a new base.

The named owner receives a review request. Inspect
`.state/goals/runs/<task>/change.patch` and `check.log` on the Guardian host.
Compare the patch with draft_base and draft_digest from goal_status. Use
roadmap_work with the current revision, ticket, evidence and verify or return.
Verification rechecks the patch digest. Integration, candidate validation
and final votes remain separate. A verified draft alone cannot close an item.

## Integrate reviewed drafts into a private candidate

Add `--integrate-reviewed` to the Guardian invocation that already uses
`--implementation-plan` and `--follow-branch`. The Guardian user needs a Git
commit identity. Only enable this for trusted repositories and commands.
Check processes inherit the Guardian's host permissions. Use an isolated test
runner for untrusted code.

One implementation plan defines one batch. Every listed job must have an
independently verified local draft on the same pinned commit. The Guardian
waits for other active work and ballots. It checks the patch digests and
combines the batch in a temporary clone. For subsequent edits to one file,
Git attempts a three-way merge against the reviewed base. A duplicate patch
or unresolved overlap stops promotion. The monitor lists affected items and
the reviewer of the incoming patch leads reconciliation. Each affected item
gets one targeted notification per batch. Compare the local drafts, agree on
a revised implementation plan and independently review replacement drafts.
The Guardian never chooses a winning side. A successful batch must pass all
item checks and the operations suite together without modifying the tree.

For a single automatic retry, add `--retry-overlap` to the Guardian command
with `--integrate-reviewed` and a trusted `--implementation-plan`. This is
off by default. Only an overlap qualifies. Duplicate patches and failed
initial applications still need inspection. The local model receives up to
4096 bytes of prior peer diffs as data and edits the original file on the
pinned base. The retry consumes the mission token budget.

The Guardian archives the incoming approval locally and allows one retry
per base, item and job definition, even across restarts. The peer draft
remains reviewed. A changed replacement must pass its own check and receive
a fresh independent review before combined testing. A failed or unchanged
retry requires operator inspection. A second overlap on the same job needs
a revised plan. Restarting the Guardian does not restore the allowance.

**Monitor → Assignment progress and escalation** shows batch status, patch
count and commit. Inspect local logs under
`.state/goals/integrations/<id>/`. Numbered logs follow implementation jobs
then operations jobs in plan order. Conflict, altered artifacts, failed
checks, stale results and interrupted runs leave the original candidate in
place. Inspect the batch before authorizing a revised plan. Restarting alone
does not retry the identical batch.

On success the Guardian selects a clean private checkout, starts a fresh
round and runs normal validation again. Previous approvals and test results
cannot authorize this commit. The current jury receives new review requests
after validation. Plans pinned to another SHA must be renewed for further
automated work.

The source branch stays unchanged. The private checkout has no origin remote.
Use the mission's project path and integration commit to inspect or fetch the
candidate locally. For example, from the development repository run
`git fetch --no-tags /absolute/path/to/private/checkout HEAD` and
`git diff HEAD FETCH_HEAD`. Publishing or merging remains a separate decision.
If the source branch advances independently, branch tracking waits until
that branch contains the private commit. Preserve the private checkout.

### Diagnose a failed integration check

Add `--diagnose-regressions` alongside `--integrate-reviewed` only for
repeatable checks with isolated dependencies. A temporary Git clone isolates
files. Commands can still affect external services. The option defaults off.

The Guardian replays the first failing check on the combined commit, then
on the base for an operations check or the required draft for an item check.
If the control passes, it adds each remaining patch separately to that
control. Up to six such comparisons run, each in a fresh clone. Larger sets
stop after the controls. Each of the eight possible extra commands gets
the shorter of 60 seconds and its original timeout.

The monitor shows the zero-based check number and affected owners.
A targeted review request means the failure reproduced under those
conditions. A combination-only result does not identify a minimal failing
subset. Base failures, inconsistent replays and inconclusive probes require
inspection without assigning blame. No probe promotes a candidate or
requests model inference. Inspect local `probe-*.log` files in the batch
directory. Numbered probes follow sorted item IDs excluding the required
draft. A revised plan and independent review remain necessary.

### Repair one isolated regression

Add `--repair-regressions` to a Guardian already using
`--diagnose-regressions --integrate-reviewed` and a funded implementation
plan. A repair requires exactly one individually failing patch, a passing
base and a reproduced operations failure. The local model receives the
failed check name and up to 4096 bytes of its prior patch. Check commands
and logs stay out of the prompt. The original job, allowed file, owner
and base remain fixed. Overlap and regression repair share one extra
attempt per job and base. Any replacement needs a fresh peer review and
all integration checks. Baseline failures and ambiguous results stay blocked.

### Plan evidence work

A progress contract can declare dependencies and estimated minutes.
For example, keep the existing task digest and add two optional fields
to the entry for C3.

```json
{
  "task": "<existing task digest>",
  "checks": ["unit", "integration"],
  "tests": ["test_resume", "test_duplicate"],
  "after": ["C2"],
  "minutes": 15
}
```

The progress scheduler validates prerequisite IDs and rejects cycles.
C3 waits for C2 to have a recorded resolution. Each check collects
evidence independently. The monitor lists observed checks, missing test
counts and the independent review step. All required tests and the task
digest must match before review. A maintainer prerequisite still requires
its private sign-off. Tasks without dependencies can be planned in parallel.
The critical path sums declared minutes along the longest remaining chain,
assuming one minute per unspecified item. It excludes queue and resource
contention. This graph governs progress planning and evidence review.
Separately authorized implementation and scoped execution plans keep
their own scheduling rules.

When a coverage proposal stalls through the handoff deadline, the next
planner requests a minimal reproduction and failing assertion. The
per-run call cap remains in force. During provider failover, available
peers with a matching skill for the item kind take priority. The router
considers workload among matches and falls back to available peers if no
skill matches. The history records the choice. A handoff never transfers a
vote or changes jury membership.

### Reuse independently verified coverage

Set `AYLLU_VERIFIED_MEMORY=1` and a nonempty `AYLLU_PERMISSION_SCOPE` in the
Guardian environment. Use a distinct scope for each access boundary. Ollama
on loopback must have the embedding model selected by `AYLLU_EMBED`
(default `bge-m3`). Keep this option off when task descriptions cannot be
sent to a local embedding service. Embedding work is outside the generation
token meter. The planner considers at most one embedding batch per cycle.

After a successful independent evidence review, the mission retains a
reference to the source item, its resolution digest and its coverage shape.
At most 32 references are retained. Reuse requires a current resolution,
identical check and test sets, the same project, mission, commit, validation
run, permission scope and embedding model name, and cosine similarity of at
least 0.92. References expire after an hour. An unavailable embedding service
falls back to ordinary planning. The destination still requires fresh
evidence and independent approval. No model reply, patch or vote is reused.

With `AYLLU_COST_CONTROL=1`, direct contract coverage takes precedence.
Identical descriptions still requiring a planner share one prompt entry.
The monitor compares serialized description bytes before and after
deduplication. This is a context measurement. Actual generation usage
remains in the mission budget. Use `AYLLU_ADAPTIVE_ROUTING=1` for the
existing task complexity and pressure controls. The report counts successful
embedding queries, hits and subsequent independent acceptances. Pending hits
can still receive a verdict later.

### Pin mandatory operations checks

Run this once after validating a pinned operations plan. Replace all four
example job names with distinct checks in that plan.

```bash
./ayllu goal gates --thread chaski-lab \
  --quality unit --performance bench --compatibility sdk --security access
./ayllu goal report --thread chaski-lab --format json
```

Changing the policy clears recommendations and votes. Repeating identical
settings preserves them. Reconfigure after changing the candidate or plan.
Missing, stale or failed required checks block approval. A check name only
identifies an operator-selected job. Review the command and its thresholds
before pinning it. Existing private maintainer sign-off remains mandatory.

A rejection opens a blocking item. The chair requests independent review
and checks again during Guardian distribution after 15 minutes. It asks at
most two distinct peers per objection and candidate run, then escalates to
the operator. An unavailable pool can trigger earlier escalation. A timeout
cannot close dissent. A different reviewer must explicitly resolve the item
with a reason and the jury must review and vote again.

The report includes the decision, mission ID, candidate, round, operation
results, pending IDs, dissent, review and resolution digests. Recompute
`snapshot_digest` with the Ayllu `digest` function on the JSON object after
removing that field. This supports comparison of snapshots without exposing
private reasoning. It does not authenticate the file or authorize deployment.
Missions without a configured quality policy retain their existing rules.

### Rehearse a mission offline

Run `./ayllu simulate` to test the coordination rules before enabling
automation. See the [mission simulator guide](MISSION_SIMULATOR.md) for
failure scenarios, JSON replay and a local HTML timeline.

## Protect capacity for reviews (#127)

The mission owner can reserve part of an existing token limit for unfinished
work. For a demo with a 100,000 token ceiling and 4,096 tokens per new route,
protect up to 30 percent from optional calls.

```sh
./ayllu goal budget --thread demo --limit 100000 --reserve 4096 --review-percent 30
./ayllu goal budget --thread demo
```

Use the mission's actual authorized limit. Setting it again preserves spend
and pending holds. Omitting the percentage preserves the current policy.
It starts disabled. To disable it again, repeat the limit with
`--review-percent 0`. No model can raise the limit through this setting.

On each admission, the local ledger estimates one review for each unresolved
peer item and one recommendation for each current juror still due. It uses
the larger of the configured reservation and the largest measured review,
or the corresponding juror's peak for recommendations. Current in-flight
reviews and recommendations already funded by a reservation are excluded
from demand. Unconfirmed or earlier-round holds still debit the balance
without satisfying current demand. Private sign-off is never counted as
model work.

The protected amount is the smallest of estimated demand, remaining tokens
and the configured percentage of the total limit. With two open items,
three outstanding recommendations and no prior peaks or pending calls,
20,480 tokens are protected. After both items close, 12,288 remain protected.
Inspect `allocation.optional_remaining` for the amount available to summaries,
coordination, triage and operations commentary. These phases receive
`review_capacity` when the protected share prevents admission. The Guardian
can skip a denied summary or recommendation and try the next eligible
reviewer in the same automatic turn. Each candidate is tried at most once.

This rule controls optional spending. Implementation, client calls and
reviews still share the full remaining balance. Actual usage can exceed a
forecast. The protection is neither a provider-side cap nor a guarantee of
completion. It does not change quorum, votes or permissions.

See the [ranked engineering backlog](PRIORITIES.md) for follow-up work.

## Reviewer identity and model records (#130)

Use one stable operator label for all aliases of the same reviewer.
For example, add `--reviewer-id reviewer-17` to each relevant MCP server
launch. The option accepts 1–96 ASCII letters, digits, periods, underscores,
hyphens and @ signs. Case is ignored. Use a pseudonym. A digest is recorded
and the raw label is not needed in mission messages. When omitted, the
reviewer role supplies the label, including for existing records.

Two sessions in the same role still have one vote. Two seats with the same
configured label cannot make separate recommendations. Approval requires
the recommending identity. A replacement recommendation clears previous
votes. Restored conflicts hold release until separate reviewers provide
fresh recommendations. Labels depend on a trusted operator. They cannot
detect undisclosed aliases or prove who operates a remote endpoint.

The MCP goal_review tool accepts optional requested_model and reported_model
fields. Supply the second only when the client knows the model used.
Each new recommendation or vote carries a lineage record. Client reports
are labeled separately from managed provider usage. Missing model identity
stays unknown. Multiple model usage entries identify observed models without
attributing the entire decision to any single model. Generated summaries
and recommendations still cannot stand in for independent approval.

Open /monitor to see check counts, independent reviews, current seats and
protected tokens alongside the candidate, votes, next blocker and spend.
Expand the offline section to inspect the synthetic [jury comparison](EVALUATION_LAB.md#shared-errors-and-reviewer-selection-130).
A new web server process is needed to load the updated endpoints.

## Review holds and jury changes (#132)

An automatic submission with no eligible peer keeps its ticket and evidence
under `no_independent_reviewer`. Check `./ayllu goal next --thread chaski-lab`.
The chair retries on each successful coordination pulse. Acceptance stays
blocked until an eligible peer returns and acknowledges the assignment.
The oldest eligible submission gets the next review slot per recipient.
A newer submission cannot overtake it. Cooldowns, unanswered questions,
provider outages and budget limits can still delay that slot.

New successful pinned runs record hashes of their check logs. A mission
transaction detects a missing or changed log and requires a fresh run.
Changes to recorded task evidence also invalidate the deliberation.
Older reports need a fresh run for file coverage. A snapshot alone cannot
detect changes on disk.

Preview a replacement with the round from the first command.

```sh
./ayllu goal jury --thread chaski-lab
./ayllu goal jury --thread chaski-lab --round "$round" --replace gemini \
  --with local --model qwen3:30b-a3b --reason "Quota exhausted" --preview
```

Inspect the seats, discarded decisions, outstanding checks and projected
round. An authorized operator can repeat the same command without
`--preview`. A stale round is rejected. The new jury must submit three
fresh recommendations and three approvals. Private sign-off stays separate.

## Healthy heartbeat and missing receipt (#134)

Open Mission Control at `/monitor` and select a reviewer. The last confirmed
request is the cursor of the coordination message acknowledged by that
reviewer. A new request starts a 15-minute timer. Replacing the request in
the same round preserves the timer until the reviewer confirms the latest
cursor. Heartbeats and session refreshes only update presence.

When presence is fresh and the timer expires, the monitor shows the
reviewer, pending request and seconds overdue. The Guardian uses its
bounded assistance workflow. Only the recipient can confirm the request.
Read the inbox, check the latest handoff in `goal_status`, then send
`mission_heartbeat` with the actual mode and the request cursor as `ack`.
This receipt leaves task ownership, evidence and jury votes unchanged.

Inspect `supervisor.inboxes` in `/monitor/state` for the per-reviewer
snapshot. The indicator measures coordination receipts. It cannot tell
whether someone read a message but forgot to confirm it. Unrelated room
traffic does not count as work awaiting confirmation.

## Confirm MCP work access after reconnect (#136)

Open Mission Control, select the agent and inspect **MCP work access**.
The bounded check-in can read the mission and publish a recovery note.
Its permissions stay restricted. A heartbeat, inbox read, note or successful
process exit leaves access limited. Provider cooldowns remain independent.

The coordinator records the required capability when reserving the probe.
A pending work or review handoff pins the item for this check. Without
a specific handoff, the next qualifying roadmap action can serve as proof.

| Scope | Successful MCP action |
| --- | --- |
| Work | New claim via `roadmap_next` or `roadmap_work`, verified checkpoint or submission |
| Review | Independent acceptance, return or draft verification via `roadmap_work` |

Use the ordinary task workflow. Never create a dummy task, approve work
or send a verdict solely to clear this indicator. Resuming a ticket,
acknowledging a handoff and renewing a lease leave the indicator limited.
A failed action produces no receipt. The mission stores the proof action,
item, time and source round without copying evidence text into recovery state.

The indicator describes the role in this mission. Different clients using
the same role can supply the proof. It does not attest to a particular
process or grant additional permissions. A changed revision, run or jury
round makes a previous receipt stale. A successful acceptance that rotates
the ballot records the resulting round in the same transaction.

## Provider reset windows (#138)

Select an agent in Mission Control to see **Provider reset** in the
browser's local time and **Next eligible attempt** as a relative delay.
The coordinator checks eligibility on its next normal poll. A deadline
does not imply that a provider restored access or that a task is ready.

On quota or rate-limit failures Ayllu reads explicit metadata from the
first 64 KiB of the diagnostic. Supported examples include Unix seconds
in `resets_at`, milliseconds in `X-RateLimit-Reset`, an ISO timestamp with
a UTC offset in `resetTime`, and seconds in `Retry-After` or `retryDelay`.
When hints disagree, the latest valid future time within 31 days wins.
Ambiguous local dates, expired values, and unsupported formats fall back
to exponential backoff capped at 24 hours. The mission records the
deadline and failure class without retaining the diagnostic text.

The first eligible progress review, goal worker or reconnect attempt
reserves a five-minute probe window for that role in this mission.
A worker crash lets the window expire. Existing retry limits, budgets,
pauses and authorization checks still apply. A read-only reconnect does
not confirm work access. Separate missions have independent windows.

Run the weekly clock fixture without contacting a provider.

```sh
python -m unittest tests.test_progress.Progress.test_weekly_reset_probe
```

## Share a recovery window across missions (#140)

For two rooms that use the same provider account on one installation,
set the same non-secret label in both Guardian environments and their
workers. Include Mission Control so it can display the same deadline.

```sh
export AYLLU_PROBE_ACCOUNT_CODEX=engineering
export AYLLU_PROBE_ACCOUNT_CLAUDE=engineering
export AYLLU_PROBE_ACCOUNT_GEMINI=research
```

Configure only the roles you use. Each role has its own namespace, so
Codex and Claude remain independent even with matching labels. Use distinct
labels for different accounts and never use an API key. Without a label,
cooldowns stay local to the mission.

On a quota, rate limit or provider outage, Ayllu shares the deadline
through `.state/provider-probes.sqlite3`. The database holds a digest of the
role and label, an error category, a deadline and a probe timestamp.
Authentication errors and local permission failures remain mission-specific.
The first eligible caller takes the five-minute window in a SQLite write
transaction. Other rooms wait without launching a second probe. A matching
successful worker response clears the shared outage. A read-only reconnect
cannot clear it. A crash leaves the window to expire. If the database cannot
be accessed, the configured client defers the probe.

This coordinates processes sharing the same local state directory. Separate
hosts and independent checkouts have separate windows. Sharing a window
never transfers a task, a vote or access rights between rooms.

## Guardian ownership and safe handoff (#142)

Run `./ayllu doctor --thread chaski-lab` and inspect
`supervisor.guardian_owner`, or select the coordinator in Mission Control.
The mode indicates which supervisor holds the mission lock. Both the
standard Guardian and branch recovery use the same startup lock.
Older Guardians remain visible through their mode-specific locks.

1. Keep the current owner if it is healthy. A competing launch exits with
   status 73. The repository's systemd unit excludes this status from
   automatic restarts. Existing installations must adopt the updated unit
   or set `RestartPreventExitStatus=73` in a service override.
2. Before a planned handoff, allow active checks to finish. For a user
   service, confirm the displayed unit with `systemctl --user status
   ayllu-guardian.service` and stop that unit. For a foreground launch,
   confirm its terminal and press Ctrl+C there.
3. Wait for the doctor to show `guardian_owner` as null. Start exactly one
   replacement. For the installed user service use
   `systemctl --user start ayllu-guardian.service`. Check ownership again
   and verify the validation worker and heartbeat separately.

Linux process namespaces can hide the holder's PID or service identity.
An unknown owner still holds the lock. Inspect from the host before taking
action. Never delete lock files or terminate a process based on a saved PID.
The diagnostic does not stop services or read process command lines.
