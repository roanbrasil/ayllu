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
