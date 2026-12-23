"""Run offline-like fixtures against a live isolated room. Run from the repository root."""

import json
import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ayllu_core.coordination.market import run
from ayllu_core.runtime.team import Team

sources = [
    "function reached(value, limit) { return value > limit; }",
    "def reached(value, limit): return value > limit",
    "func reached(value, limit int) bool { return value > limit }",
    "static boolean reached(int value, int limit) { return value > limit; }",
]
for backend in ("chaski", "kafka"):
    team = Team(backend, "suite-" + uuid.uuid4().hex[:8], "langchain")
    config = json.loads(Path("examples/team.json").read_text())
    job = json.loads(Path("examples/job.json").read_text())
    for i, source in enumerate(sources):
        job["payload"]["source"] = source
        current = json.loads(json.dumps(config))
        if i == 0:
            current["agents"]["go"]["command"].append("simulate-rejection")
        result = run(team, current, job)
        events = [e for e in team.history() if e["thread"] == result["contract"]]
        assert result["status"] == "accepted", result
        assert result["artifact"] == source.replace(" > limit", " >= limit")
        assert any(
            e["kind"] == "review" and e["agent"] != result["worker"] for e in events
        )
        if not i:
            assert [e["text"] for e in events if e["kind"] == "verdict"] == [
                "Rejected",
                "Passed",
            ]
            assert result["worker"] == "node"
        else:
            assert any(e["kind"] == "recall" for e in events)
        print(
            backend,
            i,
            result["worker"],
            result["status"],
            [e["text"] for e in events if e["kind"] == "recall"],
            flush=True,
        )
