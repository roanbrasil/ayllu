# Evaluation lab

Run these commands from the Ayllu repository after installing the Python dependencies. Only commands marked `--live` contact a broker or model. None casts a ballot or authorizes deployment.

## Replay a decision (#40)

```sh
./ayllu lab verify examples/lab/mission.json
./ayllu lab export --thread chaski-lab --room kafka-demo > mission.json
./ayllu lab verify mission.json
```

The fixture returns `hold` because one ballot is missing. Export reads the last atomically saved snapshot without polling the broker. A replay describes that snapshot only. Check live status separately.

The `ayllu-mission/1` body binds a commit, source fingerprint, review round and optional operations run to the `all-three/1` policy. It records check results, blocker references, eligible reviewers, independent recommendations, approval ballots and resolved or open objections. Recommendations apply to the candidate across ballot rotations. Every ballot must record its actual round and revision. Legacy ballots without this provenance require fresh review. Generated recommendations do not count. The AAP debate format remains unchanged.

SHA-256 references replace private text and local paths. Only operators with the original state can inspect that evidence. Verification checks internal consistency and exact reference coverage. A party able to rewrite the entire record can recalculate the digest. Keep the original digest independently. The verifier cannot authenticate origin or establish that a check was truthful.

## Score frozen patches (#41)

```sh
./ayllu lab demo
work=$(mktemp -d)
./ayllu lab freeze "$work/visible" > "$work/manifest.json"
printf '%s\n' '{"p1":true,"p2":true,"p3":false,"p4":false}' > "$work/votes.json"
./ayllu lab seal "$work/visible" "$work/votes.json" > "$work/sealed.json"
pin=$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["digest"])' "$work/sealed.json")
./ayllu lab score "$work/visible" "$work/sealed.json" --digest "$pin"
```

For a blind trial mount only the visible directory read-only in a separate agent environment. Keep the evaluator source, manifest, votes and seal outside it. Record the digest independently before scoring. These public calibration cases cannot establish generalization to unseen code. The evaluator rejects unexpected files, symlinks, missing verdicts and edited fixtures. It tests the original functions corresponding to the frozen sources and never executes submitted files.

All four patches pass visible checks. Three hidden trials per patch identify an inclusive fix, two incorrect boundaries and one alternating result. Rejected patches are scored too. Inconclusive labels are reported separately and excluded from both denominators. Divide false approvals by approved labelled patches to measure risk among approvals, and by all incorrect patches to measure missed defects.

## Measure message limits (#42)

```sh
./ayllu lab messages --budget 16384
./ayllu lab messages --budget 16384 --live
```

The first command serializes a fixed six-message transcript. The second creates six unique test rooms on configured Kafka and Chaski servers and verifies each accepted event by reading it back. Broker retention applies. The compact arm allows 40 words, the bounded arm 512 words and the reference arm sends content digests with local lookup. The existing chat and event byte caps apply. Each arm has the same cumulative envelope budget. Rejected messages are never shortened or retried. Transport failures abort the experiment.

A local live run with default caps produced these application payload sizes. The byte counts include JSON wrappers and exclude network framing and artifact transfer.

| Broker | Compact | Bounded | References |
|---|---:|---:|---:|
| Kafka | 601 B | 3,813 B | 1,332 B |
| Chaski | 773 B | 4,243 B | 1,848 B |
| Rejected per broker | 4 | 1 | 0 |

Each reference caused a separate local artifact read. Read bytes are reported separately. Zero tokens means the replay invoked no model. The arms delivered different amounts of information, so these totals alone cannot establish token savings.

## Compare panel errors (#43)

```sh
./ayllu lab panels examples/lab/panels.json
```

Supply one row per unique frozen task with a verified boolean correctness label and both panel results. Use the fixture as the JSON template. Hold the three seat identities and their order fixed across tasks. The copies arm repeats one model. The mixed arm uses three families. Record parallel elapsed milliseconds and total local and remote tokens for each panel. Enter null for unavailable token counts or abstaining votes.

Unanimity requires three affirmative votes. Coverage is the share with all votes present. A missing vote prevents acceptance. Pairwise phi uses error indicators on jointly observed votes. Undefined correlations and zero denominators return null. A missing usage sample makes the corresponding total per correct acceptance unknown. All attempts contribute to known costs.

