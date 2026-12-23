"""Private local verifier history. Public messages never confer reputation."""

import sqlite3
from contextlib import closing

from ayllu_core.runtime.team import STATE


class Evidence:
    def __init__(self, scope, path=STATE / "evidence.db"):
        self.scope, self.path = scope, path
        with closing(sqlite3.connect(path)) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS results(
                scope TEXT, run TEXT, kind TEXT, agent TEXT, model TEXT,
                passed INTEGER, tokens INTEGER, PRIMARY KEY(scope,run))""")

    def save(self, run, kind, agent, model, passed, tokens, *, replay=False):
        if type(passed) is not bool or (
            tokens is not None and (type(tokens) is not int or tokens < 0)
        ):
            raise ValueError("Invalid verdict or measurement")
        with closing(sqlite3.connect(self.path)) as db:
            if replay:
                db.execute("BEGIN IMMEDIATE")
                row = db.execute(
                    "SELECT kind,agent,model,passed,tokens FROM results WHERE scope=? AND run=?",
                    (self.scope, run),
                ).fetchone()
                if row == (kind, agent, model, int(passed), tokens):
                    return
            db.execute(
                "INSERT INTO results VALUES(?,?,?,?,?,?,?)",
                (self.scope, run, kind, agent, model, int(passed), tokens),
            )
            db.commit()

    def scores(self, kind):
        with closing(sqlite3.connect(self.path)) as db:
            rows = db.execute(
                """SELECT agent,model,count(*),sum(passed),count(tokens),sum(tokens)
                FROM results WHERE scope=? AND kind=? GROUP BY agent,model ORDER BY agent,model""",
                (self.scope, kind),
            ).fetchall()
        return [
            {
                "agent": a,
                "model": m,
                "attempts": n,
                "passed": w,
                "observed": count,
                "rate": (w + 1) / (n + 2),
                "mean_tokens": total / n if count == n else None,
                "tokens_per_pass": total / w if count == n and w else None,
            }
            for a, m, n, w, count, total in rows
        ]

    def decide(self, kind, candidates, budget=None):
        if not candidates or (budget is not None and budget < 1):
            raise ValueError("Expected candidates and a positive token budget")
        history = {(r["agent"], r["model"]): r for r in self.scores(kind)}
        ranked = []
        for index, pair in enumerate(candidates):
            row = history.get(pair)
            if not row or row["attempts"] < 3 or not row["passed"]:
                continue
            cost = row["tokens_per_pass"]
            if budget is not None and (cost is None or cost > budget):
                continue
            ranked.append(
                (-row["rate"], cost if cost is not None else float("inf"), index)
            )
        if ranked:
            return candidates[min(ranked)[2]]
        if budget is not None:
            return None
        return next(
            (p for p in candidates if history.get(p, {}).get("attempts", 0) < 3), None
        )
