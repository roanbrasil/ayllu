---
name: benchmark
description: Compare brokers with matched workloads.
---

Record build IDs, transport, acknowledgement, fsync, replication, concurrency and payload bytes. Warm both sides. Alternate order, verify delivery and retain raw samples. Report events/s separately from p50, p95 and p99 in ms. Mark incomparable runs explicitly. Never infer native performance from a client adapter.
