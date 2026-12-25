"""Reuse verified coverage mappings only within an equivalent contract batch."""

import os
import time

from .goals import digest
from .routing import enabled

TTL = 3600
LIMIT = 64


def permission():
    if enabled() and os.getenv("AYLLU_SEMANTIC_PLANS") == "1":
        return os.getenv("AYLLU_PERMISSION_SCOPE", "").strip()
    return ""


def batch(g, plan, contracts, items, decision):
    scope = permission()
    if not (
        scope
        and decision
        and decision.get("version")
        and contracts
        and contracts.get("base") == g["commit"]
        and contracts.get("plan") == digest(plan)
        and g.get("progress_plan") == digest(contracts)
    ):
        return None
    expected = {}
    shapes = []
    for key, text in items.items():
        item = g["items"][key]
        rule = contracts["items"].get(key, {})
        if (
            item.get("closure") != "peer"
            or rule.get("task") != digest(text)
            or not rule.get("tests")
            or not rule.get("checks")
            or not set(rule["checks"]) <= plan["jobs"].keys()
        ):
            return None
        expected[key] = sorted(rule["checks"])
        shapes.append(digest([item["owner"], expected[key], sorted(rule["tests"])]))
    fingerprint = digest(
        [
            "triage-v1",
            g["id"],
            g["project"],
            g["thread"],
            g["commit"],
            digest(plan),
            scope,
            decision["model"],
            decision["version"],
            decision["kind"],
            sorted(shapes),
        ]
    )
    return fingerprint, expected


def lookup(g, request):
    if request is None:
        return None
    key, expected = request
    now = time.time()
    for row in g.get("plan_cache", []):
        if row["key"] == key and 0 <= now - row["at"] < TTL:
            stats = g.setdefault("plan_reuse", {"hits": 0, "estimated_tokens": 0})
            stats["hits"] += 1
            stats["estimated_tokens"] += row["tokens"]
            return expected
    return None


def remember(g, request, choice, tokens):
    if request is None or type(tokens) is not int or tokens < 0:
        return
    key, expected = request
    if choice.keys() != expected.keys() or any(
        not isinstance(choice[k], list)
        or not all(isinstance(x, str) for x in choice[k])
        or sorted(choice[k]) != checks
        for k, checks in expected.items()
    ):
        return
    now = time.time()
    rows = [
        r
        for r in g.get("plan_cache", [])
        if r["key"] != key and 0 <= now - r["at"] < TTL
    ]
    g["plan_cache"] = [*rows[-(LIMIT - 1) :], {"key": key, "at": now, "tokens": tokens}]