The fixture enumerates eight equally frequent vote combinations on incorrect patches. The repeated votes have error correlation 1 and the independent votes 0. The paired delta is mixed minus copies. These are estimator checks, not provider measurements. No weights are trained. Intervals use 500 deterministic percentile bootstrap draws by task, preserving paired results. Undefined draws are counted and excluded from quantiles. Small examples have limited statistical power.

## Compare software review policies (#39)

Use one frozen mission snapshot for every policy. Select a single reviewer before inspecting outcomes. The command reads JSON locally, prints hypothetical results and has no release authority.

```sh
./ayllu lab compare examples/lab/mission.json --judge codex
./ayllu lab compare examples/lab/mission.json --judge codex --supplement examples/lab/opinion.json
./ayllu lab compare examples/lab/mission.json --judge codex --supplement examples/lab/reproduced.json
```

The fixture contains two affirmative reviews with Gemini absent. The two optional files model different responses from that missing seat. Each supplement references the exact snapshot digest. Every response must match the candidate, run, revision and round. A supplement can only fill missing seats. Recommendations and historical objections never become ballots.

| Policy | Required evidence after all recorded checks pass | Missing | Opinion against | Reproduced failure |
|---|---|---|---|---|
| Tests only | At least one check | Pass | Pass | Pass |
| Single | Named reviewer says yes | Pass | Pass | Pass |
| Majority | Two affirmative reviews | Pass | Pass | Pass |
| Unanimity | All three say yes | Hold | Hold | Hold |
| Evidence veto | Three responses, at least two yes and no substantiated objection | Hold | Pass | Hold |

Every arm holds for missing or failed checks. An explicit abstention counts as a response without adding an affirmative review. Only a negative response with a matching failure report, an artifact digest and a different eligible reviewer recorded as reproducing the failure can exercise a veto. The lab checks the structure of these claims. It does not retrieve the artifact or authenticate its author.

The hypothetical outcomes isolate aggregation rules. Mission blockers and unresolved dissent are reported separately. The actual release rules still apply. To compare a local mission, replace the example file with the result of `ayllu lab export` and omit the synthetic supplements.

## Run the local model pilot

With the three models listed below already installed in Ollama on loopback, run the pilot from the repository root. Supply a new private output directory.

```sh
.venv/bin/python -m ayllu_core.evaluation.local_review /tmp/ayllu-pilot-01
./ayllu lab panels /tmp/ayllu-pilot-01/panels.json
```

The runner makes 24 serial local calls. It compares three Qwen seats with a panel of Qwen, Gemma and Llama, using a different seed per seat. Each sees the same four public Python patches. The runner stores per-call usage and model digests in `calls.json`, seals all six sets of answers, then scores the patches. The alternating result is excluded from quality metrics. Aggregate cost and time include that case. Configure `AYLLU_RATES_JSON` using local/model keys and input and output USD per million tokens to estimate local costs. Unpriced models show null.

### Pilot observation

| Local Ollama tag | Calls | Correct on labelled cases | Input | Output | Total seconds | Load seconds |
|---|---:|---:|---:|---:|---:|---:|
| qwen3:4b-instruct-2507-q4_K_M | 16 | 12/12 | 1152 | 144 | 284.22 | 280.92 |
| gemma3:4b | 4 | 2/3 | 309 | 24 | 113.62 | 112.63 |
| llama3.1:8b-instruct-q4_K_M | 4 | 2/3 | 296 | 28 | 65.71 | 6.67 |

Both panels accepted the valid fix and rejected the two defects under unanimity. They consumed 702 and 708 tokens respectively for the three labelled patches. Repeat calls on the same three patches do not establish model superiority. Shared machine load and model loading dominate these timings. The included [paired results](../examples/lab/local-pilot.json) support offline replay.

## Run a cross-provider pilot (#111)

Use this command only when you want to spend local compute and subscription
quota. Start Ollama with the Qwen and optional Llama tags listed below
installed. Sign in to Codex with ChatGPT and Claude with a first-party
Claude session. Use a new output directory for each run.

```sh
./ayllu lab live-panel --live --local-standby /tmp/ayllu-panel-01
./ayllu lab panel-replay /tmp/ayllu-panel-01
```

