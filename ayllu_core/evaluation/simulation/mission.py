"""Offline drills using production mission transitions and synthetic participants."""

import json
import random

from ayllu_core.coordination import (
    assignments,
    budget,
    closure,
    goals,
    integration,
    progress,
    providers,
    release,
)
from ayllu_core.coordination.readiness import report


def require(condition, message):
    if not condition:
        raise ValueError(message)


class Mission:
    def __init__(self, seed):
        self.events = []
        self.peers = list(goals.REVIEWERS)
        random.Random(seed).shuffle(self.peers)
        self.author, self.reviewer, self.third = self.peers
        g = self.g = goals.create(
            "/simulation", "offline", "Validate fixture", ["Review synthetic change"]
        )
        g["offline_simulation"] = True
        closure.configure(g, [])
        g["items"]["C1"]["owner"] = self.author
        g.update(
            commit="a" * 40,
            revision="r",
            signature="s",
            clean=True,
            live=True,
            check_plan="unit",
            checks={"unit": "passed"},
            progress_plan="fixture",
        )
        g["manifest"] = {
            "commit": g["commit"],
            "project": g["project"],
            "run": "one",
            "checks": "unit",
            "plan": "p",
        }
        checks = {name: "passed" for name in sorted(release.CATEGORIES)}
        g["operations"] = {
            "base": g["commit"],
            "run": "one",
            "plan": "p",
            "status": "passed",
            "checks": checks,
        }
        release.configure(g, {name: name for name in checks})
        budget.configure(g, 1000, 100)
        self.event("assigned", self.author)

    def event(self, action, actor="chair", **details):
        self.events.append(
            dict(step=len(self.events) + 1, action=action, actor=actor, **details)
        )

    def review(self):
        g = self.g
        author = g["items"]["C1"]["owner"]
        peer = next(
            r for r in self.peers if r != author and r not in g.get("client_access", {})
        )
        ticket = assignments.transition(g, author, "claim", "C1", "r")["ticket"]
        assignments.transition(
            g, author, "submit", "C1", "r", ticket, "fixture passed", reviewers=[peer]
        )
        self.event("submitted", author)
        assignments.transition(g, peer, "acknowledge", "C1", "r", ticket)
        assignments.transition(g, peer, "accept", "C1", "r", ticket, "checked fixture")
        require(
            g["items"]["C1"]["resolution"]["agent"] == peer and peer != author,
            "Missing peer review",
        )
        self.event("accepted", peer)

    def vote(self, action, role):
        g = self.g
        goals.update(
            g,
            role,
            g["round"],
            action,
            "fixture",
            "synthetic evidence",
            juror_model=g.get("juror_model") if role == "local" else None,
        )
        self.event(action, role)

    def consensus(self):
        for action in ("recommend", "approve"):
            for role in goals.jury(self.g):
                require(report(self.g)["decision"] == "hold", "Premature approval")
                self.vote(action, role)

    def baseline(self):
        self.review()
        self.consensus()

    def outage(self, reason="ProviderUnavailable"):
        g = self.g
        progress.observe(g, 100)
        providers.failed(g, self.author, reason, 100)
        require(providers.locked_out(g, self.author, 101) == reason, "Cooldown missing")
        self.event(reason, self.author)
        require(providers.redirect(g, "C1", self.author, 101), "Failover failed")
        replacement = g["items"]["C1"]["owner"]
        require(replacement != self.author and not g["votes"], "Invalid substitution")
        self.event("reassigned", replacement)
        self.review()
        until = g["client_access"][self.author]["until"]
        require(
            not providers.locked_out(g, self.author, until), "Cooldown did not expire"
        )
        providers.recovered(g, self.author, until)
        require(self.author not in g["client_access"], "Provider still blocked")
        self.event("recovered", self.author, elapsed=until - 100)
        self.consensus()

    def quota(self):
        self.outage("QuotaExhausted")

    def stall(self):
        g = self.g
        job = assignments.transition(g, self.author, "claim", "C1", "r")
        start = job["claimed"]
        progress.observe(g, start)
        g["coordination"] = {
            "peers": {self.author: {"at": job["expires"] - 1, "mode": "working"}}
        }
        progress.observe(g, job["expires"] - 1)
        self.event("heartbeat", self.author, elapsed=assignments.LEASE_SECONDS - 1)
        progress.observe(g, job["expires"] + 1)
        owner = g["items"]["C1"]["owner"]
        require(
            owner != self.author and not g["items"]["C1"].get("work"),
            "Lease retained without progress",
        )
        self.event(
            "expired and reassigned", owner, elapsed=assignments.LEASE_SECONDS + 1
        )
        self.baseline()

    def exhausted(self):
        g = self.g
        ticket = budget.reserve(g, "local", "fixture", "plan", "C1")
        budget.settle(g, ticket, [(800, 200)])
        require(
            budget.reserve(g, "local", "fixture", "plan", "C1") is False,
            "Overspend admitted",
        )
        require(
            budget.status(g)["spent"] == 1000 and not progress.funded(g),
            "Budget accounting drift",
        )
        self.event("reservation denied", "local", tokens=1000)

    def restart(self):
        g = self.g
        g["integration"] = {"status": "running", "id": "fixture"}
        self.event("interrupted")
        self.g = g = json.loads(json.dumps(g))
        previous = len(g["history"])
        integration.recover_interrupted(g)
        count = len(g["history"])
        integration.recover_interrupted(g)
        require(
            g["integration"]["status"] == "interrupted"
            and len(g["history"]) == count
            and count == previous + 1,
            "Unsafe recovery",
        )
        self.event("operator inspection required")

    def stale(self):
        self.review()
        for role in self.peers:
            self.vote("recommend", role)
        self.g["operations"]["run"] = "old"
        try:
            self.vote("approve", self.author)
        except ValueError:
            require(
                not self.g["votes"]
                and set(release.gates(self.g).values()) == {"stale"},
                "Stale evidence accepted",
            )
            self.event("stale evidence rejected")
            return
        raise ValueError("Stale approval allowed")

    def rotation(self):
        self.review()
        for role in self.peers:
            self.vote("recommend", role)
        self.vote("approve", self.author)
        g = self.g
        epoch = g["round"]
        goals.rotate(g, epoch, self.third, "local", "simulated outage", "qwen:fixture")
        require(
            epoch != g["round"] and not g["votes"] and not g["recommendations"],
            "Old votes retained",
        )
        self.event("replaced by local juror", self.third)
        self.consensus()

    def dissent(self):
        self.baseline()
        g = self.g
        self.vote("reject", self.author)
        key = next(k for k in g["items"] if k.startswith("R"))
        item = g["items"][key]
        for _ in range(2):
            self.event("independent review requested", item["owner"])
            release.mediate(g, key, item["mediation"]["until"])
        require(
            set(item["mediation"]["asked"]) == {self.reviewer, self.third}
            and item["owner"] == "operator"
            and not g["votes"],
            "Unresolved dissent bypassed",
        )
        self.event("escalated", "operator")
