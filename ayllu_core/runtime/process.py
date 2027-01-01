"""Run one command in its own process group and never leave that group behind."""

import os
import signal
import subprocess
import time


def run_group(cmd, cwd, log, timeout, stop=None):
    """Return the exit code, or kill the whole group and raise TimeoutExpired.

    Setting the optional `stop` event from another thread ends the run early.
    """
    child = subprocess.Popen(
        cmd,
        cwd=cwd,
        stdin=subprocess.DEVNULL,
        stdout=log,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    deadline = time.monotonic() + timeout
    try:
        while True:
            left = max(deadline - time.monotonic(), 0)
            try:
                return child.wait(min(left, 0.2) if stop else left)
            except subprocess.TimeoutExpired:
                if time.monotonic() >= deadline or (stop and stop.is_set()):
                    raise
    except BaseException:
        try:
            os.killpg(child.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        child.wait()
        raise
