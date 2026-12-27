"""Replay or explicitly run two pinned historical Python regression suites."""

import json
import site
import subprocess
import sys
from itertools import permutations
from pathlib import Path
from tempfile import TemporaryDirectory

from .record import digest, require

REVISIONS = {
    "ayllu": (
        "23a91a4796f622fd26858f21f8f62b577e7658ff",
        "33ee4e05d3e97217389091e470efd3e09ce10f8f",
    ),
    "chaski": (
        "3ee06d0dbd39ea7b09c865c2cded9a46426dd6f0",
        "318316cb1d5317ba507cc210642bb2aab110fda6",
    ),
}
# Fixed before capture. The focused check exercises the changed interface.
CHECKS = {
    "ayllu": (
        "verified_only",
        "unmapped_never_closes",
        "stale",
        "escalate",
        "heartbeat_no_evidence",
        "antigravity",
    ),
    "chaski": ("legacy", "namespace", "query", "model"),
}
SDK = """
import inspect
import unittest
from unittest.mock import Mock
from chaski import ChaskiClient

class Lookup(unittest.TestCase):
    def setUp(self):
        self.client = ChaskiClient(namespace="tenant")
        self.client._request = Mock(side_effect=lambda method, path, body: body)

    def test_legacy(self):
        self.assertEqual(self.client.semantic_cache_lookup("q", [1.0]),
                         {"namespace":"tenant", "query":"q", "query_embedding":[1.0]})

    def test_namespace(self):
        self.assertEqual(self.client.semantic_cache_lookup("q", [1.0], namespace="other")["namespace"], "other")

    def test_query(self):
        self.client.semantic_cache_lookup("q", [1.0])
        self.assertEqual(self.client._request.call_args.args[:2], ("POST", "/v1/ai/cache/lookup"))

    def test_model(self):
        lookup = self.client.semantic_cache_lookup
        self.assertIn("embedding_model", inspect.signature(lookup).parameters)
        self.assertEqual(lookup("q", [1.0], embedding_model="v2").get("embedding_model"), "v2")
"""
RUNNER = """
import json, sys, unittest
user_site=sys.argv.pop(1)
if user_site: sys.path.insert(0,user_site)
sys.path.insert(0, ".")
suite = unittest.defaultTestLoader.loadTestsFromNames(sys.argv[1:])
result = unittest.TestResult()
suite.run(result)
if result.errors or result.skipped or result.expectedFailures or result.unexpectedSuccesses or result.testsRun != len(sys.argv)-1:
    raise RuntimeError(str(result.errors))
print(json.dumps([test.id() for test, _ in result.failures]))
"""


def git(repo, *args):
    return subprocess.run(
        ["git", "--no-replace-objects", "-C", str(repo), *args],
        check=True,
        stdout=subprocess.PIPE,
        timeout=30,
    ).stdout


def capture_one(repo, project, revision, order):
    prefix = "sdks/python/" if project == "chaski" else ""
    package = prefix + ("chaski" if prefix else "ayllu_core")
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        paths = (
            git(repo, "ls-tree", "-r", "--name-only", revision, "--", package)
            .decode()
            .splitlines()
        )
        for path in paths:
            if path.endswith(".py"):
                target = root / Path(path).relative_to(prefix or ".")
                require(target.resolve().is_relative_to(root.resolve()))
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(git(repo, "cat-file", "blob", revision + ":" + path))
        if project == "ayllu":
            (root / "policy.json").write_bytes(
                git(repo, "cat-file", "blob", revision + ":policy.json")
            )
            (root / "tests").mkdir()
            for name in ("__init__", "test_progress", "test_scoped"):
                path = f"tests/{name}.py"
                (root / path).write_bytes(
                    git(repo, "cat-file", "blob", REVISIONS[project][1] + ":" + path)
                )
            suite = "tests.test_progress.Progress"
        else:
            (root / "sdk_checks.py").write_text(SDK)
            suite = "sdk_checks.Lookup"
        ids = {key: suite + ".test_" + key for key in order}
        proc = subprocess.run(
            [
                sys.executable,
                "-I",
                "-B",
                "-c",
                RUNNER,
                site.getusersitepackages() if site.ENABLE_USER_SITE else "",
                *ids.values(),
            ],
            cwd=root,
            check=False,
            env={"HOME": tmp, "TMPDIR": tmp, "PATH": "/usr/bin:/bin"},
            capture_output=True,
            text=True,
            timeout=60,
        )
        if proc.returncode:
            raise ValueError("Historical test harness failed: " + proc.stderr[-1200:])
        failed = json.loads(proc.stdout)
        require(set(failed) <= set(ids.values()))
        return {key: name not in failed for key, name in ids.items()}


def capture(ayllu, chaski):
    evidence = {}
    for project, repo in (("ayllu", ayllu), ("chaski", chaski)):
        order = CHECKS[project]
        evidence[project] = {}
        for revision in REVISIONS[project]:
            try:
                results = capture_one(repo, project, revision, order)
                repeat = capture_one(repo, project, revision, order[-1:] + order[:-1])
            except subprocess.SubprocessError as exc:
                raise ValueError(f"Cannot capture {project} at {revision}") from exc
            if results != repeat:
                raise ValueError(
                    f"Inconsistent historical checks for {project} at {revision}"
                )
            evidence[project][revision] = results
    return evidence


def random_baseline(results, order, budget):
    trials = [trial(results, seq, budget) for seq in permutations(order)]
    return {
        "orders": len(trials),
        "expected_checks": sum(t["checks"] for t in trials) / len(trials),
        "defer_probability": sum(t["status"] == "deferred" for t in trials)
        / len(trials),
    }


def trial(results, order, budget):
    for index, name in enumerate(order[:budget], 1):
        if not results[name]:
            return {"status": "rejected", "checks": index, "witness": name}
    return {
        "status": "passed" if budget >= len(order) else "deferred",
        "checks": min(budget, len(order)),
    }


def compare(data, budget=6):
    require(
        type(budget) is int
        and 1 <= budget <= 6
        and isinstance(data, dict)
        and set(data) == set(REVISIONS)
    )
    rows = []
    for project, revisions in REVISIONS.items():
        require(
            isinstance(data[project], dict) and set(data[project]) == set(revisions)
        )
        order = CHECKS[project]
        for revision in revisions:
            results = data[project][revision]
            require(
                isinstance(results, dict)
                and set(results) == set(order)
                and all(type(v) is bool for v in results.values())
            )
            rows.append(
                {
                    "project": project,
                    "revision": revision,
                    "reference": all(results.values()),
                    "uniform": random_baseline(results, order, budget),
                    "sequential": trial(results, order, budget),
                    "focused": trial(results, order[-1:] + order[:-1], budget),
                }
            )
    return {
        "simulation_only": True,
        "budget_per_revision": budget,
        "evidence": digest(data),
        "rows": rows,
        "totals": {
            arm: {
                "checks": sum(r[arm]["checks"] for r in rows),
                "deferred": sum(r[arm]["status"] == "deferred" for r in rows),
            }
            for arm in ("sequential", "focused")
        },
    }
