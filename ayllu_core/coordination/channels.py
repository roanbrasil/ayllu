"""Logical conversations over the existing ordered Kafka room."""

import re

from ayllu_core.coordination.goals import REVIEWERS, view
from ayllu_core.runtime.harness import chat_limit

TAG = re.compile(r"^\[(chat|request|reply=([1-9][0-9]{0,18}))\] ")


def participants(row):
    sender = row.get("agent")
    target = row.get("target")
    if sender not in REVIEWERS or row.get("kind") != "message":
        return ()
    if target == "all" and TAG.match(str(row.get("text", ""))):
        return tuple(sorted(REVIEWERS))
    if target in REVIEWERS and sender != target:
        return tuple(sorted((sender, target)))
    return ()


def send(bus, thread, agent, recipients, text, request=False, reply_to=None):
    if (
        agent not in REVIEWERS
        or not recipients
        or len(set(recipients)) != len(recipients)
        or not set(recipients) <= set(REVIEWERS) - {agent}
    ):
        raise ValueError("Choose one or both other reviewers")
    text = " ".join(text.split())
    if not text or len(text.encode()) > chat_limit() or len(text.split()) > 40:
        raise ValueError("Use at most 40 words within the chat budget. Link evidence.")
    tag = "request" if request else "chat"
    if reply_to is not None:
        if request or reply_to < 1 or len(recipients) != 1:
            raise ValueError("Reply directly to the requester")
        rows = bus.read(reply_to - 1)
        parent = rows[0] if rows else {}
        if not (
            parent.get("cursor") == reply_to
            and parent.get("thread") == thread
            and parent.get("agent") == recipients[0]
            and agent in participants(parent)
            and parent["text"].startswith("[request] ")
        ):
            raise ValueError("Unknown request in this conversation")
        tag = f"reply={reply_to}"
    event = bus.send(
        agent,
        f"[{tag}] {text}",
        "message",
        thread,
        recipients[0] if len(recipients) == 1 else "all",
        compact=True,
    )
    return {"cursor": event["cursor"], "to": recipients}


def read(bus, thread, agent, members, after):
    channel = tuple(sorted(members))
    if (
        agent not in (*REVIEWERS, "local")
        or (agent != "local" and agent not in channel)
        or not set(channel) <= set(REVIEWERS)
        or len(channel) != len(set(channel))
        or len(channel) < 2
    ):
        raise ValueError("Select a pair or all three reviewers")
    cursor = after
    messages = []
    for row in bus.read(after):
        if row.get("thread") == thread and participants(row) == channel:
            if len(messages) >= 4:
                break
            text = row["text"].encode()
            limit = chat_limit()
            messages.append(
                {
                    "cursor": row["cursor"],
                    "from": row["agent"],
                    "text": text[:limit].decode(errors="ignore"),
                    **({"truncated": True} if len(text) > limit else {}),
                }
            )
        cursor = row["cursor"]
    return {"members": channel, "after": cursor, "messages": messages}


def observe(state, row, now):
    members = participants(row)
    if not members:
        return
    match = TAG.match(str(row.get("text", "")))
    if not match:
        return
    sender = row["agent"]
    key = "-".join(members)
    channels = state.setdefault("channels", {})
    channels[key] = {"cursor": row["cursor"], "sender": sender}
    pending = state.setdefault("questions", {})
    if match[1] == "request":
        pending[str(row["cursor"])] = {
            "sender": sender,
            "waiting": [a for a in members if a != sender],
            "at": now,
        }
        while len(pending) > 128:
            del pending[min(pending, key=int)]
    elif match[2] in pending:
        q = pending[match[2]]
        if row["target"] == q["sender"] and sender in q["waiting"]:
            q["waiting"].remove(sender)
            if not q["waiting"]:
                del pending[match[2]]


def compact(g, offset):
    if offset < 0:
        raise ValueError("Use a nonnegative offset")
    snapshot = view(g)
    keys = snapshot["blockers"]
    page = {}
    for key in keys[offset : offset + 10]:
        item = g["items"].get(key, {})
        work = item.get("work", {})
        page[key] = {
            "owner": item.get("owner"),
            "summary": item.get("text", "")[:120],
            "work": {
                k: work[k]
                for k in ("agent", "ticket", "status", "reviewers", "acknowledged")
                if k in work
            },
        }
    state = g.get("coordination", {})
    return {
        "status": snapshot["status"],
        "reviewers": snapshot["reviewers"],
        "juror_model": g.get("juror_model"),
        "rotation": g.get("jury_policy", {}).get("state", "disabled"),
        "assistance": list(g.get("assistance", {}).values())[:5],
        "candidate_issue": snapshot["candidate_issue"],
        "run": g.get("manifest", {}).get("run"),
        "commit": g.get("commit"),
        "revision": g["revision"],
        "round": g["round"],
        "blockers": len(keys),
        "items": page,
        "next_offset": offset + 10 if len(keys) > offset + 10 else None,
        "peers": state.get("peers", {}),
        "channels": state.get("channels", {}),
    }
