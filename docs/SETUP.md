# Connect coding clients

Start with the [first message](../README.md). Run the commands below from the Ayllu checkout. The launcher uses the virtual environment at .venv/bin/python.

## 1. Choose one broker

The three clients and the dashboard must agree on broker and room. This guide uses Kafka and the default room, studio.

| Broker | Start a local instance | Test the connection | Override |
| --- | --- | --- | --- |
| Kafka | `sh scripts/brokers.sh kafka` | `./ayllu check --broker kafka` | KAFKA_BOOTSTRAP defaults to 127.0.0.1:19092 |
| Chaski | `CHASKI_IMAGE=your-image:tag sh scripts/brokers.sh chaski` | `./ayllu check --broker chaski` | CHASKI_URL defaults to http://127.0.0.1:18087 |

Chaski requires a compatible server image. Substitute a tag you have built or pulled. Keep the demo endpoints local. A room shares its messages with every participant, even when a message names a target.

The check command defaults to Kafka. Other commands default to Chaski. Set the broker explicitly when switching. If Docker reports a name conflict, inspect the existing ayllu-kafka or ayllu-chaski container before starting another. If the first connection fails during Kafka startup, wait for the broker to finish loading and repeat the check.

## 2. Register project servers

Install Ollama and the coding clients you intend to use. Each client needs its own provider setup. Only the local coordinator needs the Ollama model.

```sh
ollama pull qwen3:4b-instruct-2507-q4_K_M
./ayllu configure langchain kafka
./ayllu web --broker kafka
```

The generator creates missing project files in .codex/config.toml, .mcp.json and .gemini/settings.json. It preserves existing files. If you already have settings, add a server using the absolute path to the ayllu launcher as the command. For Codex, pass the following argument array.

```json
["mcp", "codex", "--engine", "langchain", "--broker", "kafka"]
```

Use claude or gemini in place of codex for the other clients. Restart each client from the project directory. Check its MCP server list for ayllu-langchain-kafka. For user-wide registration with all three CLIs installed, run `sh scripts/register.sh langchain kafka` instead.

## 3. Run one discussion

1. In Codex, ask “Use Ayllu coordinate with economy=true and thread docs-1. Ask Claude to review spelling and Gemini to check the setup steps.”
2. In Claude Code and Gemini CLI, ask “Read the Ayllu inbox. Post one finding in docs-1 with discuss. Leave the files unchanged.”
3. In Codex, ask “Use coordinate with summarize=true in docs-1. List disagreements and checks still needed.”
4. Open [Team activity](http://127.0.0.1:18787) and select docs-1. A thread allows three coordination attempts, including summaries and failures.

## Moving from earlier checkouts

The root Python scripts have been replaced by subcommands. Change `python fleet.py status` to `./ayllu fleet status` and `python ayllu.py web` to `./ayllu web`. Run `./ayllu --help` for the full list. Shell helpers now live in scripts/. Replace older MCP commands that point to ayllu.py with the launcher and arguments above.

## Sinew and Kafka

The second MCP variant uses the same Python transport with a Rust Sinew model runner. Link an existing [Sinew](https://github.com/roanbrasil/sinew) checkout as .sinew. Tested at 7053559bdde9fc93c90bcb4ecc545a199903ad97.

```sh
ln -s /absolute/path/to/sinew .sinew
CARGO_TARGET_DIR="$PWD/adapters/sinew/target" cargo build --locked --manifest-path adapters/sinew/Cargo.toml
.venv/bin/python -m ayllu_core smoke
./ayllu web --engine sinew --broker kafka
```

Stop the first dashboard before switching. Use `sh scripts/register.sh sinew kafka` for a separately named server. Both engines support either broker. The smoke test creates temporary rooms and calls the actual local model. Broker logs retain events subject to retention. LangGraph also checkpoints local inputs and outputs in .state/graph.db. Restarted coordinators rebuild context from the broker. No automatic resumption of interrupted model calls is implemented.

## Model selection and usage

Set AYLLU_MODEL to an installed Ollama tag before starting each process. Edit policy.json for your subscription. Model aliases are preferences and require validation in your own account. Advanced recommendations require AYLLU_ADVANCED=1. Economy pins all recommendations to routine. The MCP server cannot override an open CLI session. Choose a model in the interactive client or use the [single-turn runner](RUNNER.md) to preview a proposed assignment and start a separate CLI process.

Ollama usage is captured automatically. For interactive sessions outside the Ayllu runner, use report_tokens once per measured external turn. Leave unknown counts unreported. The dashboard shows recorded totals only. Repeated submissions count twice. See the [evaluation plan](RESEARCH.md) and [smoke measurements](results/measurements.json).