The first command sends the four fixed Python snippets in one batch per
seat, rotating their order. Each seat receives the same requirement without
the oracle or other votes. The worker processes run in temporary directories
with an environment allowlist excluding API keys. A failed login check
prevents a model call. The experiment uses CLI subscription sessions and
does not manage account spending settings. It is separate from the Guardian
token budget. No task data from a live mission is used.

A seat must return four booleans. A failed call leaves a missing seat.
With `--local-standby`, only an unavailable or invalid Codex response
triggers one attempt using Llama. The alternate panel has separate metrics.
Even a successful alternate panel leaves the original panel incomplete.
No result counts toward a mission quorum.

The run saves each call summary and sealed vote before scoring. Replay checks
the fixed files, prompt digests, order and seals and recomputes the metrics
without inference. Keep the directory private. Digests support consistency
checks and cannot authenticate the author.

### Observed pilot

| Seat | Correct on stable cases | False approvals | Reported input | Output | Elapsed ms |
| --- | --- | --- | --- | --- | --- |
| qwen3:4b-instruct-2507-q4_K_M | 3/3 | 0 | 162 | 7 | 137 |
| Codex | unavailable | unknown | unknown | unknown | 517 |
| llama3.1:8b-instruct-q4_K_M | 2/3 | 1 | 164 | 10 | 9755 |
| claude-haiku-5-5 | 3/3 | 0 | 2 | 283 | 2838 |

The Codex app server could not initialize on a read-only filesystem.
Llama approved the strict inequality at the inclusive boundary. Both
majority and unanimity on the alternate panel classified all three stable
cases correctly. The alternating patch remained inconclusive. Qwen and
Claude individually matched the panel. This pilot does not establish a
quality gain, an equal-budget comparison or production readiness.

Calls took 13,247 ms in total including startup and authentication.
Claude also reported 3,743 cache-read and 5,427 cache-write input tokens.
Those counters are recorded separately from the ordinary input total.
Usage definitions differ across providers. Missing counts and unpriced
calls are unknown. A dollar estimate requires operator-supplied local
rates and does not represent a subscription invoice.

## Compare two local juries on 100 tasks (#113)

Replay the [recorded observations](../examples/lab/grid-113) without model calls.

```sh
./ayllu lab grid examples/lab/grid-113
```

For a fresh experiment, install the three tags below in local Ollama.
Use a new directory. The live command sends 600 sequential generation
requests to loopback. It does not use a broker or a mission budget.

```sh
./ayllu lab grid --live /tmp/ayllu-grid-new
```

Each of ten integer transformations is paired with ten Boolean predicates.
All 100 resulting specifications differ on at least one input. The domain
contains the integers 0 through 127. Each candidate passes two visible
examples. The remaining 126 inputs determine its hidden result. Fifty
candidates use the reference predicate and fifty contain a deliberate
mutation. This is a structured synthetic benchmark with related tasks.
The model supplies only a Boolean opinion. Ayllu never runs generated code.

Three seats use `qwen3:4b-instruct-2507-q4_K_M`. A separate panel uses
that Qwen tag, `gemma3:4b` and `llama3.1:8b-instruct-q4_K_M`, in that
order. Each seat uses a different seed from 41 through 46, a shuffled task
order, temperature 0.3 and a 32-token generation cap. Invalid opinions
are inconclusive. Replay validates the case digest, call order, recorded
model identities and observation digest. These checks do not authenticate
the origin of files.

### Observed decisions

| Panel | Rule | Correct decisions | Valid accepted / 50 | Defects accepted / 50 | Valid rejected / 50 | Tokens per valid acceptance |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Qwen copies | Majority | 62 | 14 | 2 | 36 | 2,596 |
| Qwen copies | Unanimity | 62 | 13 | 1 | 37 | 2,796 |
| Mixed | Majority | 68 | 37 | 19 | 13 | 972 |
| Mixed | Unanimity | 62 | 13 | 1 | 37 | 2,766 |

Every seat returned 100 valid opinions. Majority and unanimity reuse the
same votes. The mixed majority accepted 23 more valid candidates than the
homogeneous majority but also accepted 17 additional defects. Llama alone
had 71 correct decisions and accepted 20 defects. The same defective
candidate, T14, passed both unanimous panels. At x = 7, y = 17 and the
remainder modulo 13 is 4. The candidate accepts equality while the
specification requires a remainder strictly greater than 4.

