"""Replay a fixed, public transcript in disposable rooms only."""

import uuid

from ayllu_core.runtime.harness import chat_limit, encode_event, limit_bytes

from .record import digest, require

TRANSCRIPT = [
    "Revisão concluída ✅",
    "ação " * 40,
    "test " * 41,
    "á" * 470,
    "Evidence " * 180,
    "x" * 8300,
]


def replay(backend, mode, budget=16384, live=False):
    require(
        mode in ("compact", "relaxed", "reference")
        and backend in ("kafka", "chaski")
        and budget > 0
    )
    compact = mode != "relaxed"
    if live:
        from ayllu_core.runtime.bus import Bus

        bus = Bus(backend, "lab-" + uuid.uuid4().hex[:12])
    artifacts = {}
    rows = []
    used = 0
    for i, original in enumerate(TRANSCRIPT):
        text = original
        if mode == "reference":
            key = digest(text)
            artifacts[key] = text
            text = "Evidence " + key
        event = {
            "id": digest([mode, i])[:32],
            "kind": "message",
            "agent": "codex",
            "thread": "bench",
            "target": "claude",
            "text": "[chat] " + text,
            "timestamp": 1700000000 + i,
        }
        row = {
            "task": i,
            "words": len(text.split()),
            "wire_bytes": 0,
            "rejected": None,
            "retries": 0,
            "artifact_reads": 0,
            "tokens": 0,
        }
        rows.append(row)
        if row["words"] > (40 if compact else 512):
            row["rejected"] = "words"
            continue
        try:
            wire = encode_event(event, backend, compact=compact)
        except ValueError:
            row["rejected"] = "envelope"
            continue
        if used + len(wire) > budget:
            row["rejected"] = "budget"
            continue
        if live:
            cursor = bus._publish(event, compact=compact)["cursor"]
            received = bus.read(cursor - 1)
            require(received and received[0] == dict(event, cursor=cursor))
        used += len(wire)
        row["wire_bytes"] = len(wire)
        if mode == "reference":
            recovered = artifacts[text.split()[-1]]
            require(recovered == original)
            row.update(artifact_reads=1, artifact_bytes=len(recovered.encode()))
    return {
        "backend": backend,
        "mode": mode,
        "live": live,
        "budget": budget,
        "cap": chat_limit() if compact else limit_bytes(),
        "transcript": digest(TRANSCRIPT),
        "wire_bytes": used,
        "rejected": sum(bool(r["rejected"]) for r in rows),
        "rows": rows,
    }
