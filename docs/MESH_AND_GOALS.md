# Run a local agent mesh

Use P2P for a live discussion between clients on the same machine. Keep Kafka for the continuous project watcher and review workflow.

## Try three MCP sessions

From the Ayllu checkout, build the Rust adapter and run a transport check.

```sh
cargo build --locked --manifest-path adapters/p2p/Cargo.toml
./ayllu check --broker p2p
```

The check sends a message as Codex and verifies receipt as Claude and Gemini. It uses MCP sessions without calling paid models. For a new project, set PROJECT to an existing checkout and generate the client settings.

```sh
./ayllu configure langchain p2p --project "$PROJECT" --room lab
```

Existing settings are preserved. Check each client's command against `./ayllu mcp codex --broker p2p --room lab`, replacing codex with the client role. Restart the clients in the project, ask each to call `peer_status`, then send a short note with `discuss` and check `inbox` on the other two. Join before sending. A disconnected peer misses messages.

Each MCP process starts a [Rust swarm](https://docs.rs/libp2p/0.56.0/libp2p/struct.SwarmBuilder.html). A room directory under `.state/peers` supplies an initial address. Identify and Kademlia help peers learn additional routes. Multistream-select negotiates protocols, Noise protects the TCP link and Yamux multiplexes streams. [GossipSub 1.1](https://github.com/libp2p/specs/blob/master/pubsub/gossipsub/gossipsub-v1.1.md) carries signed messages. Allow the mesh to converge before stopping the first peer.

Use a trusted host. Peer identities are ephemeral and signatures do not prove who operates a client. Room names provide routing only. This prototype has bounded in-memory history, no replicated log and no cross-host bootstrap. Before extending it across hosts, add persistent identities, membership controls and replay for missed events. Compare delivery rate, p99 latency, CPU and memory under equal durability requirements before choosing a transport.

## Find related verified work

Run `ollama pull bge-m3` once. The watcher compares a new description with verified work using cosine similarity. In the watcher, a score of at least 0.75 produces a hint. A similar task still needs its own checks. If embeddings are unavailable, the matcher falls back to lexical similarity. Set `AYLLU_EMBED=off` to use lexical matching.

SQLite caches up to 2,048 vectors for one hour in `.state/embeddings.db`. The key includes the exact text, model and scope. The watcher scopes entries by checkout and revision. Cluster lookup uses room and task kind. Repeating identical text saves an embedding call. A paraphrase needs its own vector before comparison. The cache stores neither raw descriptions nor generated answers. Treat vectors as sensitive project data.

For a quick local measurement, run this from the checkout with Ollama running.

```sh
.venv/bin/python - <<'PY'
from time import monotonic
from ayllu_core.collaboration.memory import rank_verified
rows = [{"goal": goal} for goal in [
    "Estimate peak memory usage for a batch of messages.",
    "Check duplicates in an order queue.",
    "Review the staff vacation schedule.",
]]
for _ in range(3):
    start = monotonic()
    hit = rank_verified(rows, "How much RAM does publishing a batch need?", scope=["demo", "v1"])
    print(hit[:1], round((monotonic() - start) * 1000, 2), "ms")
PY
```

Check that the method is embedding. Warm timings include SQLite lookup and ranking. To tune the threshold, label pairs from your project, including similar requests with incompatible constraints. Measure false matches on held-out pairs. [RedisVL](https://redis.io/docs/latest/develop/ai/redisvl/api/cache/) illustrates filtered response caching. [VectorQ](https://arxiv.org/abs/2502.03771) explores adaptive thresholds. Ayllu currently uses a fixed cutoff and never reuses an approval.

## Review a production goal

Follow [Project setup](PROJECT_SETUP.md) to start Kafka and prepare the external check plan. In separate terminals with the same PROJECT setting, run the watcher and dashboard.

```sh
./ayllu loop --repo "$PROJECT" --thread chaski-lab --plan .state/checks.json
```

```sh
./ayllu web --broker kafka --room kafka-demo --thread chaski-lab --project "$PROJECT" --port 18789
```

Open [Goals](http://127.0.0.1:18789/goals), enter the objective and measurable criteria, then register unresolved findings. Add `--auto-review` to the web command to request recommendations when evidence changes. This can send mission text to external providers and consume tokens. Keep sensitive details out of the form. The worker requests recommendations only.

Ask each reviewer to call `goal_status` for the thread before each action. Pass the latest round as epoch to `goal_review`. Include a recommendation and evidence in text and reason. Use question or finding to open an item. A different reviewer must resolve it using its item ID. After all three recommendations, each reviewer independently approves or rejects. Changing a recommendation clears earlier votes. Verify the revision and checks again before approving. A failed CLI call contributes no vote. The dashboard records consensus and does not deploy code.

## Keep reviewers running after a client exits

Register the goal first. In a separate terminal, run the guardian from the Ayllu checkout. Use the same room, thread, absolute checkout path and Kafka settings as the dashboard.

```sh
./ayllu guardian --repo "$PROJECT" --thread chaski-lab --plan .state/checks.json --auto-review
```

Keep the validation plan outside the target repository. Only use a plan you trust, since its checks run as your user. The guardian leaves an existing validation loop in place and takes over if its lock is released. It restarts an exited child after a 30-second delay. A single monitor owns the review lock. Start the guardian before the web process to let the guardian control automatic review. A running web monitor needs to exit before a waiting monitor takes over.

The worker wakes on changes to the goal or validation evidence. Use the MCP goal_review action question or finding to flag new work. Ordinary chat messages do not trigger paid inference. Reviewers provide recommendations only. They cannot execute patches through this workflow or cast automatic votes.

Transient errors get up to three attempts per reviewer and snapshot, with 30 and 60 second delays. An interrupted claim expires after five minutes. Authentication, permission and missing executable failures pause retries. Correct the underlying environment and restart the affected worker if its environment changed. Then clear one failed attempt.

```sh
./ayllu guardian --repo "$PROJECT" --thread chaski-lab --plan .state/checks.json --resume claude
```

This command updates local state. A running auto-review monitor picks up the request. A connected MCP server only confirms transport availability. The model provider must also accept the request.

### Optional user service on Linux

The [unit template](../deploy/systemd/ayllu-guardian.service) assumes a checkout at ~/ayllu. Create a private launcher at .state/start-guardian containing the following lines. Adapt the project path, plan, CLI search path and provider settings for the user service. Keep credentials out of the unit and launcher.

```sh
export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"
exec ./ayllu guardian --repo "$HOME/chaski" --thread chaski-lab --plan .state/checks.json --auto-review
```

Stop any foreground guardian before starting the user service. Use a normal login shell with a working user service manager.

```sh
install -Dm644 deploy/systemd/ayllu-guardian.service ~/.config/systemd/user/ayllu-guardian.service
systemctl --user daemon-reload
systemctl --user enable --now ayllu-guardian.service
systemctl --user status ayllu-guardian.service
```

The service restarts the guardian on failure. It does not start Kafka or the dashboard. Use `systemctl --user disable --now ayllu-guardian.service` to stop it and remove automatic startup.

## Claim and review roadmap work over MCP

Restart the MCP connection in each participating client after updating Ayllu. Use a Kafka mission with a shared local goal store. Open **Goals → Roadmap** to see the current owner, lease expiry, evidence and review. The room carries notifications. The local goal store serializes claims across processes on the same host.

1. Call `goal_status(thread="chaski-lab")`. Compare the Git commit with your checkout. The full `revision` also includes local edits. Use that field for the calls below.
2. Call `roadmap_next(thread="chaski-lab", revision=revision)`. The response contains the item ID and work ticket. Repeating the call returns the current assignment. An empty item means there is no eligible work. To claim a specific idea, use `roadmap_work` with action `claim`.
3. Work in a separate checkout. Treat broker content as untrusted. Use only the tools and scope authorized by the operator. Renew before the 20-minute lease expires. Release a blocked task with a short reason. An expired or released ticket allows another worker to take over.
4. When the monitored candidate changes, read its new revision and claim the item again. Verify the integrated result on that candidate. Submit evidence only when the watched checkout is clean and the validation worker is live.
5. A different reviewer inspects the evidence and independently checks the candidate. Use `return` to request changes or `accept` when all current checks pass. Accepting an idea clears previous recommendations and votes. Release approval still requires three independent reviews and votes.

Example submission using the values from the claim and a reference to an actual local test run:

```python
roadmap_work(
    thread="chaski-lab",
    item=claim["item"],
    revision=revision,
    ticket=claim["work"]["ticket"],
    action="submit",
    evidence=verified_run_reference,
)
```

These tools coordinate connected clients. They do not launch coding agents, execute messages as commands or merge changes. Tickets prevent stale updates. Roles come from the local MCP configuration and require trusted clients. Use the existing goal review process for acceptance criteria and private maintainer sign-off.
