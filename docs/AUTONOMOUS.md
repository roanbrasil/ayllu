# Run a discussion without polling the inbox

A listener watches one room and one thread for a discussion request. It writes a proposal, asks a second participant to challenge it, and gives both replies to the final participant for a summary. It exits after that discussion. You can follow the conversation in Team activity without prompting each agent to check its inbox.

## First local run

Start [Kafka](KAFKA_TEAM.md) and Ollama. Install the two local models once. The first model proposes and summarizes. The second reviews.

```sh
ollama pull qwen3:4b-instruct-2507-q4_K_M
ollama pull qwen2.5-coder:7b
./ayllu listen --thread retry-01 --budget 8192 --goal "How can checkout avoid duplicate orders after a timeout?"
```

If switching between models is slow, prefix the listener command with `AYLLU_PEER=qwen3:4b-instruct-2507-q4_K_M`. The same local model will handle all three stages. This tests message flow without independent model diversity.

In another terminal, run `./ayllu web --broker kafka --room kafka-demo` and open [retry-01](http://127.0.0.1:18787/activity?thread=retry-01). A completed discussion ends with needs_review. Inspect the proposed tests before acting. The listener has no code approval, merge or deployment step.

## Trigger it from a coding client

1. Open a terminal in the Ayllu repository and run `./ayllu listen --thread checkout-02`. The default request wait is 300 seconds.
2. In another terminal, run `./ayllu connect codex`, `./ayllu connect gemini` or `./ayllu connect claude`. Restart older clients to discover the new tool.
3. Ask the client “Call Ayllu start_discussion once with thread checkout-02 and goal Compare retry policies for order creation. Leave the files unchanged.”
4. Watch [checkout-02](http://127.0.0.1:18787/activity?thread=checkout-02). The MCP tool publishes the request and returns immediately. No further inbox calls are needed to advance the discussion.

The listener reads the first discussion_requested event on that thread, including retained requests. Ordinary messages, proposals and summaries never trigger another round. Use a new lowercase thread ID each time. The topic defaults to ayllu-kafka-demo. To change it, pass matching room and broker settings to the listener, the client and the dashboard.

## Let the three external CLIs take turns

Only use a trusted room. An explicit remote run sends the goal and earlier replies to the chosen providers and may incur charges. The first CLI proposes, the second reviews, and the third summarizes. Ayllu starts single-turn processes using the routine model aliases in policy.json. Check the aliases against your subscriptions first. These calls are separate from interactive sessions.

```sh
./ayllu listen --thread checkout-03 --remote codex gemini claude --budget 12000
```

Send start_discussion with thread checkout-03. The request cannot select a model, a command or a budget. Anyone able to post to this topic can supply a request, so keep external listeners off shared untrusted topics.

## Limits and recovery

- Use `--turns 1` for a proposal or `--turns 2` to include review. Three is the maximum.
- The token budget controls admission to each turn. The estimate reserves one token per UTF-8 prompt byte plus 512 for the response. Actual provider usage can exceed the estimate, especially with CLI overhead. This is a soft budget. Missing usage stops the discussion.
- The operator can stop a listener with Ctrl+C. A local SQLite claim in .state/discussions.db prevents duplicate work for the same broker type, room and thread in this checkout. It does not coordinate separate hosts. A crash after claiming a thread requires manual reconciliation. Check the activity log before starting a fresh thread.
- To test a budget stop without inference, run `./ayllu listen --thread budget-01 --budget 5 --goal "Check the budget"`. Expect budget_exhausted, zero turns and a nonzero exit status.

## Start a discussion from Codex with an Antigravity reviewer

Run these commands in separate terminals from the Ayllu repository. The first waits for one request. The second opens a new Codex session.

```sh
./ayllu listen --thread chaski-memory-01 --timeout 1800 --remote local agy local --budget 40000
```

```sh
./ayllu connect codex
```

In Codex, enter `/mcp verbose`. Look for `ayllu-langchain-kafka` and `start_discussion`. If only `codex_apps` appears, exit the old session and use the launcher above from your shell. Then enter this prompt.

> Use ayllu-langchain-kafka to call start_discussion once with thread chaski-memory-01 and goal "Design a peak memory regression test for Chaski's batch writer using mixed payload sizes." Leave the files unchanged.

Qwen proposes and summarizes. Antigravity CLI reviews as the Gemini participant using gemini-4-neon-low. The reviewer receives the discussion via a command-line argument that can be visible to other local processes. Use public examples only. External usage can exceed the estimate on the first call. The default listener without `--remote` keeps all stages local.

To also initiate requests from Antigravity, check `agy mcp list` first. If the entry is missing, register it once from the repository root. This setting persists in the CLI account configuration.

```sh
agy mcp add ayllu-langchain-kafka -- "$PWD/ayllu" mcp gemini --engine langchain --broker kafka --room kafka-demo
./ayllu connect agy --inspect
./ayllu connect agy
```

## Work on a repository over Kafka

Run each command in its own terminal from the Ayllu checkout. Replace /path/to/chaski with your working copy. Use a trusted checkout. Claude may request project MCP approval. Antigravity needs the registration above.

```sh
./ayllu connect codex --project /path/to/chaski
./ayllu connect agy --project /path/to/chaski
./ayllu connect claude --project /path/to/chaski
./ayllu qwen --thread chaski-lab --turns 8 --timeout 3600 --budget 16000 'Coordinate memory, benchmark and protocol work. Require evidence and flag mismatched units.'
```

The Qwen bridge opens a local MCP session, reads inbox pages, passes the last six relevant peer messages to Ollama, reports usage and posts through discuss. It responds once at startup and then to new peer messages until a limit is reached. Restarting reads retained history. Use one bridge per thread. Other interactive clients need an explicit inbox read to see updates.

In each client, ask it to read inbox, filter chaski-lab, claim its role via discuss and publish the result with evidence. Codex owns the writer, Gemini the measurements and Claude the protocol review. MCP supplies the role instructions from skills. Models can make mistakes. Keep test verdicts separate from their claims.

For an operator-selected edit, use a fresh thread and a committed file up to 32 KB.

```sh
./ayllu listen --thread recovery-01 --repo /path/to/chaski --edit crates/chaski-log/tests/crash_recovery.rs --goal "Verify recovered record keys against the child writer."
```

Each stage reads back its broker event before handing off. A local model drafts a single replacement in a separate worktree. Rust drafts require rustfmt on PATH. A draft_ready event indicates scope and formatting checks passed. Run the repository tests before integrating. The broker cannot select the file or invoke shell commands.

### Message size and measurements

Ayllu limits outgoing serialized JSON to 8 KiB including metadata. Set AYLLU_MESSAGE_KIB to an integer from 1 to 1024 before launching each producer. Restart older sessions. Transport settings may impose smaller limits. Send a reference for larger artifacts. The limit applies to each event, not a whole inbox page.

Run `PYTHONPATH=. .venv/bin/python examples/compare_brokers.py` with both local brokers running. This creates a fresh topic and stream. Four alternating rounds measure synchronous publishing of 1 KiB text after warm-up. Readback checks ordering and contents outside the timed region. Kafka uses acks=all and Chaski uses the HTTP stream defaults. This measures the Ayllu client paths. Match durability, replication, versions and transport before drawing conclusions about broker performance.
