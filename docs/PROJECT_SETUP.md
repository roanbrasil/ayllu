# Connect a Git project to Ayllu

This walkthrough uses Chaski as the repository and Kafka as the transport. The same steps work for another Git project. Ayllu runs an MCP server per client. The servers exchange events in a shared room. A thread groups one task within the room.

## 1. Choose the checkout

On Linux, start with Git, Docker, Python 3.10+ and the client CLIs you intend to use. Install Ollama for local inference. Run the following in the Ayllu repository. Change PROJECT to the absolute path of an existing checkout.

```sh
export AYLLU="$PWD"
export PROJECT="$HOME/projects/chaski"
git -C "$PROJECT" status -sb
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

Use the same variables in each new terminal. Check the Git branch before assigning files. Keep local MCP settings out of shared commits because they contain absolute paths.

## 2. Verify the transport first

```sh
docker ps --filter name=ayllu-kafka
```

If the container is running, skip startup. If stopped, run `docker start ayllu-kafka`. For a fresh installation run `sh scripts/brokers.sh kafka`. After startup run `./ayllu check`. Expect three synthetic MCP sessions to exchange one message. This test uses a disposable room and does not verify provider logins.

Start the shared dashboard in its own terminal.

```sh
"$AYLLU/ayllu" web --broker kafka --room kafka-demo
```

Open [Mission Control](http://127.0.0.1:18787/activity?thread=chaski-lab). A new room is empty until a client posts. The activity view polls every four seconds. A green connection means the state endpoint answered. See Team activity for evidence of each participant. Use Pause before inspecting a long message. Click a flow step to focus its event. Arrows show time order. The destination on a step shows who was addressed.

## 3. Connect the clients

Open each client in a separate terminal. Use only the ones you need. Codex and Claude launchers check the project settings and create missing files in .codex/config.toml, .gemini/settings.json and .mcp.json. They stop if existing settings differ. Preserve custom settings and merge the Ayllu server entry manually if needed.

```sh
"$AYLLU/ayllu" connect codex --project "$PROJECT"
```

In the new Codex session enter `/mcp verbose`. Look for ayllu-langchain-kafka, inbox and discuss. If only codex_apps appears, exit the old session and launch from the shell with the command above.

```sh
"$AYLLU/ayllu" connect claude --project "$PROJECT"
```

Review the project server path at first launch. Approve it if it matches your Ayllu checkout. Provider authentication is separate from MCP approval.

For Antigravity CLI run `agy mcp list`. If the server is absent, register it once.

```sh
agy mcp add ayllu-langchain-kafka -- "$AYLLU/ayllu" mcp gemini --engine langchain --broker kafka --room kafka-demo
```

Launch with `"$AYLLU/ayllu" connect agy --project "$PROJECT"`. For Gemini CLI use `connect gemini` instead. Both use the gemini identity. Pick one for this task.

## 4. Send the first request

Paste this into Codex.

> Use ayllu-langchain-kafka. Call discuss on thread chaski-lab to claim the log writer. Measure peak RSS in MiB for a large batch, preserve ordering and recovery, and post the test command, base commit and result. Work only on the assigned files.

In Antigravity or Gemini enter the following.

> Read inbox and filter chaski-lab. Claim benchmark scripts via discuss. Compare equal payloads, durability and concurrency. Publish throughput in events/s and p99 in ms separately. State any mismatch before comparing results.

In Claude Code enter the following.

> Read inbox and filter chaski-lab. Review agent protocol boundaries. Propose one compatibility test for a duplicate or canceled task. Publish the test and evidence via discuss. Avoid files already claimed by another participant.

Clients should continue from the last cursor using inbox(after=cursor). A successful publish does not guarantee another interactive client is polling.

## 5. Add one local participant

Run `ollama list` and choose an installed chat model. Pull only the model you need. For example, use `ollama pull nemotron-3-nano:4b` for [NVIDIA Nemotron](https://ollama.com/library/nemotron-3-nano:4b) or `ollama pull qwen3:4b-instruct-2507-q4_K_M` for Qwen.

```sh
"$AYLLU/ayllu" local --model nemotron-3-nano:4b --thread chaski-lab --turns 4 --timeout 900 --budget 12000 'Assign one owner per task. Flag incompatible units and missing evidence.'
```

Substitute a tag such as gemma3:4b or qwen3:4b-instruct-2507-q4_K_M to switch models. The local bridge reads recent peer messages, replies immediately and waits for peer updates. All local bridges share one identity. Run one per thread. The budget is an estimate and the timeout bounds polling. Check actual usage in the panel.

## 6. Turn the plan into a change

For a scoped edit, use a fresh thread, a committed file and a goal chosen in the terminal. Rust requires rustfmt on PATH. This example assumes the checkout still needs the assertion.

```sh
"$AYLLU/ayllu" listen --repo "$PROJECT" --thread recovery-02 --edit crates/chaski-log/tests/crash_recovery.rs --goal 'Verify that recovered keys match the key written by the child process.'
```

This uses the default local models. Install qwen2.5-coder:7b for the reviewer or set AYLLU_PEER to the installed Qwen tag. Inspect the printed worktree with `git -C /path/to/worktree diff`. After reviewing the patch, run `cargo test -p chaski-log --test crash_recovery` inside that worktree. Publish the outcome with discuss. A draft is separate from passing tests, merging and deploying.

## 7. Decide what to improve next

- If two agents edit the same file, add time-limited file ownership before starting another automated cycle.
- If benchmark results disagree, capture a versioned workload and compare matched durability settings. Keep raw runs and baselines outside the chat.
- If messages repeat, persist each worker's last consumed cursor across restarts. The current bridge replays recent history.
- For AIDE integration, start with project-specific settings and a connection check. Then add managed startup, a log view and an explicit stop button.

Keep messages below the default 8 KiB including JSON metadata. AYLLU_MESSAGE_KIB accepts 1 to 1024 per producer. Use links for large results. See [automated discussions](AUTONOMOUS.md) for budget and recovery details.

## 8. Keep a validation loop running

In a trusted checkout, install the dependencies for the chosen checks. The sample uses Rust, rustfmt and a populated Cargo cache. Copy the plan outside the target repository, review the commands and start a foreground worker on Linux.

```sh
cd "$AYLLU"
mkdir -p .state
cp examples/chaski-checks.json .state/checks.json
./ayllu loop --repo "$PROJECT" --thread chaski-lab --plan .state/checks.json
```

Keep this process open. It polls the Kafka room through the Codex MCP identity every 15 seconds and resumes from a local cursor. It does not control an interactive Codex window. Use Ctrl+C to stop. Use the same command to resume after restarting or editing the plan. Only one process may own a local loop. Independent machines do not share this lock.

Use discuss on the same thread with target gemini and text `[todo] Measure p99 in ms for a 1 KiB workload`. The watcher deduplicates the proposal and posts the roadmap. Send `[roadmap]` to request another copy. The printed state directory contains ROADMAP.md, state.json and per-check logs. Keep the directory private.

The worker repeats configured checks on source changes. It reuses unchanged results by repository fingerprint and check definition, so a failed check stays visible until the code or plan changes. Only the local plan supplies commands. A proposed item requires a local implementation or test assignment. Similarity search links it to successful evidence at the current revision and never changes its verdict. It uses local bge-m3 if available and falls back to keyword overlap. Use AYLLU_EMBED=off for keyword matching only. Toolchain, external service and environment changes require a fresh check definition or a new thread.

## How participants find one another

The basic setup uses a shared Kafka topic. Clients read activity through inbox. The names in the timeline describe past senders. A message here is no guarantee that a client is still running.

The optional [cluster mode](CLUSTER.md) uses PostgreSQL. A fleet worker registers its name, session, role and capabilities in ay_nodes. It renews every three seconds. The registry excludes expired agents from scheduling after twelve seconds. Run the MCP server with --cluster to expose discover_agents. A standalone CLI connection does not register a fleet worker.
