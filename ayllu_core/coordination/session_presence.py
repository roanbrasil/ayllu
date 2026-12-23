"""Keep one client session visible without moving its ETA or casting votes."""

import asyncio
import logging
import time

from ayllu_core.coordination.assignments import LEASE_SECONDS
from ayllu_core.coordination.goals import REVIEWERS, view
from ayllu_core.coordination.pulse import TTL

INTERVAL = 300
LOG = logging.getLogger(__name__)


def _validate(store, role, cursor, ticket, now, *, extend=False):
    """Fence against a newer explicit status, snapshot change or reassigned ticket."""
    with store.transaction() as g:
        peer = g.get("coordination", {}).get("peers", {}).get(role, {})
        if view(g)["status"] == "production_ready" or peer.get("source") != cursor:
            return False
        if peer["mode"] == "idle" or not 0 <= now - peer["at"] < TTL:
            return False
        if ticket and peer["mode"] == "working":
            job = next(
                (
                    i["work"]
                    for i in g["items"].values()
                    if i.get("work", {}).get("ticket") == ticket
                ),
                None,
            )
            if (
                not job
                or job["agent"] != role
                or job["status"] != "working"
                or job["expires"] <= now
                or job["revision"] != g["revision"]
                or job["signature"] != g["signature"]
            ):
                return False
            # A responsive terminal alone cannot hold abandoned work indefinitely.
            limit = max(peer.get("due", 0), peer.get("reported", 0) + 3600) + TTL
            if now >= limit:
                return False
            if extend:
                job["expires"] = max(job["expires"], min(now + LEASE_SECONDS, limit))
    return True


def renew(store, bus, role, cursor, ticket, now):
    if not _validate(store, role, cursor, ticket, now):
        return False
    started = time.monotonic()
    bus.send(role, f"[session] {cursor}", "message", store.thread, "all")
    elapsed = int(time.monotonic() - started)
    return _validate(store, role, cursor, ticket, now + elapsed, extend=True)


class Presence:
    def __init__(self):
        self.tasks = {}
        self.tickets = {}

    def stop(self, thread):
        task = self.tasks.pop(thread, None)
        if task:
            task.cancel()
        self.tickets.pop(thread, None)

    def start(self, session, store, bus, role, mode, cursor, ticket=None):
        if role not in REVIEWERS or not cursor:
            return
        thread = store.thread
        previous = self.tickets.get(thread)
        self.stop(thread)
        if mode not in ("working", "waiting", "blocked"):
            return
        if mode == "working":
            self.tickets[thread] = ticket or previous
        self.tasks[thread] = asyncio.create_task(
            self.run(session, store, bus, role, cursor, self.tickets.get(thread))
        )

    async def run(self, session, store, bus, role, cursor, ticket):
        delay = INTERVAL
        last = time.monotonic()
        try:
            while True:
                await asyncio.sleep(delay)
                if time.monotonic() - last >= TTL:
                    return
                try:
                    await asyncio.wait_for(session.send_ping(), timeout=10)
                    if not await asyncio.to_thread(
                        renew, store, bus, role, cursor, ticket, time.time()
                    ):
                        return
                    last = time.monotonic()
                    delay = INTERVAL
                except Exception as error:  # noqa: BLE001 - transport failures must not fake a ping
                    LOG.warning("Session renewal failed (%s)", type(error).__name__)
                    delay = 30
        finally:
            if self.tasks.get(store.thread) is asyncio.current_task():
                self.tasks.pop(store.thread, None)
                self.tickets.pop(store.thread, None)
