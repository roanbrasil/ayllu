"""One supervisor per mission, with read-only Linux lock diagnostics."""

import fcntl
import os
import re
import sys
from contextlib import contextmanager
from pathlib import Path


def lock_pid(stat):
    """Match the open inode, never a saved PID or a process name."""
    identity = (os.major(stat.st_dev), os.minor(stat.st_dev), stat.st_ino)
    try:
        with Path("/proc/locks").open() as lines:
            for line in lines:
                parts = line.split()
                if len(parts) < 6 or parts[1:4] != ["FLOCK", "ADVISORY", "WRITE"]:
                    continue
                major, minor, inode = parts[5].split(":")
                if (int(major, 16), int(minor, 16), int(inode)) == identity:
                    pid = int(parts[4])
                    return pid if pid > 0 else None
    except (ValueError, OSError):
        pass
    return None


def manager(pid):
    if pid is None:
        return "unknown", None
    try:
        groups = Path(f"/proc/{pid}/cgroup").read_text().splitlines()
    except OSError:
        return "unknown", None
    for line in groups:
        path = line.split(":", 2)[-1]
        unit = path.rsplit("/", 1)[-1]
        if re.fullmatch(r"ayllu[-@][a-zA-Z0-9_.@-]+\.service", unit):
            return ("systemd-user" if "/user.slice/" in path else "systemd"), unit
        if unit.endswith(".service"):
            return "service", None
    return ("manual", None) if groups else ("unknown", None)


def owner(path):
    from ayllu_core.cli.doctor import held

    for name in ("guardian", "recovery", "coordinator"):
        lock = path.with_suffix("." + name)
        if not held(lock):
            continue
        try:
            stat = lock.stat()
        except FileNotFoundError:
            continue
        pid = lock_pid(stat)
        source, unit = manager(pid)
        if not held(lock):
            continue
        if source == "systemd-user":
            advice = f"Check systemctl --user status {unit}. Keep it running or stop that unit before switching."
        elif source == "manual":
            advice = "Confirm the foreground Guardian and stop it with Ctrl+C in its terminal before switching."
        else:
            advice = "Verify the owning service or terminal before stopping it. Never signal a process by PID alone."
        return {
            "mode": name,
            "pid": pid,
            "source": source,
            "unit": unit,
            "handoff": advice
            + " Wait for doctor to report no owner before starting one replacement. Never delete lock files.",
        }
    return None


def conflict(path):
    info = owner(path)
    if not info:
        message = "Guardian ownership changed. Check ayllu doctor before retrying."
    else:
        message = f"Mission already supervised ({info['mode']}, {info['source']}, PID {info['pid'] or 'unknown'}). {info['handoff']}"
    print(message, file=sys.stderr, flush=True)
    return SystemExit(73)


@contextmanager
def exclusive(path, mode):
    """Serialize startup across modes and respect earlier single-mode locks."""
    from ayllu_core.cli.doctor import held

    other = "recovery" if mode == "guardian" else "guardian"
    with path.with_suffix(".coordinator").open("a") as shared:
        try:
            fcntl.flock(shared, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise conflict(path) from None
        if held(path.with_suffix("." + other)):
            raise conflict(path)
        with path.with_suffix("." + mode).open("a") as specific:
            try:
                fcntl.flock(specific, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise conflict(path) from None
            yield