Pairwise error phi ranged from 0.915 to 1.000 among copies and from
−0.260 to 0.319 among mixed seats. The paired unanimity false-approval
difference was zero. Bootstrap intervals in the JSON resample tasks and
do not capture dependence across related templates or repeated model runs.

The copies used 36,342 tokens and the mixed jury used 35,955, a difference
of 387 tokens (1.06%). Tokenizers differ. The serial runs took 34.15 and
65.62 seconds, including 2.94 and 23.08 seconds of reported loading time.
Local rates were unavailable. To estimate USD, configure `AYLLU_RATES_JSON`
with input and output rates per million for each `local/<tag>`. A missing
rate leaves the panel estimate unknown.

Under the recorded seat order, stopping once a unanimous decision became
inevitable would have skipped 20,601 tokens for copies and 19,817 for the
mixed panel. These are projections from full ballots. All calls actually
ran. Early stopping would also remove evidence needed to measure shared
errors. This experiment does not change live approval policy.

## Risk-based voting and executable vetoes (#115)

Replay the previous 600 opinions without inference, live ballots or deployment.

```sh
./ayllu lab risk examples/lab/grid-113 --critical-percent 50 --probes 4
./ayllu lab risk examples/lab/grid-113 --plan examples/lab/risk-plan.json --probes 16
```

Use the [example plan](../examples/lab/risk-plan.json) as a template. A plan
must match the case digest and classify every task exactly once as
`operational` or `critical`. Without a plan, the replay assigns criticality
by a fixed hash of the task ID within each transformation group. The
percentage ranges from 0 to 100 in steps of ten. This retrospective experiment
uses synthetic risk levels independent of votes and outcomes. It cannot
establish how accurately an operator or agent assesses business risk.

All policies require three Boolean responses. A missing response holds the
decision and is counted separately. Majority requires two yes votes.
Unanimity requires three. Adaptive voting requires unanimity for critical
tasks and majority for operational tasks.

The archived ballots contain no proposed counterexamples. For a majority
or adaptive veto, a dissenting vote triggers executable checks on an
otherwise passing decision. Adaptive audit checks every proposed approval,
including unanimous ones. The verifier evaluates up to 1–16 additional
inputs in a fixed order derived from the task ID, excluding both visible
examples. It compares the packaged candidate against a separately written
predicate on the same transformed input. The first mismatch blocks the
approval and records the input and both Boolean outputs. The verifier does
not consume the stored correctness label. Its inputs are drawn from the
same finite domain used for final scoring. This is a bounded test of known
specifications, with no separate generalization sample.

### Results on the mixed jury

All rows use 50 valid and 50 defective candidates. The adaptive rules
assign 50 tasks to each risk tier. The four-probe cap applies per checked
candidate. Probe totals count actual comparisons and exclude model calls.

| Rule | Defects approved | Valid rejected | Probes |
| --- | ---: | ---: | ---: |
| Majority | 19 | 13 | 0 |
| Unanimity | 1 | 37 | 0 |
| Adaptive | 10 | 26 | 0 |
| Majority with dissent checks | 14 | 13 | 160 |
| Adaptive with dissent checks | 8 | 26 | 78 |
| Adaptive with all approvals checked | 7 | 26 | 132 |

T14 passed both unanimous panels. A check triggered only by dissent never
examines it. The broader audit reproduced the defect with x = 98. The
remainder is 4, so a strict comparison returns false and the submitted
inclusive comparison returns true.

Raising the adaptive audit limit from four to sixteen reduced false approvals
from seven to two and increased comparisons from 132 to 472. All 26 false
rejections remained. Checking approvals cannot recover a valid candidate
the jury already rejected. Compare verification costs and the impact of
both errors before choosing a policy. Live release rules remain unchanged.

## Independent checks on rejected candidates (#117)

Run the offline appeal experiment against the same archived ballots.

```sh
./ayllu lab risk examples/lab/grid-113 --plan examples/lab/risk-plan.json \
  --probes 16 --appeal-probes 128 > /tmp/appeals.json
```

