# Automatic recovery for a release queue

Run one coordinator per mission. Use this opt-in supervisor on a dedicated Kafka room with an existing Ayllu mission. It starts its own MCP validation loop. Keep any unrelated Guardian running. The supervisor refuses a mission already owned by a Guardian or watcher.

The local integration branch is a trust boundary. Anyone who can update it can influence the code the tests execute. Run only on a controlled branch and an isolated worker with the permissions needed for testing. Ayllu does not fetch commits or execute commands from messages.

## Start a separate queue

Choose a trusted local repository and a local branch. Keep both plans outside the source tree. Replace the sample diff check with your project's actual verification commands before relying on the results.

```sh
set -eu
PROJECT=/path/to/project
BRANCH=integration
BASE=$(git -C "$PROJECT" rev-parse "refs/heads/$BRANCH")
DIR=$(mktemp -d)
ROOM="pilot-$(date +%s)"
./ayllu goal create --repo "$PROJECT" --room "$ROOM" --thread pilot \
  --prompt "Review the integration candidate" \
  --criterion "Validate the diff" --criterion "Review regression evidence"
echo '{"diff":{"goal":"Check whitespace","owner":"codex","check":["git","diff","--check","HEAD"]}}' > "$DIR/checks.json"
printf '{"base":"%s","jobs":{"status":{"check":["git","status","--porcelain"],"timeout":30,"reviewer":"claude"}}}\n' "$BASE" > "$DIR/operations.json"
chmod 600 "$DIR"/*.json
./ayllu recover --room "$ROOM" --thread pilot --branch "$BRANCH" \
  --plan "$DIR/checks.json" --operations-plan "$DIR/operations.json"
```

Add `--once` to exit after the first handoff. The worker then stops and its live signal expires. A repair request returns exit code 1. Continuous mode polls the release branch between validation cycles and runs the Qwen coordination checks. Connect the three clients to the same Kafka room and thread to receive requests. Sending a request does not prove receipt or completion.

## Decision boundaries

1. The supervisor selects the current tip of the trusted local branch. It requires ancestry from the plan base and any previously isolated commit. It waits for active work and ballots. A divergent history requires operator reconciliation.
2. A detached clone preserves local edits. The generated plan replaces the base and exact standalone arguments equal to that SHA. The input template stays unchanged. A new candidate archives earlier results.
3. The MCP loop runs the checks. The supervisor pins the observed check definitions and runs operations in another clone. Local Qwen ranks the permitted actions. If it times out or is unavailable the runner uses plan order. The model cannot add commands.
4. Existing named owners stay assigned. Open unassigned work is distributed across Codex, Gemini and Claude. A separate reviewer receives each review request. The coordinator never writes votes.
5. Failed checks trigger repair requests. The next eligible commit starts a new validation cycle. Successfully recorded deliveries are skipped on replay of the same batch. A crash between sending and saving can duplicate a notification. Use the message identifier to reconcile duplicates.

Use `./ayllu goal report --thread pilot --room "$ROOM"` to inspect the mission. If a plan changes unexpectedly, inspect the checkout and plan before starting a new pinned run. Each revision retains local clones and logs. Monitor disk space.
