# Where to make a change

Run commands from the repository root. The ./ayllu launcher dispatches commands through ayllu_core/__main__.py. Import implementation code from the package directories below.

| Change | Location | First check |
| --- | --- | --- |
| Broker delivery, model execution or token accounting | `ayllu_core/runtime/` | `tests.test_workers` |
| Task leases, bidding or recovery | `ayllu_core/coordination/` | `tests.test_cluster`, `tests.test_market`, `tests.test_recovery` |
| Discussions, voting or isolated Git edits | `ayllu_core/collaboration/` | `tests.test_consensus`, `tests.test_collaboration`, `tests.test_engineering` |
| Model ranking and independent checks | `ayllu_core/evaluation/` | `tests.test_collaboration` |
| MCP registration or HTTP endpoints | `ayllu_core/cli/server.py` | `./ayllu smoke` with both brokers and model engines available |
| Dashboard layout | `web/` | Open Mission Control and Activity |
| Rust model integration | `adapters/sinew/` | [Build the adapter](SETUP.md) |
| Kubernetes workloads | `charts/ayllu/` | `helm lint charts/ayllu` |

For a debate, the MCP handler calls the collaboration module. The runtime invokes the model and publishes replies and usage to the broker. The vote stays separate from the evaluation history. Only a verifier can establish that a proposed solution passes its test.

Run `.venv/bin/python -m unittest discover -v` for the default suite. For database tests, follow the [cluster guide](CLUSTER.md). Historical benchmark files live in [results](results/). Runtime data stays under the ignored `.state/` directory.
