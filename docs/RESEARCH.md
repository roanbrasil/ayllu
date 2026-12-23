# When should a local coordinator delegate?

The question is whether a local coordinator can reduce remote token consumption per independently accepted change while preserving quality. A second question is whether total work falls after local inference, retries and verification are included.

## Prior work and limits

- [AutoGen](https://arxiv.org/abs/2308.08155) supplies programmable conversation patterns. Ayllu needs a separate decision about when the next turn is worth its cost.
- [MetaGPT](https://arxiv.org/abs/2308.00352) organizes software work by roles and structured handoffs. An editorial correction may need only one worker. Compare fixed staffing with task-specific routing.
- [Multiagent Debate](https://arxiv.org/abs/2305.14325) motivates independent proposals and critique. Agreement alone cannot establish that a patch passes regression tests.
- [MAST](https://arxiv.org/abs/2503.13657) provides failure categories for trace analysis. Use it to explain failures after measuring outcomes. It supplies no price policy for this team.

These sources motivate design choices. None of these citations validates this combination of runtimes, brokers and local coordinator.

## Experiment

Freeze repositories and hidden acceptance tests before routing. Stratify tasks into editorial, implementation and cross-module changes. Run each task with the same tool access and time budget under three conditions.

1. One worker selected by a fixed rule.
2. Three fixed roles with a shared discussion.
3. Local Qwen selecting the smallest team and model tier, with a bounded review round.

Randomize order and repeat across seeds. Keep a single broker and runtime fixed for the quality comparison. In a separate transport experiment replay identical event sequences on each broker, recording missed events, duplicates, restart recovery and p95 latency. Separate warm and cold starts.

Count test passes over all assigned tasks, including timeouts as failures. Report the difference in paired pass rates with a confidence interval and a predeclared acceptable loss. Measure local and remote input, output and cache usage separately by model. Divide all remote tokens including failed attempts by accepted tasks. Mark zero acceptances undefined. Report missing telemetry coverage, latency, rework and local energy alongside token counts. Tokenizers differ across providers. Do not infer money saved from raw counts.

## Pilot

Three scripted MCP clients exchanged messages, requested a plan and requested a summary on each engine and broker pair. The local Qwen calls were real. No remote worker performed a coding task. Each combination ran once. These observations support interoperability only.

In a separate uncapped spelling probe both engines returned the standard tier. The economy override was added and checked in all four combinations. The pilot cannot establish whether routing reduces cost or preserves correctness.

## Local model selection pilot

[Routing results](results/routing-results.json) capture the Chaski and LangChain trial history. Both models passed the first three Python operator repairs. Qwen3 consumed 60 tokens per pass and Qwen2.5-Coder consumed 81. The router selected Qwen3 for a fourth repair, which passed. On the ascending ordering task, Qwen2.5-Coder returned the correct letters inside Markdown fences in all three attempts. The strict JSON verifier rejected those responses. This reveals a format sensitivity that would be hidden by scoring only the letters.

Each fixture repeats a single input. The observations describe those inputs and do not measure general programming skill. The comparison excludes the separate four-call debate. Include its overhead before estimating end-to-end savings.

## Cost of a second ballot

[Free-MAD](https://aclanthology.org/2026.findings-acl.1600/) evaluates single-round debate with a different scoring rule. [PACT](https://arxiv.org/abs/2606.05304) studies compact communication of action state. These motivate two separate tests in Ayllu. The first omits a second ballot when initial choices agree. The second filters the inbox before handing events to a model.

In one local Kafka trial using the [jury example](COLLABORATION.md#run-a-separate-jury), Qwen3 4B and Qwen2.5-Coder 7B supplied proposals. Gemma 3 4B and Llama 3.1 8B agreed. The four calls reported 626 input and 220 output tokens. Replaying the frozen proposals and first ballots and running only the two additional reviews used another 575 input and 86 output tokens. The winner stayed the same. Omitting the second round saved 661 of 1,507 reported tokens on this example. Different tokenizers and the absence of a correctness oracle limit interpretation.

A separate replay of 94 Kafka events, cursors 1101 through 1194, compared full JSON with addressed updates for one client. The compact pages contained 32 unique messages and used 11,362 bytes including the larger retry, compared with 36,122 bytes for the full page. This measures serialized context, not Kafka traffic or inference cost. The source conversation is private.

For a controlled evaluation, pair runs by task, model revision and budget. Score all outputs against hidden tests. Include initial agreement on wrong answers, changed verdicts, timeouts and unpriced records. Report tokens per correct acceptance and false approvals together.
