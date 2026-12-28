"""Atomic reservations for managed mission calls on one local goal store."""

import time
import uuid
from contextlib import contextmanager


class BudgetStop(ValueError):
    """A call was not admitted."""


OPTIONAL = {"summary", "coordinate", "operations", "triage"}


def configure(g, limit, reserve=None, review_percent=None):
    if (
        type(limit) != int
        or limit < 0
        or (
            review_percent is not None
            and (type(review_percent) is not int or not 0 <= review_percent <= 100)
        )
        or (reserve is not None and (type(reserve) != int or reserve < 1))
    ):
        raise ValueError(
            "Use a nonnegative limit, positive reservation and review percentage from 0 to 100"
        )
    state = g.setdefault(
        "token_budget",
        {
            "spent": 0,
            "pending": {},
            "usage": {},
            "started": time.time(),
            "reserve": 4096,
        },
    )
    state["limit"] = limit
    if reserve is not None:
        state["reserve"] = reserve
    if review_percent is not None:
        state["review_percent"] = review_percent
    state.pop("denied", None)


def allocation(g, remaining):
    """Protect outstanding work once, including when reviewers are in flight."""
    from .goals import jury

    b = g["token_budget"]
    percent = b["review_percent"]
    items = {
        key
        for key, row in g.get("items", {}).items()
        if row.get("closure") == "peer" and not row.get("resolution")
    }
    seats = set(jury(g)).difference(g.get("recommendations", {}))
    for hold in b["pending"].values():
        if hold.get("unconfirmed") or hold.get("round") != g.get("round"):
            continue
        route = hold["route"]
        if route.endswith("/review"):
            items.discard(hold.get("item"))
        elif route.endswith("/recommend"):
            seats.discard(route.partition("/")[0])
    unit = b["reserve"]
    estimates = {seat: unit for seat in seats}
    for route, row in b["usage"].items():
        agent = route.partition("/")[0]
        if route.endswith("/review"):
            unit = max(unit, row["peak"])
        elif agent in seats and route.endswith("/recommend"):
            estimates[agent] = max(estimates[agent], row["peak"])
    demand = unit * len(items) + sum(estimates.values())
    protected = min(remaining, demand, b["limit"] * percent // 100)
    return {
        "percent": percent,
        "reviews_due": len(items),
        "recommendations_due": len(seats),
        "estimated_demand": demand,
        "protected": protected,
        "optional_remaining": remaining - protected,
    }


def status(g):
    b = g.get("token_budget")
    if b is None:
        return {"state": "unconfigured"}
    held = sum(x["tokens"] for x in b["pending"].values())
    committed = b["spent"] + held
    left = b["limit"] - committed
    level = (
        "exhausted"
        if left <= 0
        else "warning"
        if committed * 5 >= b["limit"] * 4 or b.get("denied")
        else "active"
    )
    return {
        "state": level,
        **(
            {"allocation": allocation(g, max(0, left))}
            if b.get("review_percent")
            else {}
        ),
        "spent": b["spent"],
        "limit": b["limit"],
        "held": held,
        "remaining": max(0, left),
        "pending": len(b["pending"]),
        "reserve": b["reserve"],
        "denied": b.get("denied"),
        "usage": b["usage"],
        "started": b["started"],
    }


def reserve(g, agent, model, phase, item="", retry=False):
    b = g.get("token_budget")
    if b is None:
        return None
    if item and item not in g.get("items", {}):
        raise ValueError("Unknown mission item")
    route = f"{agent}/{model}/{phase}"
    forecast = max(b["reserve"], b["usage"].get(route, {}).get("peak", 0))
    current = status(g)
    if forecast > current["remaining"]:
        b["denied"] = {"route": route, "tokens": forecast}
        return False
    if (
        phase in OPTIONAL
        and "allocation" in current
        and forecast > current["allocation"]["optional_remaining"]
    ):
        b["denied"] = {"route": route, "tokens": forecast, "reason": "review_capacity"}
        return False
    ticket = uuid.uuid4().hex
    b["pending"][ticket] = {
        "route": route,
        "tokens": forecast,
        "at": time.time(),
        "round": g.get("round"),
        "item": item,
        "retry": retry,
    }
    b.pop("denied", None)
    return ticket


def settle(g, ticket, counts):
    b = g.get("token_budget")
    if not b or ticket not in b["pending"]:
        raise ValueError("Unknown or already settled reservation")
    if not counts or any(type(n) != int or n < 0 for pair in counts for n in pair):
        raise ValueError("Keep reservation pending until usage is known")
    total = sum(i + o for i, o in counts)
    item = b["pending"].pop(ticket)
    b["spent"] += total
    if item.get("item"):
        tasks = b.setdefault("tasks", {})
        key = item["item"]
        tasks[key] = tasks.get(key, 0) + total
    if item.get("retry"):
        b["retry_tokens"] = b.get("retry_tokens", 0) + total
    route = b["usage"].setdefault(item["route"], {"calls": 0, "tokens": 0, "peak": 0})
    route["calls"] += 1
    route["tokens"] += total
    route["peak"] = max(route["peak"], total)
    b.pop("denied", None)


@contextmanager
def admission(store, agent, model, phase, item="", retry=False):
    with store.transaction() as g:
        ticket = reserve(g, agent, model, phase, item, retry)
    if ticket is False:
        raise BudgetStop("Insufficient mission tokens")
    with account(store, ticket) as counts:
        yield counts


@contextmanager
def account(store, ticket):
    counts = []
    try:
        yield counts
    finally:
        if ticket:
            with store.transaction() as g:
                if counts and all(
                    type(n) == int and n >= 0 for pair in counts for n in pair
                ):
                    settle(g, ticket, counts)
                else:
                    g["token_budget"]["pending"][ticket]["unconfirmed"] = True


def client_reserve(g, agent, model, item=""):
    if not model.strip() or len(model) > 128 or not model.isprintable():
        raise ValueError("Invalid model identifier")
    if "token_budget" not in g:
        return {"state": "unconfigured"}
    for ticket, hold in g["token_budget"]["pending"].items():
        if hold.get("client") == agent:
            return {"state": "pending", "model": hold["model"], "ticket": ticket}
    ticket = reserve(g, agent, model, "client", item)
    if not ticket:
        return {"state": "deferred"}
    hold = g["token_budget"]["pending"][ticket]
    hold.update(client=agent, model=model)
    return {"state": "reserved", "ticket": ticket, "tokens": hold["tokens"]}


def client_settle(g, ticket, agent, model, inputs, outputs):
    hold = g.get("token_budget", {}).get("pending", {}).get(ticket, {})
    if hold.get("client") != agent or hold.get("model") != model:
        raise ValueError("Expected this client's current model reservation")
    settle(g, ticket, [(inputs, outputs)])
