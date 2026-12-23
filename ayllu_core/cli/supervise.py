"""Supervise the local demo. Restart only the service that exited."""

import signal
import subprocess
import sys
import time

from ayllu_core.coordination.cluster import TTL


def main():
    processes = {}
    services = [
        ["agent", "go"],
        ["agent", "node"],
        ["coordinator", "north"],
        ["coordinator", "south"],
        ["monitor"],
    ]
    commands = [[sys.executable, "-m", "ayllu_core", "fleet", *s] for s in services]
    commands.append(
        [sys.executable, "-m", "ayllu_core", "web", "--cluster", "--port", "18788"]
    )
    stopped = False

    def shutdown(*_):
        nonlocal stopped
        stopped = True

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)
    restart = {}
    try:
        while not stopped:
            for index, command in enumerate(commands):
                child = processes.get(index)
                if child and child.poll() is not None:
                    print(command[1:], "exited", child.returncode, flush=True)
                    del processes[index]
                    restart[index] = time.monotonic() + TTL + 1
                if index not in processes and time.monotonic() >= restart.get(index, 0):
                    processes[index] = subprocess.Popen(command)
            time.sleep(1)
    finally:
        for child in processes.values():
            child.terminate()
        for child in processes.values():
            child.wait()


if __name__ == "__main__":
    main()
