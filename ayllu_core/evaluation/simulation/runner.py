"""Deterministic projections. Inputs select fixed drills, never commands."""

import json
import os
from contextlib import contextmanager

from ayllu_core.coordination.goals import digest, jury
from ayllu_core.coordination.readiness import report

from .fixtures import exercise
from .mission import Mission, require

SCENARIOS = {
    "baseline": "ready",
    "outage": "ready",
    "quota": "ready",
    "stall": "ready",
    "exhausted": "hold",
    "conflict": "hold",
    "regression": "ready",
    "restart": "hold",
    "stale": "hold",
    "rotation": "ready",
    "dissent": "hold",
}
MAX_RUNS = 12
VERSION = 1


@contextmanager
def isolated_environment():
    # Used only by this synchronous CLI. Ignore inherited Git worktrees, hooks and identities.
    original = {
        k: v
        for k, v in os.environ.items()
        if k.startswith("GIT_") or k == "AYLLU_PAUSED_AGENTS"
    }
    try:
        for name in original:
            del os.environ[name]
        os.environ.update(
            GIT_CONFIG_NOSYSTEM="1",
            GIT_CONFIG_GLOBAL=os.devnull,
            GIT_AUTHOR_NAME="Simulation",
            GIT_AUTHOR_EMAIL="simulation@example.invalid",
            GIT_COMMITTER_NAME="Simulation",
            GIT_COMMITTER_EMAIL="simulation@example.invalid",
        )
        yield
    finally:
        for name in list(os.environ):
            if name.startswith("GIT_"):
                del os.environ[name]
        os.environ.update(original)


def run(scenario="all", seed=0, runs=1):
    require(
        type(scenario) is str and (scenario == "all" or scenario in SCENARIOS),
        "Unknown scenario",
    )
    require(
        type(seed) is int
        and 0 <= seed < 2**31
        and type(runs) is int
        and 1 <= runs <= MAX_RUNS,
        "Invalid seed or run count",
    )
    results = []
    with isolated_environment():
        for n in range(seed, seed + runs):
            for name, expected in SCENARIOS.items():
                if scenario not in ("all", name):
                    continue
                m = Mission(n)
                if name in ("conflict", "regression"):
                    exercise(m, name)
                else:
                    getattr(m, name)()
                decision = report(m.g)["decision"]
                require(
                    decision == expected, f"{name}: expected {expected}, got {decision}"
                )
                results.append(
                    {
                        "seed": n,
                        "scenario": name,
                        "decision": decision,
                        "expected": expected,
                        "jury": list(jury(m.g)),
                        "votes": len(m.g["votes"]),
                        "events": m.events,
                    }
                )
    body = {
        "version": VERSION,
        "simulation_only": True,
        "scenario": scenario,
        "seed": seed,
        "runs": runs,
        "results": results,
    }
    return {"body": body, "digest": digest(body)}


def replay(path):
    with path.open("rb") as stream:
        raw = stream.read(1024 * 1024 + 1)
    require(len(raw) <= 1024 * 1024, "Replay file too large")
    data = json.loads(raw)
    require(
        isinstance(data, dict) and isinstance(data.get("body"), dict), "Invalid report"
    )
    body = data["body"]
    require(
        body.get("version") == VERSION and digest(body) == data.get("digest"),
        "Version or digest mismatch",
    )
    fresh = run(body.get("scenario"), body.get("seed"), body.get("runs"))
    require(fresh == data, "Replay mismatch")
    return fresh
