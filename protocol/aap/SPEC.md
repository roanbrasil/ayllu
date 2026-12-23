# AAP 0.1 — Ayllu Agentic Protocol

Experimental. This version defines one portable JSON record, `debate.decision`. A consumer can independently recompute the result of a debate without running a model. The chair reports the ballots. A matching tally establishes internal consistency only. It does not prove who voted, whether the proposed change works or whether a human approved it.

## Try the reference implementation

From the repository root, validate the [split vote](split.json) recorded from a local Qwen discussion.

```sh
cargo run --locked --manifest-path protocol/aap/Cargo.toml < protocol/aap/split.json
cargo test --locked --manifest-path protocol/aap/Cargo.toml
```

For a fresh decision, start the broker and both [local models](../../docs/COLLABORATION.md). Run the following commands separately. The first exits with 1 when review is required. The validator accepts a correctly reported disagreement.

```sh
.venv/bin/python debate.py "Should we cap delivery retries?" --aap > decision.json
cargo run --locked --manifest-path protocol/aap/Cargo.toml < decision.json
```

## Contract

Send a single UTF-8 JSON object up to 16 KiB. Consumers reject unknown fields and unsupported versions. The mandatory envelope fields are as follows.

| Field | Meaning |
| --- | --- |
| protocol, version, kind | Exact strings `AAP`, `0.1`, `debate.decision` |
| thread | Nonblank discussion identifier |
| ballots | Ordered array for two or three distinct participants |
| status | `consensus` or `needs_review` |
| verified | Always false |

Each ballot contains a label in order A, B, optionally C, and nonblank agent and model strings. The pair of agent and model identifies a participant within this record. A vote names a participant's revision by label or records ABSTAIN. Missing or null votes indicate no usable vote. Ayllu retains the raw reply in the discussion and exports a null vote for malformed answers.

If every ballot selects the same eligible label, status must be consensus and winner must contain that label. Otherwise status must be needs_review and winner must be null or absent. No outcome grants execution rights. A consumer should retrieve the selected revision from the discussion before submitting a plan for review.

## Boundaries

The [Python producer](../../ayllu_core/collaboration/aap.py) returns the record in the decision field and publishes it as the text of a decision event on the selected broker. Rust validates one record on standard input. Other languages can implement the same checks using [the fixture](split.json). The Rust binary is optional.

[MCP](https://modelcontextprotocol.io/specification/latest/architecture) exposes the debate tool. [A2A](https://a2a-protocol.org/latest/specification/) describes agent discovery, tasks and artifacts. A future A2A binding could carry this record as structured data. This draft implements no A2A binding. Task auctions, verified results and human approval remain separate Ayllu workflows.

## Parent profile

When carried through [AI Native Protocol 0.1](../ai-native/SPEC.md), this record uses the [ayllu/aap/0.1 manifest](../ai-native/aap.json). The bridge validates the original ballots and inherits thread consistency and report-only semantics. A standalone AAP consumer continues to read the original JSON.