Omit `--appeal-probes` to preserve the original report. Each panel's
`appeals.split` reviews divided rejections from `adaptive_audit`.
`appeals.all` also reviews unanimous rejections. These are alternative
experiments. Missing ballots stay on hold and executable vetoes stand.
Each review compares the candidate against the independent predicate in
a deterministic order, including visible examples, stopping at the first
counterexample. A clean run reverses the rejection in simulation only.
Labels are used for scoring after the decision.

The mixed panel started with two defective approvals and 26 valid
rejections after 472 approval checks. The table counts additional checks.

| Scope | Input cap | Reviewed | Valid recovered | New defective approvals | Additional checks |
| --- | ---: | ---: | ---: | ---: | ---: |
| All | 16 | 66 | 26 | 6 | 652 |
| All | 64 | 66 | 26 | 2 | 2,052 |
| Split | 128 | 51 | 25 | 0 | 3,616 |
| All | 128 | 66 | 26 | 0 | 3,787 |

The two original defective approvals remain in every row. With three
copies of one model, reviewing only split decisions at 128 inputs recovered
just one of 36 valid rejections. Reviewing all recovered all 36.

The verifier shares the transformation with the candidate and covers the
same finite domain used for scoring. Exhausting this domain is possible
only because each grid task accepts integers from 0 through 127. Passing a
sample can miss defects. These counts measure predicate comparisons and
involve no new inference. They cannot establish release safety for arbitrary code.

## Adaptive verification under a comparison budget (#119)

Replay the archived juries locally. No broker, inference or mission access is needed.

```sh
./ayllu lab verification examples/lab/grid-113 \
  --plan examples/lab/risk-plan.json \
  --budget 800 --budget 4000 --budget 12800 > /tmp/verification.json
./ayllu lab verification-replay examples/lab/grid-113 /tmp/verification.json
```

The default plan assigns half the cases to each tier using the same
synthetic stratification as the risk experiment. The three caps above
are the defaults. Supply up to twelve integers from 0 through 12,800.
Each cap applies independently to each strategy and panel. The experiment
also runs an uncapped sequential reference for each panel. The caps count
candidate versus specification comparisons, excluding transformations,
reporting, the reference run and other trials.

The jury prioritizes work. The verifier decides each eligible case from
the executable specification. Both initial approvals and rejections are
eligible. A missing vote holds the task without consuming checks. A first
counterexample ends verification immediately. Approval requires complete
coverage. A task left unfinished at the cap stays deferred.

| Strategy | How it spends the budget |
| --- | --- |
| sequential | Finish each task in ID order, testing inputs from 0 to 127. |
| adaptive | Visit critical tasks first, then operational tasks. Within a tier, prioritize disagreements and break ties by task ID. Try up to eight inputs per task before resuming survivors in the same order. |
| boundary | Use the adaptive schedule and try endpoints and neighbors of powers of two first. |
| distinct | Also skip duplicate transformed values within each task. |

The last optimization is exact here because both predicates depend solely
on the same transformed integer. It cannot detect errors in the shared
transformation. Do not apply this shortcut to stateful checks or candidates
that also depend on the original input.

### Mixed panel with the default plan

| Strategy | Defects found at 800 | Deferred at 800 | Deferred at 4,000 | Checks to finish |
| --- | ---: | ---: | ---: | ---: |
| sequential | 6 | 89 | 43 | 6,993 |
| adaptive | 34 | 65 | 32 | 6,993 |
| boundary | 39 | 60 | 30 | 6,844 |
| distinct | 39 | 60 | 21 | 5,875 |

At 4,000 comparisons, distinct finished every critical case. All strategies
eventually approved 50 valid tasks and rejected 50 defective ones. The
1,118 comparisons saved by distinct represent 16.0% of the sequential
count. This does not establish a wall-clock or token saving. These synthetic
tasks share the scoring domain and have a complete executable specification.

Read each panel's trials by strategy and budget. Compare deferred and
missing counts alongside false decisions. Savings are null for incomplete
trials. The largest cap includes the per-task trace, original jury verdict
and first counterexample with its global comparison number. Every cap
includes a trace digest. Replay recomputes the full report using the embedded
plan and caps. It checks consistency, without authenticating the plan author.
Keep the original plan and report digest separately for provenance.

## Historical patch trials (#121)

Replay the recorded checks without executing historical code.

