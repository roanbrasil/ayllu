"""Page-scoped MCP context. Retain fingerprints only, never mission payloads."""

import time
from collections import OrderedDict
from threading import Lock

from .channels import compact
from .goals import digest
from .pulse import TTL


class GoalDeltas:
    def __init__(self, capacity=256):
        self.capacity = capacity
        self.pages = OrderedDict()
        self.lock = Lock()

    def read(self, g, room, agent, offset=0, cursor=""):
        now = time.time()
        page = compact(g, offset)
        peers = {}
        for name, row in page["peers"].items():
            peers[name] = {
                **{
                    k: v
                    for k, v in row.items()
                    if k not in ("at", "reported", "source")
                },
                "expired": now - row.get("at", 0) >= TTL,
                "overdue": row.get("due") is not None and now >= row["due"],
            }
        page["peers"] = peers
        # Signal updates even when the compact text prefix and counts are identical.
        page["details"] = digest(
            [
                g.get(k)
                for k in ("evidence", "checks", "recommendations", "votes", "items")
            ]
            + [g.get("coordination", {}).get("questions", {})]
        )
        for key, entry in page["items"].items():
            job = g["items"].get(key, {}).get("work", {})
            if job.get("status") == "working":
                entry["work"]["expired"] = now >= job.get("expires", 0)
        scope = digest(
            [
                room,
                agent,
                g["id"],
                g["thread"],
                g["project"],
                offset,
                *[
                    page[k]
                    for k in (
                        "revision",
                        "commit",
                        "run",
                        "round",
                        "reviewers",
                        "juror_model",
                    )
                ],
            ]
        )
        hashes = {k: digest(v) for k, v in page.items()}
        item_hashes = {k: digest(v) for k, v in page["items"].items()}
        token = digest([scope, hashes])
        with self.lock:
            previous = self.pages.get((scope, cursor))
            self.pages[scope, token] = (hashes, item_hashes)
            self.pages.move_to_end((scope, token))
            while len(self.pages) > self.capacity:
                self.pages.popitem(last=False)
        result = {"cursor": token, "reset": previous is None}
        if previous is None:
            result["set"] = page
        elif token != cursor:
            old, old_items = previous
            result["set"] = {
                k: v
                for k, v in page.items()
                if k != "items" and old.get(k) != hashes[k]
            }
            if old_items != item_hashes:
                result["items"] = {
                    k: page["items"].get(k)
                    for k in sorted(old_items.keys() | item_hashes.keys())
                    if old_items.get(k) != item_hashes.get(k)
                }
        return result


deltas = GoalDeltas()
