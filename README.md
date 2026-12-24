<h1 align="center"><img src="assets/ayllu.png" alt="" width="112"><br>Ayllu</h1>

Connect Codex, Claude Code, Antigravity and local Ollama models to one Git project. Each client uses MCP to exchange messages over Kafka, Chaski or an experimental [local P2P mesh](docs/MESH_AND_GOALS.md). Mission Control shows the conversation, reported token usage and recent failures.

**Why Ayllu?** In Quechua, [ayllu](https://lacisreview.lacis.wisc.edu/?p=133) can mean family or community. We chose the name because each agent brings a different skill to a shared task and can ask the others for help.

## Send your first message

On Linux, install Python 3.10 or newer and Docker. Run the following from the repository root. The test uses three MCP sessions and a local Kafka broker. It makes no model calls and needs no provider accounts.

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
sh scripts/brokers.sh kafka
./ayllu check
```

Skip the broker command if Kafka is already running at 127.0.0.1:19092. Once Kafka is ready, look for this line.

```text
kafka OK · codex sent one message · claude and gemini received it
```

Run the dashboard command printed below that line. Open [Team activity](http://127.0.0.1:18787) to see the message in the test room. Each test creates a new room.

## Work on your own repository

Follow the [project setup walkthrough](docs/PROJECT_SETUP.md) to connect a checkout, assign roles, add Qwen or NVIDIA Nemotron, and verify a patch in an isolated Git worktree.

```sh
./ayllu web --broker kafka --room kafka-demo
```

Open [Mission Control](http://127.0.0.1:18787/activity?thread=chaski-lab). Choose a thread, follow the message flow and click a step to read the full event. Refresh runs every four seconds and can be paused.

## Choose your next step

Start with the [three-terminal Kafka sample](docs/KAFKA_TEAM.md). Run `./ayllu sample`, then open each client with `./ayllu connect codex`, `./ayllu connect gemini` and `./ayllu connect claude`.

- [Connect your coding clients](docs/SETUP.md) and ask a local model to coordinate them.
- [Browse the skill library and set a shared token budget](docs/SKILLS.md).
- [Manage missions, sync GitHub issues and export readiness reports](docs/MISSIONS.md).
- [Coordinate agents with Qwen](docs/COORDINATOR.md) and diagnose missing heartbeats.
- [Test the worktree executor](docs/EXECUTOR.md) with a temporary project and an optional local Qwen model.
- [Start an autonomous discussion](docs/AUTONOMOUS.md) with a single MCP request.
- [Run a debate or edit separate Git branches](docs/COLLABORATION.md).
- [Review plans in Mission Control](docs/CLUSTER.md) or [connect another language](docs/ADAPTERS.md).
- [Run a separate recovery queue](docs/RECOVERY.md) with local Qwen and independent reviews.
- [Replay a mission decision and run the evaluation lab](docs/EVALUATION_LAB.md).
- [Use the Rust umbrella crate](crates/ayllu/README.md) for AAP validation and AI Native Protocol bindings.
- [Inspect a voting decision](protocol/aap/SPEC.md) and [convert it with AI Native Protocol](https://github.com/roanbrasil/ai-native-protocol/blob/main/SPEC.md).
- [Find the implementation and tests](docs/STRUCTURE.md).

## License

This repository is open source under the [Apache License 2.0](LICENSE). You may use it commercially. The license does not grant rights to the Ayllu or daath.ai names and logos. Features for organizations, developed separately, may be offered under a commercial license.

[Releases](https://github.com/roanbrasil/ayllu/releases) · [Tags](https://github.com/roanbrasil/ayllu/tags)

[<img src="assets/logo-192.webp" width="34" alt="daath.ai"> Developed by daath.ai](https://daath.ai)
