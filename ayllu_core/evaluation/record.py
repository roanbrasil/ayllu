"""Redacted mission snapshots. Integrity checks do not authenticate reviewers."""

import hashlib
import json
import re

ROLES = ["codex", "gemini", "claude"]
VERSION = "ayllu-mission/1"
POLICY = "all-three/1"


def digest(value):
    return hashlib.sha256(
        json.dumps(
            value, sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode()
    ).hexdigest()


def require(ok):
    if not ok:
        raise ValueError("Invalid or incomplete mission evidence")


def export(g):
    from ayllu_core.coordination.goals import blockers

    refs = {}

    def evidence(item):
        key = digest(item)
        refs[key] = True
        return key

    run = g.get("manifest", {}).get("run")
    context = {
        "commit": g["commit"],
        "revision": g["revision"],
        "round": g["round"],
        "run": run,
    }
    checks = [
        {"ref": evidence([k, v, context, g["check_plan"]]), "passed": v == "passed"}
        for k, v in sorted(g["checks"].items())
    ]

    def rows(records, ballots):
        for role, r in sorted(records.items()):
            if not ballots and r.get("generated"):
                continue
            require(r["agent"] == role and r.get("text") and r.get("reason"))
            if run:
                require(r.get("run") == run and r.get("commit") == g["commit"])
            if ballots:
                require(all(r.get(k) == v for k, v in context.items()))
            yield dict(
                **context,
                agent=role,
                ref=evidence([role, r, context, "vote" if ballots else "review"]),
            )

    body = {
        "version": VERSION,
        "policy": POLICY,
        "eligible": ROLES.copy(),
        "candidate": context,
        "mission_ref": evidence(
            [g["id"], g["prompt"], g["items"], g.get("operations"), context]
        ),
        "checks": checks,
        "blockers": [evidence(["block", b]) for b in blockers(g)],
        "recommendations": list(rows(g["recommendations"], False)),
        "ballots": list(rows(g["votes"], True)),
        "dissent": [
            {
                "agent": v["agent"],
                "resolved": bool(v.get("resolution")),
                "ref": evidence([k, v]),
            }
            for k, v in sorted(g["items"].items())
            if v.get("kind") == "reject"
        ],
        "evidence": sorted(refs),
    }
    result = {"body": body, "digest": digest(body)}
    verify(result)
    return result


def verify(record):
    b = record["body"]
    require(
        record["digest"] == digest(b)
        and b["version"] == VERSION
        and b["policy"] == POLICY
        and b["eligible"] == ROLES
    )
    require(set(record) == {"body", "digest"})
    require(
        set(b)
        == {
            "version",
            "policy",
            "eligible",
            "candidate",
            "checks",
            "blockers",
            "recommendations",
            "ballots",
            "dissent",
            "evidence",
            "mission_ref",
        }
    )
    for key in (
        "checks",
        "blockers",
        "recommendations",
        "ballots",
        "dissent",
        "evidence",
    ):
        require(isinstance(b[key], list))
    c = b["candidate"]
    require(set(c) == {"commit", "revision", "round", "run"})
    for key, pattern in (
        ("commit", r"(?:[a-f0-9]{40}|[a-f0-9]{64})"),
        ("revision", r"[a-f0-9]{64}"),
        ("round", r"[a-f0-9]{32}"),
    ):
        require(re.fullmatch(pattern, c[key]))
    require(c["run"] is None or re.fullmatch("[a-f0-9]{32}", c["run"]))
    refs = list(b["blockers"])
    clear = bool(b["checks"]) and not refs
    refs.append(b["mission_ref"])
    for check in b["checks"]:
        require(set(check) == {"ref", "passed"})
        require(type(check["passed"]) is bool)
        refs.append(check["ref"])
        clear &= check["passed"]
    for row in b["dissent"]:
        require(set(row) == {"ref", "resolved", "agent"})
        require(row["agent"] in [*ROLES, "local"] and type(row["resolved"]) is bool)
        refs.append(row["ref"])
        clear &= row["resolved"]
    for group in ("recommendations", "ballots"):
        seen = set()
        for row in b[group]:
            require(row["agent"] in ROLES and row["agent"] not in seen)
            require(all(row[k] == v for k, v in c.items()))
            require(set(row) == set(c) | {"agent", "ref"})
            seen.add(row["agent"])
            refs.append(row["ref"])
        if group == "ballots" and seen:
            require(clear)
        clear &= seen == set(ROLES)
    require(sorted(refs) == b["evidence"] and len(set(refs)) == len(refs))
    require(all(re.fullmatch("[a-f0-9]{64}", r) for r in refs))
    return {
        "decision": "ready" if clear else "hold",
        "authenticated": False,
        "digest": record["digest"],
    }
