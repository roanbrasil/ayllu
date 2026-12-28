"""Reviewer identities are operator labels, never derived from model replies."""

import re

from .goals import digest, jury


def identity(role, principal=None):
    name = role if principal is None else principal
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_.@-]{1,96}", name):
        raise ValueError("Invalid reviewer identity")
    return digest(["reviewer-v1", name.lower()])


def lineage(requested=None, actual=(), source="unknown"):
    def valid(value):
        return isinstance(value, str) and re.fullmatch(
            r"[A-Za-z0-9_./:@+-]{1,160}", value
        )

    observed = sorted({name for name in actual if valid(name)})
    return {
        "requested": requested if valid(requested) else None,
        "observed": observed,
        "source": source if observed else "unknown",
    }


def worker_lineage(model, counts):
    from ayllu_core.runtime.workers import AGY_MODEL

    return lineage(
        model, [name for name, _, _ in counts if name != AGY_MODEL], "provider_usage"
    )


def principal(role, row):
    return (
        row.get("reviewer_id", identity(role))
        if isinstance(row, dict)
        else identity(role)
    )


def independent(g):
    seen = set()
    for role in jury(g):
        review = g["recommendations"].get(role)
        vote = g["votes"].get(role)
        key = principal(role, review)
        if not isinstance(key, str) or not re.fullmatch("[0-9a-f]{64}", key):
            return False
        if vote is not None and principal(role, vote) != key:
            return False
        if review is not None and (
            key in seen
            or (isinstance(review, dict) and review.get("agent", role) != role)
        ):
            return False
        if isinstance(vote, dict) and vote.get("agent", role) != role:
            return False
        if review is not None:
            seen.add(key)
    return True


def bind(g, role, action, reviewer_id):
    key = identity(role, reviewer_id)
    for seat, row in g["recommendations"].items():
        if seat != role and principal(seat, row) == key:
            raise ValueError("Reviewer identity already occupies another seat")
    if action == "approve" and key != principal(role, g["recommendations"].get(role)):
        raise ValueError("Approval must come from the recommending identity")
    return key