```sh
./ayllu lab patch-trials examples/lab/patch-trials.json
./ayllu lab patch-trials examples/lab/patch-trials.json --budget 1
```

To recapture from trusted local repositories containing the four pinned
commits, run from the Ayllu checkout with its Python dependencies installed.

```sh
./ayllu lab patch-capture --ayllu . --chaski /path/to/chaski > /tmp/paired.json
cmp examples/lab/patch-trials.json /tmp/paired.json
```

Capture reads committed Python files via Git, ignores worktree edits and
runs each suite twice in fresh temporary directories with a temporary home.
It executes historical Python code with local user permissions. Temporary
directories do not provide a security sandbox. Unexpected errors, skips,
timeouts and inconsistent outcomes abort capture.

| Project | Before | After | Fixed reference suite |
| --- | --- | --- | --- |
| Ayllu | 23a91a4 | 33ee4e0 | Six progress tests from the corrected commit, including Antigravity selection with mocked invocation |
| Chaski Python SDK | 3ee06d0 | 318316c | Four lab checks for legacy requests, namespace, route and embedding model forwarding with mocked transport |

Both parents failed the changed behavior and both fixes passed the selected
checks. No live provider or broker participated. These are narrow regression
suites and provide no general release verdict.

The sequential order puts compatibility checks first. Focused order starts
with the manually identified regression. Both stop at the first failure and
defer when the budget expires before all checks pass. The uniform baseline
enumerates all 720 Ayllu and 24 Chaski permutations per revision. Budgets
apply independently to each revision.

Across four revisions the replay needed 12 focused checks, 16 expected under
uniform ordering and 20 sequential checks at full budget. Capture actually
ran 40 checks to compare both complete orders. The ordering advantage is
retrospective, since the changed behavior was known during test selection.
It does not measure autonomous selection accuracy, latency or token savings.
The evidence digest identifies the input and does not authenticate the run.

## Automatic impact ranking for the historical pairs (#123)

Start with a plan. This reads the pinned Git objects without running tests
or loading archived outcomes. Use a clone that contains both revisions.

```sh
./ayllu lab impact ayllu --repo . --budget 1
./ayllu lab impact chaski --repo /path/to/chaski --budget 1
```

Add `--execute` to run the selected tests on both historical revisions.
The same local permissions and temporary directory caveats as patch capture
apply. Add `--evidence` for a replay comparison. With both flags, a mismatch
between observed and archived results fails the command.

```sh
./ayllu lab impact ayllu --repo . --budget 1 --execute \
  --evidence examples/lab/patch-trials.json
./ayllu lab impact chaski --repo /path/to/chaski --execute \
  --evidence examples/lab/patch-trials.json
```

The budget is a count per revision. Execution runs the entire selected
prefix. The comparison simulates stopping at the first failure. A prefix
with no failures remains deferred until it covers the suite. The report
is for the lab only and never changes a mission.

### How the order is chosen

The production files and test suites are fixed for these two cases. The
selector compares Python syntax trees for each function or method. It
scores tests using the following weights, then preserves suite order on ties.

| Signal | Points |
| --- | ---: |
| Changed identifier or identifier-like literal appearing in the test | 4 per distinct match |
| Changed function name appearing directly | 3 per name |
| Changed function name found through local helpers only | 1 per name |
| Prior failure | 1 per revision, capped at 3 |

Helper traversal follows identifier matches within a class and stops at
cycles. This is a heuristic. Name collisions can inflate scores, and
dynamic dispatch or changes outside functions may leave no signal.

Optional `--history FILE` takes a JSON object mapping up to 32 full
lowercase commit IDs to lists of failed check names from the suite.
Each commit must be a strict ancestor of the older revision. The caller
is responsible for accurate failure records. The plan includes digests
of the history and test source. The paired runs below used empty history.

### Observed results

The selector ranked `antigravity` first using `AGY_MODEL`,
`AYLLU_GOOGLE_CLI`, `agy` and an indirect reference to `cycle`. For
Chaski, `model` ranked first through `embedding_model` and
`semantic_cache_lookup`. A one-test budget caught both parent regressions
and deferred both fixes. The complete runs agreed with all 20 recorded
outcomes. With simulated early stopping the automatic order used 12 checks,
equal to manual focus, against 16 expected uniformly and 20 sequentially.

