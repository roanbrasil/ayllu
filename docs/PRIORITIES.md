# Ayllu engineering priorities after P0.54

Planning snapshot · 27 December 2026 · 100 proposals · [Budget operation](HANDOFF.md#protect-capacity-for-reviews-127)

These IDs continue the P0 series. The number is the delivery order. Only
the first wave is proposed for immediate work. These are engineering
proposals and experiments, not confirmed defects or release gates. Promote
one item to a mission only after pinning its scope, owner and independent
check. A completed experiment can justify leaving a feature disabled.

The ranking favors preventing false completion and stalled work, then
protecting evidence and controlling spend, then interoperability and
operator experience. Dependencies break ties. Review the order after
each wave using verified throughput, false approvals, minutes blocked
without progress and tokens per verified task. Keep the existing quorum
and the separate human sign-off throughout.

## 1. Reduce correlated decisions and reviewer starvation

[Reviewer ranking](../ayllu_core/coordination/reviewers.py) already considers
availability, cost and load. [Grid verification](../ayllu_core/evaluation/verification.py)
offers paired outcomes. Measure shared mistakes before changing assignments.

| ID | Change | Acceptance check |
| --- | --- | --- |
| P0.55 | Measure correlated reviewer errors | Report shared wrong approvals, shared wrong rejections, pair counts and missing ballots separately on the frozen grid. |
| P0.56 | Rank independent reviewers by error diversity | Shadow the existing router on held-out tasks and report disagreements, wait time and eligibility violations. Exclude authors and owners before ranking. |
| P0.57 | Combine quality, quorum and token views | One mission screen shows the same candidate, sample count, spend and next blocker as the CLI. Label offline metrics separately. |
| P0.58 | Record actual model lineage per verdict | A provider fallback preserves requested and actual model identities. Unknown lineage stays unknown. |
| P0.59 | Detect duplicate reviewer identities | A CLI and its automated worker cannot both count toward quorum for the same seat. |
| P0.60 | Handle an empty independent reviewer pool | When every eligible reviewer is paused, return a named hold and retry condition without assigning a paused reviewer. |
| P0.61 | Protect the oldest waiting review | Under continuous short arrivals, show a bounded wait for an older eligible task without bypassing exclusions. |
| P0.62 | Compare blind first votes with discussion | Freeze private votes before discussion and measure changes against independent results on identical tasks. |
| P0.63 | Detect evidence changes during deliberation | Modify one artifact after the first vote. All decisions bound to the previous artifact set must become stale. |
| P0.64 | Explain the effect of a jury substitution | Preview seats, invalidated approvals, remaining checks and the new round before a permitted rotation. |

## 2. Keep missions moving through real outages

Start in [provider cooldowns](../ayllu_core/coordination/providers.py),
[Guardian](../ayllu_core/cli/guardian.py) and [intervention](../ayllu_core/coordination/intervention.py).
A response to a health probe alone cannot establish delivery.

| ID | Change | Acceptance check |
| --- | --- | --- |
| P0.65 | Detect a healthy heartbeat with a stalled inbox | Advance the producer cursor while holding the consumer cursor fixed. Show the last acknowledged event and overdue duration. |
| P0.66 | Confirm reconnect through a scoped action | A read-only session remains marked limited after a successful inbox read until the required capability is demonstrated. |
| P0.67 | Propagate provider reset times | A weekly quota fixture schedules one probe after the reported reset, with bounded backoff for absent metadata. |
| P0.68 | Coordinate recovery across missions | Two rooms sharing a provider outage issue one health probe per account and window without sharing task contents. |
| P0.69 | Diagnose Guardian service ownership | A manual process and a user service competing for the lock yield a single owner and a safe handoff instruction. |
| P0.70 | Compare service and interactive capabilities | Show differences in executable access and login availability with no paths to credentials or token values in public output. |
| P0.71 | Preserve handoffs across chair restart | Stop after selecting the next owner but before notification. Recovery delivers a single actionable handoff. |
| P0.72 | Audit checkpoint freshness | Reposting the same artifact under another name cannot extend a lease. A changed verified artifact can. |
| P0.73 | Distinguish a long benchmark from a hung worker | A 40-minute benchmark keeps its ticket through incremental evidence. Silence reaches a bounded escalation. |
| P0.74 | Exercise a combined provider outage | Simulate quota exhaustion, an unavailable local runner and one blocked CLI for 24 hours. Bound probes, spend and operator notices. |

## 3. Make the release decision reproducible

[Readiness reporting](../ayllu_core/coordination/readiness.py) and
[recovery](RECOVERY.md) already carry evidence. Test the boundary between
recovery, a new candidate and the decision to release.

| ID | Change | Acceptance check |
| --- | --- | --- |
| P0.75 | Export a portable release evidence bundle | A clean machine can list candidate, plan, checks, independent reviews and unresolved exceptions offline. |
| P0.76 | Verify bundles independently of the running chair | Remove a referenced log or replace a result and require a reproducible verification failure. |
| P0.77 | Bind private sign-off to review scope | A changed security-sensitive file invalidates the prior reference without posting private findings to the room. |
| P0.78 | Explain candidate drift at file level | A dry run lists the changed inputs, invalidated checks and ticket impact without moving the watcher. |
| P0.79 | Prevent competing repins | Two supervisors attempting different candidate changes can commit only one transition from the same generation. |
| P0.80 | Preserve open concerns across candidate changes | Re-pin with a pending dissent. Carry it forward for reassessment while discarding obsolete votes. |
| P0.81 | Classify flaky results across storage backends | Retain the original failure and record reruns on the configured and temporary volumes separately. |
| P0.82 | Prove hard-stop recovery drills actually interrupt work | Record live writer progress before termination and reject a normal exit as crash evidence. |
| P0.83 | Validate rollback against the preceding candidate | Restore the earlier artifact in an isolated environment and verify data readability and service health. |
| P0.84 | Rehearse a complete release hold | Omit one approval, one artifact and one operational check in separate runs. Each must block readiness with a distinct explanation. |

## 4. Bound spend while preserving evidence quality

[Budget reservations](../ayllu_core/coordination/budget.py) use local
transactions. [The token dashboard](../ayllu_core/coordination/token_dashboard.py)
already reports measured usage. Distinguish estimates from reconciled counts.

| ID | Change | Acceptance check |
| --- | --- | --- |
| P0.85 | Forecast recommendation costs for local substitute seats | After rotation, the estimate reflects the local juror's measured client route and removes the outgoing seat. |
| P0.86 | Separate planning from evidence-review spend | A gap investigation and an independent verdict appear under distinct phases with totals conserved. |
| P0.87 | Project the cost of completing the current round | Show remaining peer reviews, recommendations and votes separately, including unknown rates. |
| P0.88 | Bound provider output where supported | Record requested output limits and show explicitly when an adapter cannot enforce them. |
| P0.89 | Reconcile late usage receipts idempotently | A duplicate receipt causes no second debit. Conflicting receipts remain visible for adjudication. |
| P0.90 | Surface aging unconfirmed holds | Show age, route and reconciliation instructions without releasing unknown spend automatically. |
| P0.91 | Compare peak forecasts with rolling percentiles | Replay bursty traffic and report denied calls and overshoot before adopting an alternative estimator. |
| P0.92 | Protect capacity across concurrent missions | Simultaneous local reservations respect an explicitly configured shared pool as well as each mission ceiling. |
| P0.93 | Budget nested delegation | A parent and two children cannot allocate more than the authorized shared allowance during a retry. |
| P0.94 | Account for tokens saved by reuse | Match cache hits to measured prior usage and mark missing baselines unknown. Keep estimates out of settled spend. |

## 5. Extend verification beyond known patches

[Impact selection](../ayllu_core/evaluation/impact.py) currently ranks
two fixed Python suites. [The lab cache](../ayllu_core/evaluation/impact_cache.py)
only reuses exact batches. Preserve those fixtures for regression checks.

| ID | Change | Acceptance check |
| --- | --- | --- |
| P0.95 | Freeze an unseen patch cohort | Register the selection rule and reserve a holdout before exposing outcomes to the ranking code. |
| P0.96 | Discover changed Python modules from a commit pair | Renames, deletions, moves and changes outside functions yield explicit coverage or a fallback. |
| P0.97 | Follow cross-module Python dependencies | Trace a changed utility through two imports to a test while terminating on cycles. |
| P0.98 | Add a Rust impact adapter | Map a changed public type to its workspace dependents and compare selection with Cargo test results. |
| P0.99 | Add a TypeScript impact adapter | A path alias and re-export reach the relevant SDK tests. Unresolved imports require broader validation. |
| P0.100 | Verify test inventory completeness | A deleted or silently skipped required check cannot turn a partial pass into a complete verdict. |
| P0.101 | Weight checks by measured execution cost | Under equal wall-clock budgets compare defect yield against simple check counts and include setup time. |
| P0.102 | Detect order-sensitive failures | Repeat the same suite in reversed and seeded orders. Quarantine inconsistent outcomes before caching. |
| P0.103 | Detect dependency edits without a version change | Modifying a local editable dependency invalidates affected cached batches even when metadata stays fixed. |
| P0.104 | Bound cache storage and concurrent misses | Concurrent identical requests share work. Cleanup meets the configured size ceiling without deleting active writes. |

## 6. Make delivery failures observable across transports

[The local mesh](MESH_AND_GOALS.md) serves live discussion. Kafka carries
the continuous watcher. Test shared delivery properties before extending
mission authority to another backend.

| ID | Change | Acceptance check |
| --- | --- | --- |
| P0.105 | Publish a transport capability matrix | Generate a report from probes for replay, ordering, acknowledgments, payload limits and reconnect on each configured backend. |
| P0.106 | Standardize event identity across bridges | A duplicated message crossing a bridge twice produces one visible action and a duplicate counter. |
| P0.107 | Recover a consumer from a cursor gap | Detect an offset older than retention and require a validated snapshot before advancing. |
| P0.108 | Correlate multicast responses | A two-recipient request lists the missing recipient even after duplicate replies from the first. |
| P0.109 | Limit bytes after serialization | Multibyte content at the envelope limit round-trips. Oversize messages return the measured size and allowed maximum. |
| P0.110 | Preserve the control channel under load | Flood a test room with progress messages and measure cancellation and deadline delivery latency separately. |
| P0.111 | Diagnose poison messages | Repeatedly malformed input reaches a bounded quarantine with redacted reason and does not block subsequent valid work. |
| P0.112 | Reconcile P2P membership after partition | Split and reconnect two local groups. Expired sessions disappear and duplicate identities cannot receive two assignments. |
| P0.113 | Compare Kafka and Chaski under equivalent durability | Publish acknowledgments, retention, hardware, raw samples, tail latency and recovery loss for both systems. |
| P0.114 | Rehearse a controlled transport switchover | Pause writes, reconcile cursors, resume and demonstrate that no assignment or vote was duplicated. |

## 7. Recover distributed work without repeating effects

[The cluster](CLUSTER.md) uses PostgreSQL leases and adapter calls.
Focus on interruption boundaries rather than another coordinator service.

| ID | Change | Acceptance check |
| --- | --- | --- |
| P0.115 | Reconcile uncertain adapter executions | A worker that dies after an effect returns an unknown outcome until an independent status query resolves it. |
| P0.116 | Fence a late coordinator after lease loss | A delayed completion from an old epoch cannot replace the new owner's decision. |
| P0.117 | Validate takeover under clock skew | Shift worker clocks in opposite directions and show that authority follows the store's lease time. |
| P0.118 | Restore a cluster into an empty database | Compare graph, evidence references and pending calls against a pre-backup inventory before resuming workers. |
| P0.119 | Version coordination schema upgrades | A mixed-version deployment either converges on compatible tables or stops before claiming new work. |
| P0.120 | Budget connections per coordinator | Saturate one queue and measure whether health checks and lease renewal retain capacity. |
| P0.121 | Schedule work fairly across rooms | A sustained batch in one room leaves bounded dispatch delay for a second room under a shared worker pool. |
| P0.122 | Drain workers during upgrades | A draining worker takes no new jobs and transfers or reconciles all active calls before exit. |
| P0.123 | Propagate cancellation through dependent jobs | Cancel a parent with running and queued descendants. Record each terminal result and prevent new dependent effects. |
| P0.124 | Reconcile public activity with database state | Interrupt publication after commit and regenerate the missing event without rerunning the underlying job. |

## 8. Keep agent and adapter boundaries explicit

[Adapters](ADAPTERS.md) can run in different languages and inherit runner
permissions. Keep policy enforcement independent of the model's prose.

| ID | Change | Acceptance check |
| --- | --- | --- |
| P0.125 | Define per-adapter environment allowlists | A fixture receives its declared settings and cannot see an unrelated sentinel variable. |
| P0.126 | Declare workspace access by task | A read-only review succeeds with a mounted artifact and fails cleanly when a write is requested. |
| P0.127 | Bind approvals to exact action parameters | Changing a path, target, normalized argument or revision requires a fresh approval. |
| P0.128 | Audit delegated permissions across hops | A subcontract can narrow the parent scope and a widening request is refused before dispatch. |
| P0.129 | Test redaction across every public projection | Synthetic private markers stay out of room events, browser payloads, diagnostics and exported evidence. |
| P0.130 | Generate adapter conformance fixtures | Python, Rust, Go and Node agree on accepted messages and rejection reasons for invalid fields. |
| P0.131 | Report MCP capability mismatches at startup | A missing required operation yields a compatibility report and an explicit reduced capability mode. |
| P0.132 | Compare Rust and Python protocol behavior | Run the same fixtures through both implementations and fail CI on divergent decisions. |
| P0.133 | Make extension negotiation explicit | An unknown optional field survives forwarding and an unsupported required extension fails before execution. |
| P0.134 | Replay an end-to-end contract exchange | Reconstruct invitations, refusals, bids, winner, verification and actual cost without rerunning adapters. |

## 9. Measure local inference and memory quality

Use [routing](../ayllu_core/coordination/routing.py), [memory](../ayllu_core/collaboration/memory.py)
and [the evaluation lab](EVALUATION_LAB.md). Keep semantic suggestions
separate from exact evidence and authorization.

| ID | Change | Acceptance check |
| --- | --- | --- |
| P0.135 | Qualify a replacement local model | A fixed offline suite reports tool schema compliance, verified task results, latency and peak memory before eligibility changes. |
| P0.136 | Bound simultaneous local inference by memory | With two simulated large requests the second queues when measured headroom is insufficient. |
| P0.137 | Handle loss of a remote local-model host | A failed tunnel returns a bounded reason and leaves cloud fallback disabled unless already authorized. |
| P0.138 | Measure routing regret | On a sample, run every eligible model against the same hidden checks and report the gap to the best valid choice. |
| P0.139 | Calibrate bid confidence by task type | Publish reliability bins, sample sizes and a cold-start fallback on an untouched evaluation split. |
| P0.140 | Detect model behavior changes under a stable tag | A changed model fingerprint triggers requalification and separates new results from historical scores. |
| P0.141 | Rebuild embeddings after model replacement | Run old and new indexes side by side, measure retrieval drift and roll back without comparing incompatible vectors. |
| P0.142 | Test memory isolation across similar missions | Two identical prompts under distinct project scopes cannot retrieve each other's private evidence. |
| P0.143 | Propagate source deletion into derived memory | Delete a fixture and verify summaries, indexes and restored snapshots no longer serve its content. |
| P0.144 | Measure context compression losses | A shorter packet preserves the decisive exception, deadline and source reference or falls back to the original. |

## 10. Shorten setup and release diagnosis

Build on [project setup](PROJECT_SETUP.md), [the monitor](../web/monitor.html)
and [CI](../.github/workflows/verify.yml). Favor self-service diagnostics
that leave the actual mission untouched until the operator selects an action.

| ID | Change | Acceptance check |
| --- | --- | --- |
| P0.145 | Add a read-only project preflight | One report lists missing clients, inaccessible plans, broker status and suggested fixes without starting a worker. |
| P0.146 | Preview a mission before enabling it | Display repository, candidate, role assignments, budget and checks. Cancelling the preview creates no active goal. |
| P0.147 | Explain the next blocking condition in plain language | For stale evidence, show the two revisions, responsible role and required action in the same panel. |
| P0.148 | Distinguish activity from verified progress visually | A heartbeat animates presence only. New evidence updates a separate progress timestamp and source link. |
| P0.149 | Show expected completion uncertainty | Display the agent's estimate, last checkpoint and overdue duration. Missing estimates remain unknown. |
| P0.150 | Add an accessible operations view | Keyboard users can inspect a handoff, pause animation and read state changes without relying on color. |
| P0.151 | Validate browser behavior in CI | Exercise light and dark themes, refresh during editing and reconnect failure at desktop and mobile widths. |
| P0.152 | Export a redacted support package | A clean machine can diagnose a failed handoff from versions, timestamps and reason codes without message bodies. |
| P0.153 | Add a clean-install release rehearsal | Install the tagged package in a fresh environment, start a local mission and verify a rollback using documented commands. |
| P0.154 | Publish a reproducible readiness scorecard | Tie each claimed capability to a passing drill, revision and environment. Mark skipped or stale drills as unverified. |
