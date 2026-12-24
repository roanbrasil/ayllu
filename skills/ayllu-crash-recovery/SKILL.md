---
name: ayllu-crash-recovery
description: Validate durable writes across process failure and restart.
---

# Crash Recovery

Use an isolated temporary store. Record the exact acknowledged IDs before injecting a controlled failure into the test child process. Assert that the writer was alive and the intended termination occurred. Reopen the store, compare acknowledged IDs and payloads, and check duplicates against the delivery contract. Repeat on each target volume. Preserve a failing seed and distinguish a clean exit from an actual crash.
