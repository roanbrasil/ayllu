"""Compare the two Ayllu publisher paths. Run with PYTHONPATH=. from repo root."""

import json
import math
import statistics
import time
import uuid

from ayllu_core.runtime.bus import Bus


def measure(bus, payloads):
    latencies = []
    sent = []
    for payload in payloads:
        start = time.perf_counter_ns()
        event = bus.send("local", payload, "benchmark", "comparison")
        latencies.append((time.perf_counter_ns() - start) / 1e6)
        sent.append(event)
    cursor = sent[0]["cursor"] - 1
    received = []
    while len(received) < len(sent):
        rows = bus.read(cursor)
        if not rows:
            raise RuntimeError("Missing events")
        received.extend(rows)
        cursor = rows[-1]["cursor"]
    if received != sent:
        raise ValueError("Unexpected event content, duplicate or ordering")
    latencies.sort()
    return {
        "events_s": round(1000 / statistics.mean(latencies), 2),
        **{
            f"p{p}_ms": round(latencies[math.ceil(len(sent) * p / 100) - 1], 3)
            for p in (50, 95, 99)
        },
        "verified": len(received),
    }


def main():
    room = "perf-" + uuid.uuid4().hex[:10]
    buses = [Bus(name, room) for name in ("kafka", "chaski")]
    try:
        for bus in buses:
            measure(bus, ["w" * 1024] * 20)
        for i in range(4):
            payloads = [f"{i}-{n}".ljust(1024, "x") for n in range(250)]
            for bus in buses[:: 1 if i % 2 == 0 else -1]:
                print(
                    json.dumps(
                        {
                            "room": room,
                            "round": i + 1,
                            "broker": bus.backend,
                            **measure(bus, payloads),
                        }
                    ),
                    flush=True,
                )
    finally:
        buses[0].producer.close()
        buses[1].http.close()


if __name__ == "__main__":
    main()
