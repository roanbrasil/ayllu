"""Recover explicitly configured user services after confirmed transient failures."""

import argparse
import re
import subprocess
import time

from ayllu_core.coordination.goals import REVIEWERS
from ayllu_core.coordination.pulse import TTL
from ayllu_core.runtime.workers import paused

from .providers import locked_out, recovery_block, reserve_probe


def mapping(value):
    role, _, unit = value.partition("=")
    if (
        role not in REVIEWERS
        or not re.fullmatch(r"ayllu-[a-z0-9][a-z0-9-]{0,90}\.service", unit)
        or unit == "ayllu-guardian.service"
    ):
        raise argparse.ArgumentTypeError("Expected reviewer=ayllu-worker-name.service")
    return role, unit


def inspect_unit(unit):
    result = subprocess.run(
        [
            "systemctl",
            "--user",
            "show",
            unit,
            "--property=ActiveState,Result,ExecMainStatus",
        ],
        capture_output=True,
        text=True,
        timeout=8,
        check=True,
    )
    return dict(
        line.split("=", 1) for line in result.stdout.splitlines() if "=" in line
    )


def inspect_clients(units):
    for role, unit in units:
        try:
            info = inspect_unit(unit)
        except (OSError, subprocess.SubprocessError):
            info = None
        yield role, unit, info


def recover_clients(g, units, now=None):
    """Persist intent before starting a unit. Only a new heartbeat rearms recovery."""
    now = time.time() if now is None else now
    starts = []
    for role, unit, info in units:
        data = g.setdefault("client_recovery", {}).setdefault(role, {})
        peer = g.get("coordination", {}).get("peers", {}).get(role, {})
        at = peer.get("at", 0)

        if paused(role) or locked_out(g, role, now):
            data["status"] = "provider_paused"
            continue
        if recovery_block(g, role, now):
            data["status"] = "reviewer_error"
            continue
        if at > data.get("attempt", 0) and 0 <= now - at < TTL:
            data["confirmed_at"] = at
        if info is None:
            data["status"] = "manager_unavailable"
            continue
        waiting = data.get("attempt", 0) > data.get("confirmed_at", 0)
        if info.get("ActiveState") != "failed":
            if info.get("ActiveState") != "active":
                data["status"] = "inactive"
            elif waiting:
                data["status"] = "awaiting_heartbeat"
            elif at and 0 <= now - at < TTL:
                data["status"] = "confirmed"
            else:
                data["status"] = "unconfirmed"
            continue
        if waiting:
            data["status"] = "manual_intervention"
            continue
        if info.get("Result") not in (
            "signal",
            "core-dump",
            "timeout",
            "watchdog",
        ) and not (
            info.get("Result") == "exit-code" and info.get("ExecMainStatus") == "75"
        ):
            data["status"] = "manual_intervention"
            continue
        if not reserve_probe(g, role, now):
            data["status"] = "provider_paused"
            continue
        data.update(attempt=now, status="awaiting_heartbeat")
        starts.append((role, unit))
    return starts


def launch_clients(store, starts):
    for role, unit in starts:
        try:
            subprocess.run(
                ["systemctl", "--user", "start", unit],
                timeout=20,
                check=True,
                capture_output=True,
            )
        except (OSError, subprocess.SubprocessError):
            with store.transaction() as g:
                g["client_recovery"][role]["status"] = "start_failed"
