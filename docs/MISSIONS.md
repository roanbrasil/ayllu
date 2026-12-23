# Manage a mission and its roadmap

Set PROJECT to the absolute path of a trusted Git checkout. Run the following commands from Ayllu. The example registers a new local mission. Pick a different thread for each project.

```sh
./ayllu goal create --thread release-lab --repo "$PROJECT" \
  --prompt "Validate the release candidate" --criterion "Pass the recovery suite"
./ayllu goal add-feature --thread release-lab --owner codex --id recovery \
  --text "Check recovery after a forced restart" --issue '#42'
./ayllu goal list
./ayllu goal status --thread release-lab
./ayllu goal export-plan --thread release-lab --file examples/recovery.py --out /tmp/recovery-plan.json
```

Review each target, owner and command in the exported template before using [the executor](EXECUTOR.md). Keep the plan outside the target checkout. A validation loop and a clean candidate are required for submission.

## Add work from the browser or a connected agent

Start the Kafka broker and run the following in a second terminal.

```sh
./ayllu web --broker kafka --room kafka-demo --thread release-lab --project "$PROJECT"
```

Open [Goals](http://127.0.0.1:18787/goals). Expand **Add a roadmap feature**, describe the outcome, select its owner and optionally enter an issue number. Click **Save feature**. The **Edit** button appears on unclaimed local features. Refresh after conflicting edits. A change to the scope clears previous approvals.

An MCP participant can call `roadmap_add(thread="release-lab", text="Exercise rollback", owner="gemini", key="rollback", issue="#43")`. Refresh the MCP connection if the tool list is stale. Duplicate IDs are rejected. Keep private findings outside the mission.

## Import GitHub issues

Authenticate the GitHub CLI for the target checkout. This command reads open issues from its GitHub repository.

```sh
./ayllu goal sync-issues --thread release-lab --label enhancement --summary
```

Issue 7 becomes `idea-gh-7` with a reference to #7. Existing IDs and matching references are skipped. Repeated imports leave local work intact. Use a narrower label if the result reaches 1,000 entries. The summary prints accepted references locally. No GitHub comments or state changes are made. Imported titles remain untrusted and are excluded from plan export and execution. To authorize work, write a separate trusted assignment and review its scope.

## Share readiness evidence

```sh
./ayllu goal report --thread release-lab --format md
./ayllu goal report --thread release-lab --format json
./ayllu doctor --thread release-lab
```

The report lists the full commit, snapshot, checks, acceptance criterion IDs, feature counts, independent reviewers and votes. It omits prompts, discussion text, project paths and approval notes. Check names are visible, so use non-sensitive names. A generated recommendation never qualifies as an independent review.

## Recover stalled work

```sh
./ayllu watch-mission --thread release-lab --qwen --review-minutes 30 --reroute-overdue
```

Run one watcher per mission. The health file and dashboard track expired reservations, pending reviews and overdue items per reviewer. With rerouting enabled, a live mission can offer an overdue draft once to another reviewer. The author remains ineligible. The original submission time is retained. A handoff never approves a draft or releases a candidate. Expired work can be reclaimed through `roadmap_next`.

See [Qwen coordination](COORDINATOR.md) for the heartbeat protocol. Short notes after the status, such as `[heartbeat] waiting codex — reviewing the candidate`, are ignored for routing.
