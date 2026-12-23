"""Estimate reported usage from operator-supplied USD rates per million tokens."""

import json
import math
import os


def rates():
    raw = json.loads(os.getenv("AYLLU_RATES_JSON", "{}"))
    if not isinstance(raw, dict):
        raise TypeError("Expected rates by agent/model")
    for pair in raw.values():
        if (
            not isinstance(pair, list)
            or len(pair) != 2
            or any(
                type(n) not in (int, float) or not math.isfinite(n) or n < 0
                for n in pair
            )
        ):
            raise ValueError("Use two nonnegative rates per model")
    return raw


def estimate(row, prices):
    pair = prices.get(f"{row['agent']}/{row['model']}")
    counts = (row.get("inputs"), row.get("outputs"))
    if (
        pair is None
        or row["model"] == "unreported"
        or any(type(n) != int or n < 0 for n in counts)
    ):
        return None
    return sum(n * p for n, p in zip(counts, pair, strict=True)) / 1_000_000


def summary(rows):
    known = [r for r in rows if r.get("estimated_usd") is not None]
    return {
        "records": len(rows),
        "missing_counts": sum(
            r.get("inputs") is None or r.get("outputs") is None for r in rows
        ),
        "inputs": sum(r.get("inputs") or 0 for r in rows),
        "outputs": sum(r.get("outputs") or 0 for r in rows),
        "priced": len(known),
        "estimated_usd": sum(r["estimated_usd"] for r in known) if known else None,
    }
