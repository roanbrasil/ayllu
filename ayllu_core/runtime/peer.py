"""Loopback mesh. Each client owns a bounded replay buffer and an independent cursor."""

import atexit
import fcntl
import json
import math
import subprocess
import threading
import uuid
from collections import deque
from pathlib import Path

from ayllu_core.runtime.harness import limit_bytes

ROOT = Path(__file__).resolve().parents[2]


def valid(event):
    return (
        isinstance(event, dict)
        and set(event)
        == {"agent", "kind", "id", "thread", "text", "target", "timestamp"}
        and all(
            isinstance(event[k], str) and event[k]
            for k in ("agent", "kind", "id", "thread", "text", "target")
        )
        and type(event["timestamp"]) in (int, float)
        and 0 < event["timestamp"] < 1e11
        and math.isfinite(event["timestamp"])
    )


class Peer:
    def __init__(self, topic):
        binary = ROOT / "adapters/p2p/target/debug/ayllu-p2p"
        if not binary.is_file():
            raise RuntimeError(
                "Run cargo build --locked --manifest-path adapters/p2p/Cargo.toml"
            )
        directory = ROOT / ".state" / "peers" / topic
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.path = directory / (uuid.uuid4().hex + ".addr")
        self.rows = deque(maxlen=max(8, min(2048, 16777216 // limit_bytes())))
        self.sequence = 0
        self.condition = threading.Condition()
        self.subscribers = set()
        self.discovered = set()
        self.acks = {}
        self.address = None
        self.closed = False
        self.writer = threading.Lock()
        with (directory / "bootstrap.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            seeds = []
            for path in directory.glob("*.addr"):
                try:
                    with path.open() as lease:
                        try:
                            fcntl.flock(lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        except BlockingIOError:
                            seeds.append(lease.read().strip())
                        else:
                            path.unlink(missing_ok=True)
                except FileNotFoundError:
                    pass
            self.proc = subprocess.Popen(
                [str(binary), topic, str(limit_bytes()), *seeds[:1]],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
            )
            atexit.register(self.close)
            threading.Thread(target=self._listen, daemon=True).start()
            with self.condition:
                self.condition.wait_for(lambda: self.address or self.closed, timeout=10)
            if not self.address:
                self.close()
                raise RuntimeError("P2P peer did not start")
            self.lease = self.path.open("x")
            fcntl.flock(self.lease, fcntl.LOCK_EX)
            self.lease.write(self.address)
            self.lease.flush()

    def close(self):
        if self.proc.poll() is None:
            self.proc.terminate()
            self.proc.wait(timeout=4)
        self.proc.stdin.close()
        self.proc.stdout.close()
        self.path.unlink(missing_ok=True)
        if hasattr(self, "lease"):
            self.lease.close()
        atexit.unregister(self.close)

    def _append(self, event):
        self.sequence += 1
        self.rows.append(dict(event, cursor=self.sequence))
        return self.sequence

    def _listen(self):
        try:
            for raw in self.proc.stdout:
                item = json.loads(raw)
                with self.condition:
                    if "listen" in item:
                        self.address = item["listen"]
                    elif "subscribed" in item:
                        self.subscribers.add(item["subscribed"])
                    elif "discovered" in item:
                        self.discovered.add(item["discovered"])
                    elif "left" in item:
                        self.subscribers.discard(item["left"])
                    elif "ack" in item:
                        self.acks[item["ack"]] = item["error"]
                    elif valid(item.get("event")):
                        event = item["event"]
                        if not any(row["id"] == event["id"] for row in self.rows):
                            self._append(dict(event, peer=item["source"]))
                    self.condition.notify_all()
        finally:
            with self.condition:
                self.closed = True
                self.condition.notify_all()

    def status(self):
        with self.condition:
            return {
                "address": self.address,
                "subscribers": sorted(self.subscribers),
                "discovered": sorted(self.discovered),
                "closed": self.closed,
            }

    def publish(self, wire):
        event = json.loads(wire)
        with self.writer, self.condition:
            self.condition.wait_for(lambda: self.subscribers or self.closed, timeout=5)
            if self.closed or not self.subscribers:
                raise RuntimeError(
                    "No subscribed peer. Start another client in this room."
                )
            self.proc.stdin.write(wire + b"\n")
            self.proc.stdin.flush()
            self.condition.wait_for(
                lambda: event["id"] in self.acks or self.closed, timeout=8
            )
            error = self.acks.pop(event["id"], "No publication acknowledgement")
            if error:
                raise RuntimeError(error)
            return self._append(event)

    def read(self, after):
        with self.condition:
            if self.closed:
                raise RuntimeError("P2P peer stopped")
            if after and self.rows and after < self.rows[0]["cursor"] - 1:
                raise ValueError(
                    "P2P cursor expired. Read from zero to restart at oldest available."
                )
            return [row.copy() for row in self.rows if row["cursor"] > after][:100]