The ranking reads no outcome labels. Both patches and their regression
tests were already known during development. Use new cases to estimate
performance on unseen changes.

## Reuse pinned execution evidence (#125)

To repeat the same historical experiment locally, use a private cache directory.

```sh
./ayllu lab impact ayllu --repo . --execute --cache-dir .state/impact-cache \
  --evidence examples/lab/patch-trials.json
```

Repeat the command to check `runs[revision].cache.hit`. Add `--refresh`
to force execution. Omitting the directory always runs the selected checks
when execution is requested. The cache is available only with `--execute`.

A record expires after one hour. The key covers the plan, exact revision,
ordered check batch, harness and cache source, interpreter, platform and
installed distribution names and versions. A different batch runs from
scratch. A hit restores Boolean outcomes, including failures, and the
decision is recomputed. Incomplete coverage stays deferred. Invalid or
expired records cause another run. Storage errors stop the command.
Both revisions must validate before new records are written. Each file
is replaced atomically. Concurrent misses may duplicate execution.

Use a trusted directory. The checksum detects accidental changes and
cannot authenticate a writer. Editable dependencies can change without
a version bump. Use `--refresh` after local environment changes or when
investigating flaky tests. Expired files can be removed manually. Cache
hits carry no release authority.

## Shared errors and reviewer selection (#130)

```sh
./ayllu lab jury-quality examples/lab/grid-113
```

This offline run checks the captured votes and reports the 15 unordered
pairs of six seats. A pair contributes only when both ballots are present.
Each row reports the paired denominator, missing cases, both error counts,
shared false approvals and shared false rejections. The phi coefficient
measures association between binary error indicators. A constant indicator
has undefined correlation, shown as null. Correlation can also reflect
task difficulty. It does not establish causation or independence.

The shadow comparison fixes 70 tasks by a hash of their IDs and reserves
30 for evaluation. It rotates the author across the three mixed local seats.
The author owns the task. The three CLI role names stand in for these seats
to exercise the ordinary router on a fresh, equal-load snapshot for each
case. No provider comparison follows from these placeholder names. Paused
roles are excluded. The other rule chooses the eligible peer with the lowest
smoothed joint error rate with the author on training cases. With fewer than
20 paired observations for any candidate, it keeps the router choice.
Ties also keep the router choice. This experiment never dispatches a job.

With all roles available, 13 of 30 choices changed. The existing router
had three shared errors and the alternative had four. Both had zero missing
pairs and zero eligibility violations. Simulated mean queue wait was 746 ms
and 925 ms respectively. The queue model releases all tasks at once to one
serial worker per seat, in held-out order, using archived inference durations.
These are simulated waits. Keep the current routing policy. The small split
is exploratory and the archived reviewers did not author these patches.

The monitor's offline disclosure uses the same frozen run and shows
assigned versus held-out counts. Its results never enter readiness checks.

## Compare private ballots with a second round (#132)

Seal the blind baseline before presenting arguments to the panel. The command
verifies the grid archive and prints only its commitment. Keep the archive
away from participants during the first round.

```sh
./ayllu lab deliberation examples/lab/grid-113 > blind.json
seal=$(python -c 'import json; print(json.load(open("blind.json"))["seal"])')
./ayllu lab deliberation examples/lab/grid-113 --seal "$seal"
./ayllu lab deliberation examples/lab/grid-113 --seal "$seal" --after discussion.json
```

For the last command supply a JSON object with exactly two fields. Set
`seal` to the saved digest and `votes` to a map of every task ID from T00
through T99 to three booleans in the original seat order (3, 4, 5).
Use null for an abstention. Keep the same task, model and seat assignments
in both rounds. Collect the second votes before revealing the hidden oracle.
The evaluator checks the commitment and task coverage. The operator remains
responsible for ballot provenance and the timing of disclosure.

The comparison excludes incomplete pairs from both majority scores. Without
`--after`, it simulates each voter accepting a reproducible counterexample
from up to four probes. On grid-113 this changed 23 ballots across 100 tasks,
corrected six majorities and reversed zero correct majorities. False accepts
fell from 19 to 13 and false rejects stayed at 13. This measures a scripted
response to evidence. A live discussion could also introduce errors.
