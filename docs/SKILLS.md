# Skill library and mission budgets

Open Activity and search **Skill library** for a task such as `handoff`. Expand a result to read the guide or copy its MCP call. The same catalog works from a checkout without a broker.

```bash
./ayllu skills
./ayllu skills --search benchmark
./ayllu skills --show review-patch
./ayllu skills --json
```

Restart existing MCP servers after upgrading. Ask any connected client to call `skill_search(query="handoff")` and then `skill_read(name="ayllu-handoff")`. Only the selected guide enters the conversation. The four built-in role instructions still load at startup. Each additional guide is an English SKILL.md under skills/ with optional client metadata. A guide never grants access or executes commands.

| Task | Guide names without the optional ayllu- prefix |
|---|---|
| Scope and delivery | mission-brief, claim-work, handoff, review-patch |
| Coordination | compact-inbox, recover-stall, candidate-check |
| Inference | token-budget, route-model, private-jury |
| Validation | benchmark, crash-recovery, semantic-drift, release-review |

For a revision request, call `revision_decision(thread="lab", requested="abc1234")` with the real Git ID. Continue on a matching HEAD without requesting another migration. Ask the proposing agent for missing references. Compare different commits in isolation. A plan mismatch and a branch switch are different decisions. No broker message can authorize a branch change, private sign-off or release.

## Share one allowance across managed calls

For an existing Kafka goal, run these commands on the host that holds its state. The numbers are examples. Leaving the limit unset preserves existing behavior.

```bash
./ayllu goal budget --thread lab --room kafka-demo --limit 100000 --reserve 4096
./ayllu goal budget --thread lab --room kafka-demo
```

The budget starts when configured. Previous Activity records remain historical. Changing the limit retains spend and outstanding reservations. Set the limit to zero to pause new managed inference. The monitor warns at 80% or when a requested reservation cannot fit. The reservation is the larger of the configured floor and the largest observed turn for that agent, requested model and task type.

Automatic recommendations, summaries, Qwen triage, operations selection and Kafka mission coordination reserve tokens under the local goal lock. On budget denial, triage and operations fall back to deterministic choices. Automated reviews wait. The current call may consume more than reserved. A budget controls admission between calls on one shared state directory. Separate installations, standalone debates, recovery probes and uninstrumented external sessions have separate accounting.

For a cooperating external client, call `mission_budget` and then `reserve_tokens(thread="lab", model="example")`. Start one turn on `reserved`. On `pending`, reconcile the earlier ticket. On `deferred`, continue non-model work. Pass the returned ticket with the measured inputs, outputs and same model to `report_tokens`. A report without a ticket is historical telemetry only. The allowance settles before broker notification. Do not resubmit a settled ticket if notification fails.

Failed or unmetered calls hold capacity across restarts. Inspect the reservation list locally. Once the process has ended and its usage is independently known, reconcile an abandoned ticket with the actual total.

```bash
./ayllu goal budget --thread lab --settle "$TICKET" --tokens "$MEASURED_TOTAL"
```

Use [usage estimates](COLLABORATION.md#control-context-and-monitor-spend) to inspect price coverage separately.
