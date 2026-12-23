<img src="assets/ayllu.png" alt="Ayllu" width="120">

# Ayllu

Share a development discussion across Codex, Claude Code and Gemini CLI. A local Ollama model suggests assignments. Each client decides when to read and reply.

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

## Choose your next step

Start with the [three-terminal Kafka sample](docs/KAFKA_TEAM.md). Run `./ayllu sample`, then open each client with `./ayllu connect codex`, `./ayllu connect gemini` and `./ayllu connect claude`.

- [Connect your coding clients](docs/SETUP.md) and ask a local model to coordinate them.
- [Start an autonomous discussion](docs/AUTONOMOUS.md) with a single MCP request.
- [Run a debate or edit separate Git branches](docs/COLLABORATION.md).
- [Review plans in Mission Control](docs/CLUSTER.md) or [connect another language](docs/ADAPTERS.md).
- [Inspect a voting decision](protocol/aap/SPEC.md) and [convert it with AI Native Protocol](https://github.com/roanbrasil/ai-native-protocol/blob/main/SPEC.md).
- [Find the implementation and tests](docs/STRUCTURE.md).

[Releases](https://github.com/roanbrasil/ayllu/releases) · [Tags](https://github.com/roanbrasil/ayllu/tags)

[<img src="assets/logo-192.webp" width="34" alt="daath.ai"> Developed by daath.ai](https://daath.ai)
