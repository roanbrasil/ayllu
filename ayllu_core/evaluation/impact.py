"""Offline Python impact ranking for the paired patch lab."""

import ast
import subprocess
import time
from collections import Counter

from . import patch_trials as pairs
from .record import digest, require

FILES = {
    "ayllu": "ayllu_core/coordination/progress.py",
    "chaski": "sdks/python/chaski/client.py",
}


def functions(source):
    tree = ast.parse(source)
    return {
        (owner, node.name): node
        for owner, parent in [
            ("", tree),
            *((n.name, n) for n in tree.body if isinstance(n, ast.ClassDef)),
        ]
        for node in parent.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }


def identifiers(node):
    for part in ast.walk(node):
        if isinstance(part, ast.Name):
            yield part.id
        elif isinstance(part, ast.Attribute):
            yield part.attr
        elif isinstance(part, ast.keyword) and part.arg or isinstance(part, ast.arg):
            yield part.arg
        elif (
            isinstance(part, ast.Constant)
            and isinstance(part.value, str)
            and part.value.isidentifier()
        ):
            yield part.value


def changes(before, after):
    old, new = functions(before), functions(after)
    changed, terms = set(), set()
    for key in old.keys() | new.keys():
        a, b = old.get(key), new.get(key)
        if a and b and ast.dump(a) == ast.dump(b):
            continue
        changed.add(key[1])
        left, right = (Counter(identifiers(n)) if n else Counter() for n in (a, b))
        terms.update((left - right) | (right - left))
    return changed, terms - changed


def rank(before, after, tests, order, failures):
    changed, terms = changes(before, after)
    methods = functions(tests)
    reasons = {}
    for name in order:
        matches = [k for k in methods if k[1] == "test_" + name]
        require(len(matches) == 1)
        owner, method = matches[0]
        direct = set(identifiers(methods[owner, method]))
        # Follow same-class helpers, never another test or arbitrary imported code.
        reached = set()
        pending = list(direct)
        while pending:
            symbol = pending.pop()
            if symbol in reached:
                continue
            reached.add(symbol)
            if (owner, symbol) in methods and not symbol.startswith("test_"):
                pending.extend(identifiers(methods[owner, symbol]))
        touched = sorted(terms & direct)
        calls = sorted(changed & direct)
        indirect = sorted(changed & (reached - direct))
        prior = min(failures[name], 3)
        reasons[name] = {
            "terms": touched,
            "direct": calls,
            "via_helpers": indirect,
            "prior_failures_capped": prior,
            "score": 4 * len(touched) + 3 * len(calls) + len(indirect) + prior,
        }
    return {
        "changed_functions": sorted(changed),
        "signals": reasons,
        "order": sorted(order, key=lambda key: -reasons[key]["score"]),
    }


def history(repo, project, entries):
    """Optional operator-provided failures. Ancestry establishes chronology only."""
    base = pairs.REVISIONS[project][0]
    require(isinstance(entries, dict) and len(entries) <= 32)
    failures = Counter()
    for sha, names in entries.items():
        require(
            isinstance(sha, str)
            and len(sha) == 40
            and all(c in "0123456789abcdef" for c in sha)
            and sha != base
        )
        require(
            isinstance(names, list)
            and all(name in pairs.CHECKS[project] for name in names)
            and len(set(names)) == len(names)
        )
        pairs.git(repo, "merge-base", "--is-ancestor", sha, base)
        failures.update(names)
    return failures


def plan(repo, project, entries):
    base, head = pairs.REVISIONS[project]
    path = FILES[project]
    try:
        before, after = (
            pairs.git(repo, "cat-file", "blob", sha + ":" + path)
            for sha in (base, head)
        )
        tests = (
            pairs.git(
                repo, "cat-file", "blob", head + ":tests/test_progress.py"
            ).decode()
            if project == "ayllu"
            else pairs.SDK
        )
        failures = history(repo, project, entries)
    except subprocess.SubprocessError as exc:
        raise ValueError("Missing pinned revision or invalid history ancestry") from exc
    result = rank(before, after, tests, pairs.CHECKS[project], failures)
    return {
        "project": project,
        "file": path,
        "base": base,
        "head": head,
        "history_digest": digest(entries),
        "tests_digest": digest(tests),
        **result,
    }


def evaluate(selection, evidence, budget):
    project = selection["project"]
    order = selection["order"]
    require(sorted(order) == sorted(pairs.CHECKS[project]))
    report = pairs.compare(evidence, budget)
    rows = [r for r in report["rows"] if r["project"] == project]
    for row in rows:
        row["automatic"] = pairs.trial(
            evidence[project][row["revision"]], order, budget
        )
    return {
        "evidence": report["evidence"],
        "budget": budget,
        "rows": rows,
        "checks": {
            arm: sum(row[arm]["checks"] for row in rows)
            for arm in ("automatic", "sequential", "focused")
        },
        "expected_uniform_checks": sum(
            row["uniform"]["expected_checks"] for row in rows
        ),
    }


def execute(repo, selection, budget, cache=None, expected=None):
    """Run the selected prefix on both pinned revisions, recording every check."""
    project = selection["project"]
    order = selection["order"]
    require(type(budget) is int and 1 <= budget <= 6)
    require(sorted(order) == sorted(pairs.CHECKS[project]))
    selected = order[:budget]
    runs = {}
    pending = []
    for revision in pairs.REVISIONS[project]:
        cached = None
        if cache is not None:
            key = cache.key(selection, revision, selected)
            cached = cache.read(key, selected)
        if cached is not None:
            checks, created = cached
        else:
            try:
                checks = pairs.capture_one(repo, project, revision, selected)
            except subprocess.SubprocessError as exc:
                raise ValueError(f"Cannot run {project} at {revision}") from exc
            created = int(time.time())
        require(
            set(checks) == set(selected)
            and all(type(value) is bool for value in checks.values())
        )
        if expected is not None and any(
            expected[revision][k] != v for k, v in checks.items()
        ):
            raise ValueError("Observed checks disagree with archived evidence")
        runs[revision] = {
            "checks": checks,
            "decision": pairs.trial(checks, order, budget),
        }
        if cache is not None:
            runs[revision]["cache"] = {
                "key": key,
                "hit": cached is not None,
                "created": created,
            }
            if cached is None:
                pending.append((key, checks, created))
    for entry in pending:
        cache.save(*entry)
    return runs
