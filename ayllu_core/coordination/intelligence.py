"""Mission-local observations for coverage planning only."""

import os
from statistics import mean


def learning():
    return all(
        os.getenv(k) == "1"
        for k in ("AYLLU_ADAPTIVE_ROUTING", "AYLLU_MODEL_INTELLIGENCE")
    )


def quality(items, contracts, choice):
    """Compare complete check sets to trusted scope, never to a model verdict."""
    from .goals import digest

    scores = []
    for key, text in items.items():
        contract = contracts.get("items", {}).get(key, {})
        if contract.get("task") != digest(text) or not contract.get("checks"):
            continue
        answer = choice.get(key)
        scores.append(
            isinstance(answer, list)
            and all(isinstance(x, str) for x in answer)
            and sorted(answer) == sorted(contract["checks"])
        )
    return mean(scores) if scores else None


def select(options, history, kind, now, pressure):
    stats = {}
    available = []
    for model, version in options.items():
        rows = [r for r in history if r["version"] == version and r["model"] == model]
        if (
            len(rows) >= 2
            and all(not r["ok"] for r in rows[-2:])
            and now - rows[-1]["at"] < 300
        ):
            continue
        available.append(model)
        sample = [r for r in rows if r["kind"] == kind]
        labels = [r["quality"] for r in sample if r["quality"] is not None]
        measured = [r for r in sample if r["tokens"] is not None and r["ok"]]
        stats[model] = {
            "calls": len(sample),
            "labels": len(labels),
            "accuracy": mean(labels) if labels else None,
            "availability": mean(r["ok"] for r in sample) if sample else None,
            "tokens": round(mean(r["tokens"] for r in measured)) if measured else None,
            "ms": round(mean(r["ms"] for r in measured)) if measured else None,
        }
    if not available:
        raise ValueError("All local planners cooling down")

    def rank(model):
        s = stats[model]
        return (s["accuracy"], s["availability"], -s["tokens"], -s["ms"])

    if pressure:
        return available[0], "budget warning", stats
    if all(s["labels"] >= 3 and s["tokens"] is not None for s in stats.values()):
        return max(available, key=rank), "verified coverage history", stats
    if any(s["labels"] for s in stats.values()):
        # Balance existing calls only. Never issue extra inference for exploration.
        return min(available, key=lambda m: stats[m]["calls"]), "sampling", stats
    return available[0], "complexity policy", stats
