"""Mission-scoped references to independently accepted coverage plans."""

import os
import time

from ayllu_core.collaboration.memory import similarity

from .goals import digest

TTL = 3600


def scope(g):
    if os.getenv("AYLLU_VERIFIED_MEMORY") != "1" or os.getenv("AYLLU_EMBED") == "off":
        return ""
    permission = os.getenv("AYLLU_PERMISSION_SCOPE", "").strip()
    return (
        digest(
            [
                permission,
                g["id"],
                g["commit"],
                g["manifest"]["run"],
                g["project"],
                os.getenv("AYLLU_EMBED", "bge-m3"),
            ]
        )
        if permission
        else ""
    )


def shape(rule):
    return digest([sorted(rule["checks"]), sorted(rule["tests"])])


def remember(g, key, rule):
    namespace = scope(g)
    item = g["items"][key]
    if not namespace or not item.get("resolution") or item.get("closure") != "peer":
        return
    record = {
        "scope": namespace,
        "source": key,
        "task": digest(item["text"]),
        "proof": digest(item["resolution"]),
        "shape": shape(rule),
        "at": time.time(),
    }
    g["experience"] = [*g.get("experience", [])[-31:], record]


def valid(g, row, namespace, rule):
    item = g["items"].get(row["source"], {})
    return (
        row["scope"] == namespace
        and item.get("closure") == "peer"
        and item.get("resolution")
        and digest(item["resolution"]) == row["proof"]
        and digest(item["text"]) == row["task"]
        and 0 <= time.time() - row["at"] < TTL
        and row["shape"] == shape(rule)
    )


def reuse(store, g, missing, contracts, contexts):
    namespace = scope(g)
    if not namespace or not contracts or not g.get("experience"):
        return
    for key, text in missing.items():
        rule = contracts["items"].get(key, {})
        if (
            rule.get("task") != digest(text)
            or not rule.get("checks")
            or not rule.get("tests")
        ):
            continue
        rows = [
            r
            for r in g["experience"]
            if r["source"] != key and valid(g, r, namespace, rule)
        ]
        if not rows:
            continue
        # At most one embedding batch per planning cycle, outside the goal lock.
        scores, method = similarity(
            text, [g["items"][r["source"]]["text"] for r in rows], namespace
        )
        if not scores or method != "embedding":
            return
        score = max(scores)
        row = rows[scores.index(score)]
        with store.transaction() as current:
            item = current["items"].get(key, {})
            if (
                not current.get("manifest")
                or scope(current) != namespace
                or current.get("progress_plan") != digest(contracts)
                or item.get("text") != text
                or item.get("resolution")
                or item.get("closure") != "peer"
                or not valid(current, row, namespace, rule)
            ):
                return
            stats = current.setdefault(
                "experience_stats", {"queries": 0, "hits": 0, "accepted": 0}
            )
            stats["queries"] += 1
            if score >= 0.92:
                stats["hits"] += 1
                current.setdefault("coverage", {})[key] = {
                    "source": "verified-memory",
                    "origin": row["source"],
                    "proof": row["proof"],
                    "score": round(score, 4),
                    "checks": rule["checks"],
                    "context": contexts[key],
                    "key": digest([current["manifest"]["run"], text]),
                    "retry": row["at"] + TTL,
                }
                missing.pop(key)
        return
