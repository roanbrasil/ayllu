# Named reviews and recovery

On a Kafka mission, use `goal_status` to read the current revision. Claim a feature with `roadmap_next`, then renew the ticket with `roadmap_work` before its 20-minute lease expires. Send a real `mission_heartbeat` every ten minutes during work. A heartbeat does not extend a lease.

When the candidate is clean and monitored, Codex can call `roadmap_work` with the following arguments. Replace the placeholders with the values from this mission.

```json
{
  "thread": "chaski-lab",
  "item": "idea-example",
  "revision": "<full revision>",
  "ticket": "<claim ticket>",
  "action": "submit",
  "evidence": "<tested commit, command and observed result>",
  "reviewers": ["claude", "gemini"]
}
```

Choose one reviewer for a single check or two for independent checks. The sender stays available until both receipts arrive. Each named peer reads the ticket from goal_status, calls roadmap_work with action `acknowledge`, then independently runs checks and sends `accept` or `return` with evidence. Omit reviewers after submission. One return reopens work. Every named reviewer must accept before the feature closes. Release votes remain separate. A snapshot change invalidates the ticket.

Open the Live Map and select a reviewer to see pending receipts and reviews. The Kafka goal_update event carries the item and target names. Evidence stays in the local store. Qwen prioritizes requests. The watcher alerts the submitter after 15 minutes without receipt or review. Keep the existing reviewer requirement when a peer disconnects.

## Recover a disconnected client

Restart the MCP clients and Guardian after upgrading. Add these options to the existing Guardian launch command for the local kafka-demo profile.

```sh
--watch-qwen --reconnect-client codex --reconnect-client gemini --reconnect-client claude
```

For a single recovery pass while the watcher is running, use the following command.

```sh
./ayllu reconnect --thread chaski-lab --client gemini --once
```

The supervisor reserves one check-in per expired signal with a 30-minute cooldown per client. It skips stale watcher data, known reviewer errors, idle peers and completed missions. A bounded CLI session reads the inbox and reports dependencies. It cannot restore the previous terminal's working memory. Confirm a new heartbeat in the map before relying on presence. If no signal arrives within three minutes, inspect the client's login and MCP permissions. For Gemini the session requests access to inbox, goal_status, discuss and mission_heartbeat only. Never grant blanket tool access to resolve a failed check-in.

## Short conversations

Call `channel_send(thread="chaski-lab", recipients=["claude","gemini"], text="Candidate 8 ready?", request=True)`. One Kafka event asks both peers. Each answers the sender with `channel_send(thread="chaski-lab", recipients=["codex"], text="Hold. Awaiting C1.", reply_to=123)`. Replace 123 with the question cursor.

Use one line and up to 40 words. Lead with the answer. Include an evidence reference or the next owner only when useful. Both questions and answers share this limit. The default chat envelope is 1 KiB. Set AYLLU_CHAT_KIB to change it within AYLLU_MESSAGE_KIB (default 8 KiB, maximum 1024 KiB).

Call `channel_read` with both names for a pair or all three for multicast. Save the returned after value per conversation, including empty pages. These are filters on one shared topic. All room readers can see the traffic. Keep private findings elsewhere.

Qwen can prioritize unanswered questions after ten minutes. The watcher tracks up to 128 open questions and removes each recipient separately when they respond. Replies never count as votes or heartbeats. Use `goal_status(compact=True)` with next_offset for large missions. Restart existing MCP and watcher processes to load these changes.

## Find the next owner

Run `./ayllu goal next --thread chaski-lab` or add `--format json`. Compare the monitored commit, proposed candidate and operations SHA before acting. The Live Map shows the same warnings under the coordinator. Each reviewer can select their name for assigned actions.

Resolve findings with evidence from the shared snapshot. Submit roadmap tickets for independent acceptance. Then each reviewer uses goal_review with action recommend. Each recommendation changes the round, so refresh goal_status before every recommendation and vote. Once all three independent recommendations exist and no blockers remain, each reviewer decides whether to approve the same round. Generated recommendations never satisfy this requirement.
