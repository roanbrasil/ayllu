"""Deterministic reviewer routing from a mission snapshot."""

import hashlib
import time
from collections import Counter

from ayllu_core.runtime.workers import paused

from .goals import REVIEWERS


def unavailable(g, role, now):
    state = g.get("coordination", {})
    peer = state.get("peers", {}).get(role)
    return bool(
        paused(role)
        or role in g.get("errors", {})
        or g.get("client_access", {}).get(role, {}).get("until", 0) > now
        or (
            peer
            and (
                peer.get("mode") == "blocked"
                or now - peer["at"] >= state.get("ttl", 900)
            )
        )
    )


def outstanding(job):
    if job.get("status") == "draft":
        return [job["validator"]]
    if job.get("status") == "submitted":
        return [
            r for r in job.get("reviewers", []) if r not in job.get("approvals", {})
        ]
    return []


class Router:
    def __init__(self, g, now=None):
        self.g = g
        self.now = time.time() if now is None else now
        self.load = Counter()
        self.history = Counter()
        for item in g["items"].values():
            job = item.get("work", {})
            if item.get("resolution"):
                for role in job.get("approvals", {}):
                    self.history[role, item.get("kind")] += 1
                continue
            self.load.update(outstanding(job))
            if job.get("status") == "working":
                self.load[job["agent"]] += 1
            elif not job and item.get("closure") != "maintainer":
                self.load[item.get("owner")] += 1

    def choose(self, key, options=REVIEWERS, exclude=()):
        item = self.g["items"].get(key, {})
        peers = self.g.get("coordination", {}).get("peers", {})

        def rank(role):
            peer = peers.get(role, {})
            profile = self.g.get("review_profiles", {}).get(role, {})
            kind = item.get("kind")
            return (
                paused(role),
                unavailable(self.g, role, self.now),
                role not in peers,
                self.load[role] + int(peer.get("mode") == "working"),
                kind not in profile.get("skills", []),
                -min(3, self.history[role, kind]) if kind else 0,
                profile.get("cost", float("inf")),
                hashlib.sha256(f"{key}/{role}".encode()).digest(),
            )

        role = min((r for r in options if r not in exclude), key=rank)
        self.load[role] += 1
        return role

    def independent(self, key, agent):
        item = self.g["items"][key]
        if item.get("closure") == "maintainer":
            raise ValueError("Private review requires a maintainer")
        options = [
            r
            for r in REVIEWERS
            if r not in (agent, item.get("agent"))
            and not unavailable(self.g, r, self.now)
        ]
        return self.choose(key, options) if options else None
