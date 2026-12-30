"""Opt-in account cooldowns. No room identifiers or provider output cross this boundary."""

import hashlib
import os
import sqlite3
from contextlib import closing

from ayllu_core.runtime.team import STATE

SHARED = {"ProviderUnavailable", "QuotaExhausted", "RateLimited"}
WINDOW = 300


def account(g, role):
    if g.get("offline_simulation") or role not in ("claude", "codex", "gemini"):
        return None
    label = os.environ.get("AYLLU_PROBE_ACCOUNT_" + role.upper(), "").strip()
    if label:
        return hashlib.sha256(f"{role}/{label}".encode()).hexdigest()
    return None


def exchange(key, now, operation="read", *, error=None, until=None):
    """Serialize competing probes across processes. Return (block reason, deadline)."""
    if not key:
        return None, 0
    path = STATE / "provider-probes.sqlite3"
    try:
        if operation == "read" and not path.exists():
            return None, 0
        with closing(sqlite3.connect(path, timeout=2)) as db, db:
            if operation != "read":
                db.execute("BEGIN IMMEDIATE")
            db.execute("""CREATE TABLE IF NOT EXISTS outages (
                account TEXT PRIMARY KEY, error TEXT NOT NULL, deadline REAL NOT NULL,
                probe REAL)""")
            row = db.execute(
                "SELECT error,deadline,probe FROM outages WHERE account=?", (key,)
            ).fetchone()
            if operation == "failed":
                if error in SHARED and (not row or until >= row[1]):
                    db.execute(
                        "INSERT OR REPLACE INTO outages VALUES (?,?,?,NULL)",
                        (key, error, until),
                    )
                return None, 0
            if not row:
                return None, 0
            reason, deadline, probe = row
            if operation == "success":
                if probe == now:
                    db.execute("DELETE FROM outages WHERE account=?", (key,))
                return None, 0
            end = max(deadline, probe + WINDOW if probe is not None else 0)
            if end > now:
                return reason, end
            if operation == "reserve":
                db.execute("UPDATE outages SET probe=? WHERE account=?", (now, key))
            return None, 0
    except sqlite3.Error:
        # A broken coordinator must not start competing clients.
        return "ProviderUnavailable", now + WINDOW
