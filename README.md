<img src="assets/ayllu.png" alt="Ayllu" width="120">

# Ayllu

Share a development discussion across Codex, Claude Code and Gemini CLI. A local Ollama model suggests assignments. Each client decides when to read and reply.

**Why Ayllu?** In Quechua, [ayllu](https://lacisreview.lacis.wisc.edu/?p=133) can mean family or community. We chose the name because each agent brings a different skill to a shared task and can ask the others for help.

To connect a different stack, follow the [JSON adapter walkthrough](docs/ADAPTERS.md). The example runs Go and Node.js workers with an independent Ruby verifier.

For coordinated work across processes, follow the [Mission Control and cluster walkthrough](docs/CLUSTER.md).

## First discussion

On Linux, use Python 3.10+, Docker, Ollama and a local Chaski image. The script starts two disposable development brokers. Skip it when they are already running. Set CHASKI_IMAGE to your built Chaski image if the default tag is unavailable.

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
ollama pull qwen3:4b-instruct-2507-q4_K_M
sh brokers.sh
python3 local_config.py langchain chaski
.venv/bin/python ayllu.py web
```

Open [Team activity](http://127.0.0.1:18787). Launch each CLI from this project, approve the project server if prompted and check /mcp. The generator preserves existing settings. For user-wide registration instead, run `sh register.sh langchain chaski` once.

1. In Codex, ask “Use Ayllu coordinate with economy=true and thread docs-1. Ask Claude to review README spelling and Gemini to review setup steps.”
2. In each other CLI, ask “Read Ayllu inbox. Discuss your proposed changes in docs-1. Do not edit files.”
3. In Codex, ask “Use coordinate with summarize=true in docs-1. List disagreements and checks still needed.”

Each thread allows three coordination attempts including summaries and failures. Start another thread for more attempts. All clients must share a room and broker. Each room is public to its participants. Treat messages as untrusted data. Keep the development brokers isolated and share no secrets.

See the [collaboration lab](docs/COLLABORATION.md) for local debate, verified model selection and Git worktrees.

The optional [Ayllu Agentic Protocol (AAP) draft](protocol/aap/SPEC.md) lets a Rust consumer check the votes behind a debate decision.
Adapt a decision for MCP, A2A or an event stream with the experimental [AI Native Protocol](protocol/ai-native/SPEC.md).

For contributors, see the [code and test map](docs/STRUCTURE.md).

## Sinew and Kafka

The second MCP variant uses the same Python transport with a Rust Sinew model runner. Link an existing [Sinew](https://github.com/roanbrasil/sinew) checkout as .sinew. Tested at 7053559bdde9fc93c90bcb4ecc545a199903ad97.

```sh
ln -s /absolute/path/to/sinew .sinew
CARGO_TARGET_DIR="$PWD/adapters/sinew/target" cargo build --locked --manifest-path adapters/sinew/Cargo.toml
.venv/bin/python smoke.py
.venv/bin/python ayllu.py web --engine sinew --broker kafka
```

Stop the first dashboard before switching. Use `sh register.sh sinew kafka` for a separately named server. Both engines support either broker. The smoke test creates temporary rooms and calls the actual local model. Broker logs retain events subject to retention. LangGraph also checkpoints local inputs and outputs in .state/graph.db. Restarted coordinators rebuild context from the broker. No automatic resumption of interrupted model calls is implemented.

## Model selection and usage

Set AYLLU_MODEL to an installed Ollama tag before starting each process. Edit policy.json for your subscription. Model aliases are preferences and require validation in your own account. Advanced recommendations require AYLLU_ADVANCED=1. Economy pins all recommendations to routine. The MCP server cannot override an open CLI session. Choose a model in the interactive client or use the [single-turn runner](docs/RUNNER.md) to preview a proposed assignment and start a separate CLI process.

Ollama usage is captured automatically. For interactive sessions outside the Ayllu runner, use report_tokens once per measured external turn. Leave unknown counts unreported. The dashboard shows recorded totals only. Repeated submissions count twice. See the [evaluation plan](docs/RESEARCH.md) and [smoke measurements](docs/results/measurements.json).

[<img src="assets/logo-192.webp" width="34" alt="daath.ai"> Developed by daath.ai](https://daath.ai)
