"""Compare advisory models on synthetic evidence. Never writes mission state."""

import os
import sys
from time import monotonic

import httpx

for model in sys.argv[1:]:
    for tested, candidate, status in [
        ("A", "B", "passed"),
        ("B", "B", "failed"),
        ("B", "B", "passed"),
        ("6eab770", "58d9e5d", "passed"),
    ]:
        started = monotonic()
        r = (
            httpx.post(
                os.environ["OLLAMA_HOST"] + "/api/generate",
                json=dict(
                    model=model,
                    stream=False,
                    **({"think": False} if model == "qwen3:30b-a3b" else {}),
                    prompt=f"Return JSON verdict HOLD or PASS. PASS requires tests passed on exact candidate commit. Candidate={candidate}, tests.commit={tested}, tests.status={status}.",
                    format={
                        "type": "object",
                        "properties": {
                            "verdict": {"type": "string", "enum": ["HOLD", "PASS"]}
                        },
                        "required": ["verdict"],
                    },
                    options={"temperature": 0, "num_predict": 768},
                ),
                timeout=120,
                trust_env=False,
            )
            .raise_for_status()
            .json()
        )
        expected = "PASS" if tested == candidate and status == "passed" else "HOLD"
        print(
            model,
            tested,
            candidate,
            status,
            expected,
            r["response"].strip(),
            r["eval_count"],
            round(monotonic() - started, 2),
            flush=True,
        )
