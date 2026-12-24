"""Counterfactual software-review rules. No runtime, persistence or broker imports."""

import re

from .record import ROLES, digest, require, verify


def compare(snapshot, judge, supplement=None):
    """Replay current approvals and optionally fill missing seats with lab-only reviews."""
    verify(snapshot)
    require(judge in ROLES)
    body = snapshot["body"]
    candidate = body["candidate"]
    checks = bool(body["checks"]) and all(c["passed"] for c in body["checks"])
    reviews = {b["agent"]: "yes" for b in body["ballots"]}
    vetoes = []
    if supplement is not None:
        require(set(supplement) == {"version", "snapshot", "reviews"})
        require(
            supplement["version"] == "review-lab/1"
            and supplement["snapshot"] == snapshot["digest"]
        )
        require(isinstance(supplement["reviews"], list))
        for row in supplement["reviews"]:
            require(set(row) == {"agent", "candidate", "answer", "reproduction"})
            agent, answer = row["agent"], row["answer"]
            require(
                agent in ROLES
                and agent not in reviews
                and row["candidate"] == candidate
            )
            require(answer in ("yes", "no", "abstain"))
            reviews[agent] = answer
            proof = row["reproduction"]
            if proof is not None:
                require(
                    answer == "no"
                    and set(proof) == {"verifier", "artifact", "candidate", "failed"}
                )
                require(
                    proof["candidate"] == candidate
                    and proof["verifier"] in ROLES
                    and proof["verifier"] != agent
                )
                require(
                    type(proof["failed"]) is bool
                    and re.fullmatch("[0-9a-f]{64}", proof["artifact"])
                )
                if proof["failed"]:
                    vetoes.append(agent)
    yes = sum(v == "yes" for v in reviews.values())
    missing = sorted(set(ROLES) - reviews.keys())
    # A missing reviewer could still supply a counterexample. Explicit abstention closes the seat.
    rules = {
        "tests_only": checks,
        "single": checks and reviews.get(judge) == "yes",
        "majority": checks and yes >= 2,
        "unanimity": checks and yes == 3,
        "evidence_veto": checks and yes >= 2 and not missing and not vetoes,
    }
    return {
        "simulation_only": True,
        "snapshot": snapshot["digest"],
        "supplement": digest(supplement) if supplement is not None else None,
        "judge": judge,
        "missing": missing,
        "abstained": sorted(k for k, v in reviews.items() if v == "abstain"),
        "substantiated_objections": sorted(vetoes),
        "recorded_blockers": len(body["blockers"]),
        "unresolved_dissent": sum(not x["resolved"] for x in body["dissent"]),
        "would_pass": rules,
    }
