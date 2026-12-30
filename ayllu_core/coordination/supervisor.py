"""Local liveness signals and bounded restart decisions. No model calls."""

import fcntl
import json
import os
import socket
import sys
import time
from contextlib import contextmanager

from .goals import loop_path


@contextmanager
def exclusive_juror(path):
    with path.with_suffix(".juror-lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("A local juror already owns this mission", file=sys.stderr)
            raise SystemExit(73) from None
        yield


def juror_tick(path, state, model):
    """Only notify after a completed MCP cycle, never from a timer thread."""
    data = {"pid": os.getpid(), "at": time.time(), "state": state, "model": model}
    tmp = path.with_suffix(".juror-tmp")
    tmp.write_text(json.dumps(data))
    tmp.replace(path.with_suffix(".juror-health"))
    target = os.getenv("NOTIFY_SOCKET")
    if not target or os.getenv("WATCHDOG_PID", str(os.getpid())) != str(os.getpid()):
        return
    if target.startswith("@"):
        target = "\0" + target[1:]
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
        sock.settimeout(1)
        sock.sendto(b"WATCHDOG=1", target)


def read_health(path):
    try:
        data = json.loads(path.read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def progress_signals(g, now):
    """Report only lease and proof timing. A chat heartbeat cannot refresh proof."""
    from .assignments import LEASE_SECONDS

    result = {}
    for key, item in g.get("items", {}).items():
        job = item.get("work", {})
        if (
            item.get("resolution")
            or item.get("closure") == "maintainer"
            or job.get("status") != "working"
        ):
            continue
        last = job.get("last_proof") or job.get("claimed")
        if last is None:
            continue
        age = max(0, int(now - last))
        deadline = min(last + LEASE_SECONDS, job["expires"])
        if now >= deadline:
            status = "stalled"
        elif deadline - now <= 300:
            status = "checkpoint_due"
        else:
            status = "working"
        result[key] = {
            "owner": job["agent"],
            "state": status,
            "age_s": age,
            "due": deadline,
            "proof": bool(job.get("last_proof")),
        }
    return result


def snapshot(path, now, g=None):
    from ayllu_core.cli.doctor import held

    from .ownership import owner
    from .pulse import REVIEWERS, inbox_health

    goal = g or {}

    data = read_health(path.with_suffix(".juror-health"))
    running = held(path.with_suffix(".juror-lock"))
    age = now - data.get("at", 0)
    data["health"] = (
        "offline" if not running else "responsive" if 0 <= age < 240 else "unconfirmed"
    )
    validation = read_health(path.with_suffix(".validation-health"))
    if validation and not held(path.with_suffix(".recovery")):
        validation["state"] = "offline"
    validation.pop("checkout", None)
    return {
        "guardian_owner": owner(path),
        "inboxes": {
            role: inbox_health(
                goal.get("coordination", {}), role, goal.get("round"), now
            )
            for role in REVIEWERS
        },
        "local_juror": data,
        "assignments": progress_signals(g or {}, now),
        "validation": validation,
    }


class ValidationSupervisor:
    """Track completed poll cycles separately from process existence."""

    def __init__(self, store, plan):
        self.store = store
        self.file = store.path.with_suffix(".validation-health")
        self.data = read_health(self.file)
        jobs = json.loads(plan.read_text())
        self.limit = 300 + sum(float(job.get("timeout", 180)) for job in jobs.values())
        self.last_poll = None
        self.last_progress = None

    def write(self, **fields):
        self.data.update(fields)
        tmp = self.file.with_suffix(".validation-tmp")
        tmp.write_text(json.dumps(self.data))
        tmp.replace(self.file)

    def select(self, checkout):
        self.path = loop_path(checkout, self.store.room, self.store.thread)
        if self.data.get("checkout") != str(checkout):
            self.data = {}
            self.write(checkout=str(checkout), failures=0, retry_at=0, state="selected")

    def started(self, pid):
        for key in ("last_poll", "reason"):
            self.data.pop(key, None)
        self.last_poll = read_health(self.path).get("last_poll")
        self.last_progress = time.monotonic()
        self.write(pid=pid, state="starting", started=time.time(), limit_s=self.limit)

    def stalled(self):
        poll = read_health(self.path).get("last_poll")
        if poll and poll != self.last_poll and 0 <= time.time() - poll < 90:
            self.last_poll = poll
            self.last_progress = time.monotonic()
            self.write(state="running", last_poll=poll, failures=0, retry_at=0)
        return time.monotonic() - self.last_progress >= self.limit

    def failure(self, child):
        if child.poll() is not None:
            return "exited"
        if self.stalled():
            return "no_completed_poll"
        return None

    def failed(self, reason):
        failures = self.data.get("failures", 0) + 1
        delay = min(900, 30 * 2 ** min(failures - 1, 5))
        self.write(
            state="backoff",
            reason=reason,
            failures=failures,
            retry_at=time.time() + delay,
            pid=None,
        )

    def ready(self):
        return time.time() >= self.data.get("retry_at", 0)
