# Run a distributed Ayllu team

Use the cluster when multiple coordinators need to share a queue. PostgreSQL holds the authoritative task graph, leases, adapter requests, reputation and evaluation runs. Chaski or Kafka carries the public activity log. The original single-process commands still use the local journal.

## First plan

Start in the repository root with Python 3.10+, Go 1.18+, Node.js, Ruby, Docker and a working Chaski endpoint. The default endpoint is http://127.0.0.1:18087. See the [broker setup](SETUP.md) for local containers.

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
AYLLU_EMBED=off bash scripts/launch.sh
```

The launcher starts a local PostgreSQL container on loopback port 15439, two coordinators, a Go agent, a Node.js agent, a schedule monitor and [Mission Control](http://127.0.0.1:18788). It restarts an exited process after a 13-second delay. Leave this terminal running. In another terminal check for four live nodes and submit a batch.

```sh
./ayllu fleet status
./ayllu fleet batch examples/batch.json > .state/preview.json
cat .state/preview.json
./ayllu fleet submit .state/preview.json
```

Select the plan in Mission Control. The two independent steps can run together. The integration step waits for both verified results. Its adapter receives those artifacts in payload.upstream keyed by step ID. The example adapter fixes only the supplied comparison operator. It does not merge source files. Retrieve the artifacts with `./ayllu fleet results PLAN_ID`.

Stop the launcher with Ctrl+C. The database volume and .state/cluster.env persist. Keep the password file local. Do not run two launchers for the same demo.

## Plan with a model

For an explicit workflow, use the registered skill in each instruction. Separate parallel goals with `||` and successive groups with `then`, `depois` or `->`. Ayllu compiles the dependencies locally when each instruction names exactly one live skill.

```sh
./ayllu fleet plan 'boundary API || boundary batch then boundary gateway'
```

For free-form goals, start Ollama and install the model selected by AYLLU_MODEL. OLLAMA_HOST selects the local model endpoint. AYLLU_THREADS optionally limits CPU threads in the LangChain runner.

```sh
./ayllu fleet plan 'Fix the boundary comparisons in the API and batch jobs, then align the gateway' > .state/proposal.json
```

Review the proposed steps and add the project-specific payload to each before submission. The model can suggest goals and acceptance tests. Its proposed commands and payloads are discarded. A plan can have at most 12 steps. Every dependency must point to an earlier step, every ID must be unique and each skill must have an active participant. For deterministic decomposition or when inference is busy, use batch as shown above.

Append `--cluster` to the arguments of an Ayllu MCP server and restart the client. Try these prompts in order.

1. “Use discover_agents to list current skills.”
2. “Use plan_tasks to propose the smallest set of boundary changes. Show the dependencies.” Alternatively, “Use plan_batch with the fields of examples/batch.json.”
3. “Use submit_plan with the reviewed steps and their source payloads.”
4. Open [Mission Control](http://127.0.0.1:18788), expand the pending plan, inspect every payload and dependency, then approve or decline the entire plan.
5. “Use fleet_status and plan_results to check completion and show verified artifacts.”

Each submission creates a new plan. MCP submit_plan waits for review. The operator CLI starts work immediately with submit. Use review instead to require the same dashboard decision. The MCP client never supplies executable command lines. Only run locally trusted adapters and verifiers.

## Separate hosts

Use a PostgreSQL database shared by the participating hosts. Supply AYLLU_DATABASE_URL through your environment and configure CHASKI_URL or KAFKA_BOOTSTRAP for the shared broker. Use the same room and broker on every process. The defaults below use Chaski and the studio room. For Kafka add `--broker kafka` to every command, including the dashboard and MCP clients.

```sh
./ayllu fleet init
./ayllu fleet coordinator north
./ayllu fleet coordinator south
./ayllu fleet agent go
./ayllu fleet agent node
./ayllu fleet monitor
./ayllu web --cluster --port 18788
```

Run init once before starting the other commands in separate processes. Skip scripts/cluster-db.sh and scripts/launch.sh when using a managed database. Coordinators must have identical verifier commands and matching verifier versions. Agents only need their own adapter command. Select a trusted configuration with --config. Each agent advertises its skills and review capabilities on startup. No agent command is read from the shared registry. Use a unique name per node in each room. Read the [adapter protocol](ADAPTERS.md) to add a new runtime.

## Recovery boundaries

A coordinator claims a ready job with a PostgreSQL row lock and renews its lease every three seconds. A takeover becomes possible after 12 seconds without renewal. Each claim increments an ownership counter. Stale owners cannot update the checkpoint. Registry entries also expire. An active job uses the participant list captured at its start.

An agent claims a durable request once. A replacement coordinator can retrieve the answer already in the database. When the deadline passes before the agent takes the request, the request expires and the job goes to the next bidder. When an execution may have happened but no answer was recorded, the job becomes uncertain. Reconcile its side effects manually before submitting replacement work. Dependent jobs become blocked after a failed, uncertain or blocked prerequisite. For a paused verifier, restore its availability and run `./ayllu fleet retry JOB_ID`.

Only use idempotent actions. Public events can repeat around a crash. The local demo uses one database and one host. Database availability, broker availability and durable backups remain operator responsibilities. The database contains task inputs and outputs. Use a trusted network and restrict database access. Rooms group work and do not provide tenant isolation.

## Continuous evaluation

```sh
./ayllu fleet eval
./ayllu fleet schedule 86400
./ayllu fleet schedule 0
```

These commands run a suite now, schedule one daily starting a day from now, and disable future runs respectively. The monitor must stay running for the schedule to fire. It polls every 15 seconds. A PostgreSQL advisory lock prevents simultaneous suites for the same room. The monitor marks abandoned runs interrupted after the lock is released.

The suite runs the local order, reverse and patch fixtures against AYLLU_MODEL and AYLLU_PEER. Mission Control reports elapsed time, measured tokens and the verifier result. A missing count stays unknown. Provider errors, interruptions and timeouts do not establish that the answer was incorrect. See the [evaluation limitations](COLLABORATION.md).

## Reproduce the tests

```sh
AYLLU_TEST_DB=1 .venv/bin/python -m unittest
.venv/bin/python examples/failover.py
```

The integration tests use dedicated rooms. The failover drill starts two coordinators and two agents, kills the current owner during execution, and checks that its replacement finishes the dependent plan with one execution per step. The drill requires both brokers, PostgreSQL and the compiled Go worker. It leaves the generated room history available for inspection.

## How a decision travels through the fleet

Run `./ayllu fleet review examples/plan.json` and open Mission Control. While the plan waits for review, no coordinator can claim it. The first decision applies to the whole plan. Declining it is final. Submit a new plan to change the scope. The dashboard trusts the local machine and has no user accounts. Keep it on loopback. A process with database access or operator CLI access can submit work directly.

Select an executed step to see the Contract Net ranking. The score is (verified passes + twice the bid confidence) / (verified attempts + 2). A bidder may return `"requires":["source"]` for a top-level payload key. The manager excludes proposals with missing or malformed requirements. On equal scores it prefers fewer context items, then sorts by agent name. The selected agent can differ from the top bidder if the first attempt fails.

Ask an MCP client to call `recall_verified(kind="boundary", search="gateway")`. The shared PostgreSQL history returns the ten most recent accepted jobs whose goals contain the search text. Each artifact preview is limited to 4,000 characters. Treat previews as data. All agents with access to the room can read these results.

## Compare local models

```sh
./ayllu fleet route patch
./ayllu fleet run-best patch
```

The first command ranks local models without inference. The second runs the selected model on the patch fixture and records the outcome. MCP exposes the ranking as recommend_model. The three supported tasks are order, reverse and patch. Planning and external coding clients keep their configured models.

For each task, the last 30 days of completed checks contribute to (passes + 1) / (attempts + 2). Errors and timeouts count as unsuccessful attempts. Interrupted checks are excluded. Ties favor more observations, then lower average latency. A model without evidence starts at 0.5. Inspect the sample counts before trusting a small difference.

## Kubernetes workers

Build the image from the repository root. The chart starts two coordinators and one Node.js worker. It includes the Ruby verifier. The dashboard and MCP clients run separately. Supply an existing PostgreSQL database and a reachable Chaski or Kafka broker. Prepare a Kubernetes Secret named ayllu-db containing the AYLLU_DATABASE_URL key in the release namespace.

```sh
docker build -t ayllu:dev .
kind load docker-image ayllu:dev --name YOUR_CLUSTER
helm upgrade --install demo charts/ayllu --wait
kubectl exec deployment/demo-node -c fleet -- python -m ayllu_core fleet status
kubectl exec deployment/demo-node -c fleet -- python -m ayllu_core fleet submit examples/plan.json
```

For a remote cluster, publish a versioned image to your registry and set image accordingly. Override coordinators, room, chaskiURL or databaseSecret as needed. For Kafka use `--set broker=kafka --set kafkaBootstrap=kafka:9092`. Pass matching broker and room flags to CLI commands. Use a short lowercase release name so pod names fit the 64-character registry limit.

The chart uses soft placement across hosts. A single worker limits capacity. Use a distinct registered name and configured adapter for each additional worker. Database replication, broker availability and failover between hosts remain infrastructure responsibilities.

## Search accepted work by meaning

In a cluster MCP session, ask “Call recall_verified with kind boundary, search inclusive threshold and semantic true. Show the goal, score and method for each result.”

The search compares up to 50 recently accepted goals from that room and task kind. Only the query and short goal descriptions go to local Ollama. The response includes up to ten artifact previews. Scores measure similarity, not correctness. The embedding and keyword methods have different scales. Keyword matching takes over if the model is disabled, unavailable or returns invalid vectors. Omit semantic to keep substring search.
