# AI Native Protocol 0.1

Experimental Ayllu specification · Parent identifier `ai-native/0.1`

A developer needs to carry a team decision from a tool result to an agent and an event stream. The vote must keep the same meaning through each conversion. The application supplies a decision and a list of formats the recipient accepts. The bridge selects a compatible format and checks the decision before and after conversion.

This draft covers reports only. It grants no permission to execute a task, pay a contractor or approve a change. It defines no network service.

## Try it

Run from the repository root with Rust and the Ayllu Python environment installed.

```sh
cargo build --locked --manifest-path protocol/ai-native/Cargo.toml
bin=protocol/ai-native/target/debug/ayllu-ai-native
"$bin" pack mcp@2025-11-25 < protocol/aap/split.json |
  "$bin" bridge mcp@2025-11-25 a2a@1.0 |
  "$bin" unpack a2a@1.0
cargo test --locked --manifest-path protocol/ai-native/Cargo.toml
.venv/bin/python protocol/ai-native/check_bridge.py
```

The result contains the original split vote. Status remains `needs_review` and verified remains false. Replace the sample with a [decision from a live debate](../aap/SPEC.md) to process a different vote.

## 1. Roles and scope

| Role | Responsibility |
| --- | --- |
| Parent | Defines the envelope, compatibility rules and report-only semantics |
| Child profile | Names an operation and adds limits, required capabilities and domain validation |
| Adapter | Checks the native record and returns its thread identifier |
| Binding | Maps the envelope into a particular application data format |
| Host | Discovers peers, authenticates them, authorizes access and handles delivery and retries |

The first child is [AAP 0.1](../aap/SPEC.md). Its standalone JSON remains valid without this layer. MCP and A2A retain their own specifications. Kafka and Chaski carry data. A binding here covers only the indicated part of each system.

## 2. Parent and child compatibility

A host MUST register a local adapter and load a [profile manifest](aap.json) before processing input. A manifest contains no executable code. It MUST carry exactly these six fields.

| Field | Requirement |
| --- | --- |
| parent | Exact supported parent identifier |
| profile | Nonempty versioned child identifier matching the adapter |
| operation | Nonempty operation matching the adapter |
| max_bytes | Positive integer up to the smaller of 65,536 and the adapter limit |
| requires | Ordered list of additional capabilities matching the installed adapter |
| bindings | Nonempty subset of the binding identifiers in section 4 |

The effective requirements are `thread` and `report-only`, followed by the child requirements in order, dropping duplicates after their first occurrence. A child cannot remove inherited requirements. AAP adds `aap.tally`, limits the native decision to 16,384 bytes and delegates validation to the existing AAP verifier.

A host MUST reject an unknown parent, unsupported profile, missing capability or unsupported mandatory field. Versions match exactly. A new parent revision requires an explicit mapping, updated tests and a manifest targeting that revision. A host MUST NOT silently relabel an older message. Migration can fail when the target cannot preserve the source semantics.

## 3. Selection and adaptation

1. Obtain an ordered list of acceptable bindings and the recipient's supported capabilities from the host. The Rust library exposes `Profile::negotiate`. The CLI assumes local capabilities and uses the supplied comma-separated order. It does not probe remote peers.
2. Reject the operation if any effective requirement is missing. Select the first offered binding present in the child manifest. Reject an empty intersection.
3. Check the native size and validate the child payload. Extract its nonblank thread. Reject invalid input before converting it.
4. Wrap it in the parent envelope. Validate the output again under the selected binding.
5. On receipt, check the expected binding, envelope and child. Reject mismatched thread identifiers. When bridging, decode the source first and repeat selection and validation for the target. No lossy fallback is permitted.

The JSON envelope contains exactly the following fields. Object key order has no meaning. The example shows the contents of an A2A data part.

```json
{
  "data": {
    "parent": "ai-native/0.1",
    "profile": "ayllu/aap/0.1",
    "operation": "debate.decision",
    "binding": "a2a@1.0",
    "requires": ["thread", "report-only", "aap.tally"],
    "thread": "discussion-42",
    "data": {
      "protocol": "AAP", "version": "0.1", "kind": "debate.decision",
      "thread": "discussion-42",
      "ballots": [
        {"label":"A","agent":"local","model":"alpha","vote":"B"},
        {"label":"B","agent":"local","model":"beta","vote":"A"}
      ],
      "status": "needs_review", "winner": null, "verified": false
    }
  }
}
```

## 4. Binding rules

Every record is UTF-8 JSON of at most 65,536 bytes including its wrapper. Serializers MAY change whitespace and object key order. Applications that require byte identity must use another profile.

| Identifier | Exact output of this adapter |
| --- | --- |
| `mcp@2025-11-25` | [Tool result](https://modelcontextprotocol.io/specification/2025-11-25/server/tools) containing structuredContent and a single text content item. The text duplicates the envelope using the Rust encoder's compact sorted JSON. Conflicting copies fail. |
| `a2a@1.0` | [A2A Part](https://a2a-protocol.org/latest/specification/) with the envelope in data |
| `kafka-value@1` | Envelope serialized as the record value |
| `chaski-payload@1` | Envelope object for the event payload |

The last two version numbers refer to these application mappings. The host supplies topic, partition, event ID, stream and other delivery metadata. The CLI does not publish messages. The MCP and A2A mappings are deliberately narrow subsets. Other valid protocol messages can fall outside them.

## 5. Failure and conformance

The CLI returns one record on stdout on success. Errors return a nonzero status and a diagnostic on stderr. Typical categories include unsupported_parent, unsupported_profile, missing_capability, no_common_binding, envelope_mismatch, conflicting_content, invalid_decision and thread_mismatch. No failure authorizes execution.

To add a child, implement a local validator returning the thread, declare its profile in a manifest, and load it through `Profile::load`. Test every supported binding in both directions, a missing parent capability, a mismatched version and an invalid native payload. The independent example child in [the Rust tests](src/lib.rs) demonstrates this without importing AAP rules into its validator.

## 6. Related work and design decisions

- [Agent Network Protocol's meta-protocol](https://github.com/agent-network-protocol/AgentNetworkProtocol/blob/main/06-anp-agent-communication-meta-protocol-specification.md) describes selection among protocols and profiles. This project uses the identifier ai-native to avoid overloading ANP.
- [AI Agent Interoperable Protocol Framework](https://datatracker.ietf.org/doc/html/draft-zahed-agent-comm-framework-01) is an Internet-Draft discussing a layered suite. Its publication as a draft does not imply IETF endorsement.
- [A survey of agent interoperability protocols](https://arxiv.org/abs/2505.02279) compares MCP, ACP, A2A and ANP. It provides context for their different responsibilities.
- [IBM ContextForge](https://github.com/IBM/mcp-context-forge) illustrates gateway and registry integration. Ayllu's experiment is narrower. It tests whether a portable decision survives a change of representation and still satisfies its parent and domain rules.

This is a project draft. It makes no claim of novelty, external adoption or full conformance to any third-party protocol.
