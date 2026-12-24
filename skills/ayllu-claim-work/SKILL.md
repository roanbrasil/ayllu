---
name: ayllu-claim-work
description: Acquire a roadmap ticket and protect another worker’s edits.
---

# Claim Work

Read goal_status and use its full revision with roadmap_next. If you already hold a ticket, continue that assignment. Check the base and dirty files before editing. Use a separate worktree when another owner has changes. Announce the bounded file set and an ETA. Before the lease expires, renew via roadmap_work using the same revision and ticket. A renewal does not extend the evidence deadline. For work longer than 20 minutes, use the checkpoint action with commit:<full sha> or file:<name> under .state/checkpoints/<ticket>/. If renewal fails, preserve the patch and recheck ownership before writing.
