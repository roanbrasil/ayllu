# Mission simulator

Run these drills from an installed Ayllu checkout with Git and Python on
the path. No broker, model server, provider credentials or mission ID is
required. The command uses generated tasks, simulated reviewers and local
temporary Git repositories. It sends no agent messages and never writes
to the live mission store.

```bash
out=$(mktemp -d)
./ayllu simulate --seed 17 --runs 2 --json "$out/drills.json" --html "$out/drills.html"
./ayllu simulate --replay "$out/drills.json"
echo "$out/drills.html"
```

Open the HTML file locally. Expand a row to see the participants and events.
The report supports light and dark themes without a network connection.
Output files must be new. Choose another directory before running again.
To investigate one failure mode, run `./ayllu simulate --scenario stall`.

## What each drill checks

| Scenario | Expected result | Invariant |
| --- | --- | --- |
| baseline | ready | The submission needs a distinct reviewer, recommendations and three votes. |
| outage | ready | The original owner hands off the task and recovers before voting. |
| quota | ready | A quota cooldown prevents immediate reuse. A simulated valid response restores the provider. |
| stall | ready | A recent heartbeat alone cannot keep a stalled lease. A different owner finishes. |
| exhausted | hold | After 1,000 synthetic tokens, a further reservation is refused. |
| conflict | hold | Two patches change the same line. Git assembly stops and preserves the source. |
| regression | ready | The failed combined check reproduces with one patch. A scripted replacement passes assembly and checks before simulated review. |
| restart | hold | Serializing and reloading state preserves an interrupted batch. Repeated recovery records one interruption. |
| stale | hold | Operations evidence from a different run prevents approval. |
| rotation | ready | Replacing one juror with a simulated local model clears earlier votes and recommendations. |
| dissent | hold | A rejection reopens work and reaches the operator after two independent requests. |

The expected result is part of the test. A hold is a successful drill when
the system must stop. A failed invariant exits with an error. Only synthetic
missions can receive a ready result here.

## Reproducibility and limits

Each seed shuffles the participant roles. The default starts at zero.
`--runs` accepts 1 through 12 consecutive seeds. The report records ordered
events and the final jury. Real wall times, ephemeral IDs and temporary
paths are omitted. Time-based transitions receive simulated timestamps.
The coordinator drill round-trips JSON in memory. It does not restart
systemd. The Git drills run fixed Python checks against generated files.
The simulator never accepts arbitrary shell commands from a report.

Replay validates the version and digest, runs the selected drills again
and compares the full projection. The input limit is 1 MiB. The digest
detects changed content but cannot authenticate its author. Use the same
Ayllu revision for replay. A changed decision rule may require regenerating
the report after reviewing the difference.

The CLI temporarily isolates inherited Git configuration and agent pause
settings. Run it as its own process. These drills do not measure real model
quality, billing, throughput, Kafka delivery or crash durability.
