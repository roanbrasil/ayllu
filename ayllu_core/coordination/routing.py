"""Opt-in routing for bounded mission calls. Never changes jury identities."""

import os
import re
import time
from urllib.parse import urlsplit

import httpx

from .intelligence import select


def enabled():
    return os.getenv("AYLLU_ADAPTIVE_ROUTING") == "1"


def complex_task(text):
    return bool(
        re.search(
            r"\b(security|segurança|failover|concurrency|concorrência|durability|migration|migração|recovery|architecture|arquitetura|consensus|consenso)\b",
            text,
            re.IGNORECASE,
        )
    )


def review_tier(task, attempt, analysis, budget):
    advanced = os.getenv("AYLLU_ADVANCED") == "1"
    if not enabled():
        return ("advanced" if attempt and advanced else "standard"), "fixed policy"
    pressure = budget["state"] == "warning"
    if attempt and advanced and not pressure:
        return "advanced", "retry with explicit opt-in"
    if analysis and not attempt and not complex_task(task):
        return "routine", "coverage planning"
    if pressure:
        return "standard", "budget warning"
    return (
        "standard",
        "independent review" if not analysis else "complex planning or retry",
    )


def local_host():
    host = os.getenv("OLLAMA_HOST", "http://127.0.0.1:11434").rstrip("/")
    url = urlsplit(host)
    if (
        url.scheme not in ("http", "https")
        or url.hostname not in ("localhost", "127.0.0.1", "::1")
        or url.username is not None
        or url.query
        or url.fragment
        or url.path
    ):
        raise ValueError("Expected loopback Ollama")
    return host


def planner(default, items, pressure, history=None, decision=None):
    if not enabled():
        return default
    small = os.getenv("AYLLU_QWEN_SMALL", default)
    large = os.getenv("AYLLU_QWEN_LARGE", default)
    demanding = len(items) >= 5 or any(complex_task(t) for t in items.values())
    candidates = (
        [small, default] if pressure or not demanding else [large, default, small]
    )
    if not pressure and not demanding:
        candidates.append(large)
    data = (
        httpx.get(local_host() + "/api/tags", timeout=3, trust_env=False)
        .raise_for_status()
        .json()
    )
    rows = data.get("models") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        raise TypeError("Missing model inventory")
    installed = {
        r["name"]: r["digest"]
        if isinstance(r.get("digest"), str) and len(r["digest"]) <= 128
        else ""
        for r in rows
        if isinstance(r, dict) and isinstance(r.get("name"), str)
    }
    eligible = {
        m: installed[m]
        for m in candidates
        if m.startswith("qwen") and m in installed and not m.endswith("-cloud")
    }
    if not eligible:
        raise ValueError("No eligible Qwen model")
    if decision is None:
        return next(iter(eligible))
    kind = "complex" if demanding else "routine"
    model, reason, stats = select(eligible, history or [], kind, time.time(), pressure)
    decision.update(
        model=model, version=eligible[model], kind=kind, reason=reason, stats=stats
    )
    return model
