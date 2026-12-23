import time
import unittest
import uuid
from pathlib import Path

from ayllu_core.runtime.bus import Bus


def until(predicate):
    end = time.monotonic() + 12
    while time.monotonic() < end:
        if predicate():
            return
        time.sleep(0.1)
    raise AssertionError("Peer condition timed out")


@unittest.skipUnless(
    Path("adapters/p2p/target/debug/ayllu-p2p").is_file(), "Build Rust sidecar first"
)
class PeerTest(unittest.TestCase):
    def test_seed_loss_and_isolation(self):
        room = "mesh-" + uuid.uuid4().hex[:12]

        def start(name):
            bus = Bus("p2p", name)
            self.addCleanup(bus.peer.close)
            return bus

        first, b, c = [start(room) for _ in range(3)]
        isolated = start(room + "x")
        until(
            lambda: all(len(p.peer.status()["subscribers"]) == 2 for p in [first, b, c])
        )
        first.send("local", "initial")
        until(lambda: b.read() and c.read())
        first.peer.close()
        until(lambda: len(b.peer.status()["subscribers"]) == 1)
        b.send("codex", "after seed exit")
        until(lambda: c.read(1))
        self.assertEqual(c.read(1)[0]["text"], "after seed exit")
        self.assertEqual(isolated.read(), [])
