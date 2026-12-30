"""Local and shared cooldowns for unavailable CLIs. Never store provider output."""

from . import shared_probe
from .goals import REVIEWERS, log

TRANSIENT = {"ReconnectTimeout", "ProviderUnavailable", "QuotaExhausted", "RateLimited"}
COOLDOWNS = {
    "ReconnectTimeout": 120,
    "QuotaExhausted": 3600,
    "RateLimited": 300,
    "ProviderUnavailable": 120,
    "AuthenticationRequired": 3600,
    "PolicyBlocked": 3600,
    "FileNotFoundError": 3600,
}


def reserve_probe(g, role, now):
    """Called under the mission lock, after selecting a real client operation."""
    entry = g.get("client_access", {}).get(role, {})
    if local_lock(entry, now):
        return False
    reason, _ = shared_probe.exchange(shared_probe.account(g, role), now, "reserve")
    if reason:
        return False
    if entry.get("reset_at"):
        entry["probe_until"] = now + shared_probe.WINDOW
    return True


def local_lock(entry, now):
    if max(entry.get("until", 0), entry.get("probe_until", 0)) > now:
        return entry.get("error")
    return None


def locked_out(g, role, now):
    entry = g.get("client_access", {}).get(role, {})
    return (
        local_lock(entry, now)
        or shared_probe.exchange(shared_probe.account(g, role), now)[0]
    )


def recovery_block(g, role, now):
    """Expired transient errors allow a bounded probe, never inferred success."""
    from ayllu_core.runtime.workers import paused

    if paused(role):
        return "paused"
    active = locked_out(g, role, now)
    if active:
        return active
    error = g.get("errors", {}).get(role)
    access = g.get("client_access", {}).get(role, {})
    if (
        error in TRANSIENT
        and access.get("error") == error
        and 0 < access.get("until", 0) <= now
    ):
        return None
    return error


def failed(g, role, reason, now, *, reset_at=None):
    from ayllu_core.runtime.reset import MAX_DELAY

    if (
        reason not in COOLDOWNS
        or g.get("client_access", {}).get(role, {}).get("until", 0) > now
    ):
        return
    table = g.setdefault("client_access", {})
    old = table.get(role, {})
    failures = old.get("failures", 0) + 1 if old.get("error") == reason else 1
    delay = COOLDOWNS[reason]
    if reason in TRANSIENT:
        delay = min(86400, delay * 2 ** min(failures - 1, 10))
    table[role] = {
        "error": reason,
        "since": now,
        "until": now + delay,
        "failures": failures,
    }
    if (
        reason in ("QuotaExhausted", "RateLimited")
        and type(reset_at) in (int, float)
        and now < reset_at <= now + MAX_DELAY
    ):
        table[role].update(until=reset_at, reset_at=reset_at)
    if reason in shared_probe.SHARED:
        shared_probe.exchange(
            shared_probe.account(g, role),
            now,
            "failed",
            error=reason,
            until=table[role]["until"],
        )
    log(g, "chair", "access_required", role, reason)
    g["pending"][-1].update(target="operator")


def recovered(g, role, started):
    shared_probe.exchange(shared_probe.account(g, role), started, "success")
    entry = g.get("client_access", {}).get(role)
    if entry and entry.get("since", 0) <= started:
        del g["client_access"][role]
        if g.get("errors", {}).get(role) in COOLDOWNS:
            g["errors"].pop(role)
        log(g, "chair", "provider_recovered", role, "Valid provider response")


def redirect(g, key, role, now):
    """Move only unclaimed planning or an untouched scheduler review."""
    from .reviewers import Router, unavailable

    item = g["items"][key]
    job = item.get("work", {})
    if item.get("resolution") or item.get("closure") != "peer":
        return False
    route = g["routes"][key]
    if not job and item.get("owner") == role:
        history = route["owners"]
        kind = "Planning"
    elif (
        job.get("managed_review")
        and job.get("status") == "submitted"
        and job.get("reviewers") == [role]
        and not job.get("acknowledged")
        and not job.get("approvals")
    ):
        history = route["reviewers"]
        kind = "Review"
    else:
        return False
    excluded = {role, item.get("owner"), item.get("agent"), job.get("agent"), *history}
    options = [r for r in REVIEWERS if r not in excluded and not unavailable(g, r, now)]
    if not options:
        return False
    skill = item.get("kind")
    qualified = [
        r
        for r in options
        if skill and skill in g.get("review_profiles", {}).get(r, {}).get("skills", [])
    ]
    replacement = Router(g, now).choose(key, qualified or options)
    history.append(role)
    if job:
        job.update(reviewers=[replacement], acknowledged={}, reassigned_at=now)
    else:
        item["owner"] = replacement
    row = g["progress"][key]
    row.update(
        owner=replacement,
        attempts=0,
        since=now,
        action=f"{kind} transferred from {role} to {replacement}",
    )
    for field in ("retry", "warned", "model", "awaiting_probe"):
        row.pop(field, None)
    reason = "skill match" if qualified else "available capacity"
    log(g, "chair", "provider_failover", key, f"{role} -> {replacement} ({reason})")
    g["pending"][-1].update(item=key, target=replacement)
    return True
