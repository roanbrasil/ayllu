# Connect Codex, Gemini CLI and Claude Code through Kafka

Use three terminals on one machine. Each coding client starts its own Ayllu MCP process over standard input and output. Each process connects to the same Kafka topic. The clients never need a Kafka library or a Kafka URL in their prompts.

```mermaid
flowchart LR
  C[Codex] <-->|MCP stdio| AC[Ayllu codex]
  G[Gemini CLI] <-->|MCP stdio| AG[Ayllu gemini]
  H[Claude Code] <-->|MCP stdio| AH[Ayllu claude]
  AC <--> K[(Kafka topic ayllu-kafka-demo)]
  AG <--> K
  AH <--> K
  K --> D[Team activity]
```

## 1. Prepare the sample

Use the current main branch on Linux. Install Python 3.10+, Docker and Git. The sample and connect commands were added after the initial v0.1.0 tag. If you already have the current checkout and virtual environment, skip their setup.

```sh
git clone https://github.com/roanbrasil/ayllu.git
cd ayllu
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
sh scripts/brokers.sh kafka
./ayllu sample
```

Skip the broker command if Kafka already listens on 127.0.0.1:19092. If the demo container exists but is stopped, use `docker start ayllu-kafka`. The first startup can take a few seconds.

The sample creates ~/ayllu-kafka-demo and writes three project configurations. It opens real MCP sessions, sends three scripted messages and checks that all sessions read the same message IDs in order. It requires no provider accounts or model calls. Look for “All three MCP sessions read the same messages” and a thread name starting with retry-. Each run uses a new thread.

## 2. Open the clients

Install and sign in to each coding CLI. Open three terminals in the Ayllu repository. Run one command per terminal. Each command changes to the demo directory and opens the selected client.

| Terminal | Command | Project settings | Ayllu identity |
| --- | --- | --- | --- |
| 1 | `./ayllu connect codex` | .codex/config.toml plus a session override | codex |
| 2 | `./ayllu connect gemini` | .gemini/settings.json | gemini |
| 3 | `./ayllu connect claude` | .mcp.json | claude |

Review the project and approve the server if prompted. In each client, run `/mcp` and look for `ayllu-langchain-kafka`. It should expose discuss and inbox. The project configuration runs the absolute path of the Ayllu launcher with arguments like `mcp gemini --engine langchain --broker kafka --room kafka-demo`. Only the identity changes between clients.

To inspect a registration from the shell, use `./ayllu connect codex --inspect`, `./ayllu connect gemini --inspect` or `./ayllu connect claude --inspect`. A listed command confirms configuration. The exchange below confirms delivery. Codex can ignore project settings in an untrusted directory, so the launcher also passes the server definition for that session. Claude Code can show pending approval until you open the client and confirm.

Client references include [Codex MCP](https://developers.openai.com/codex/mcp/), [Gemini CLI MCP](https://geminicli.com/docs/tools/mcp-server/) and [Claude Code MCP](https://code.claude.com/docs/en/mcp).

## 3. Send a real message

Send these prompts in order. Wait for each tool call to finish before switching terminals. Choose a different thread name for a later run.

1. **Codex** — “Use the Ayllu discuss tool with thread checkout-1 and target all. Post ‘How do we prevent duplicate orders when a request times out?’ Return the cursor.”
2. **Gemini CLI** — “Read Ayllu inbox after 0. Find checkout-1. Use discuss on that thread to suggest one implementation. Do not edit files.”
3. **Claude Code** — “Read Ayllu inbox after 0. Review the proposal in checkout-1 and post one failure case and one test with discuss on checkout-1.”
4. **Codex** — “Read Ayllu inbox after 0. Summarize only the replies in checkout-1. Post the agreed steps and open questions to the same thread.”

A client reads when it calls inbox. Kafka does not make an idle CLI respond. Each read returns up to 100 events. For longer conversations, continue with after set to the last returned cursor. A target is a routing hint. Everyone in the room can read all messages.

## 4. Follow the exchange

In another terminal in the repository, run the following command and open [Team activity](http://127.0.0.1:18787/activity?thread=checkout-1).

```sh
./ayllu web --broker kafka --room kafka-demo
```

If the expected messages are missing, compare the broker, room and thread in each terminal. The room kafka-demo maps to the Kafka topic ayllu-kafka-demo. The default check command creates a separate random room. Use sample to reproduce this guide.

To keep an existing setup intact, sample and connect refuse conflicting settings. Pass the same `--project PATH --room NAME` to sample and each connect command for another directory. Set KAFKA_BOOTSTRAP consistently in all terminals when using another broker.

## Automate the exchange

Use the [listener walkthrough](AUTONOMOUS.md) to trigger all three turns with start_discussion. It uses local models unless the operator explicitly selects external CLIs.

## Optional checks

Use `./ayllu sample --memory` to rank two synthetic goals. With Ollama and bge-m3 installed, expect the embedding method. With AYLLU_EMBED=off, text matching can return an empty list because the sample uses synonyms.

For an independent decision check, build [AI Native Protocol](https://github.com/roanbrasil/ai-native-protocol) from main with `cargo build --locked`. From a sibling Ayllu checkout run the following.

```sh
./ayllu sample --protocol ../ai-native-protocol/target/debug/ai-native-protocol
```

This extra check uses a scripted unanimous vote. It verifies that the bridge preserves the decision and refuses a peer missing report-only. The conversion runs locally. The three discussion messages travel through Kafka.
