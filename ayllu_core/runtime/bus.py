"""Exclusive cursors. P2P cursors are local to the receiving process."""

import json
import os
import re
import time
import uuid
from functools import cached_property

import httpx

from ayllu_core.runtime.harness import MAX_KIB, encode_event


class Bus:
    def __init__(self, backend, room):
        if not re.fullmatch("[a-z][a-z0-9-]{0,48}", room):
            raise ValueError("Use a lowercase room slug")
        self.topic = "ayllu-" + room
        self.backend = backend
        if backend == "p2p":
            from ayllu_core.runtime.peer import Peer

            self.peer = Peer(self.topic)
        elif backend == "chaski":
            self.http = httpx.Client(
                base_url=os.getenv("CHASKI_URL", "http://127.0.0.1:18087"),
                trust_env=False,
                timeout=httpx.Timeout(30, connect=5),
            )
            self.path = "/v1/namespaces/default/streams/" + self.topic + "/events"
            if self.http.get(self.path + "?limit=1").status_code == 404:
                res = self.http.post(
                    "/admin/v1/streams",
                    json={
                        "namespace": "default",
                        "name": self.topic,
                        "partitions": 1,
                        "schemaless": True,
                    },
                )
                if res.status_code != 409:
                    res.raise_for_status()
        elif backend == "kafka":
            from kafka import KafkaAdminClient, TopicPartition
            from kafka.admin import NewTopic
            from kafka.errors import TopicAlreadyExistsError

            self.host = os.getenv("KAFKA_BOOTSTRAP", "127.0.0.1:19092")
            self.tp = TopicPartition(self.topic, 0)
            admin = KafkaAdminClient(bootstrap_servers=self.host)
            try:
                if self.topic not in admin.list_topics():
                    admin.create_topics([NewTopic(self.topic, 1, 1)])
            except TopicAlreadyExistsError:
                pass
            finally:
                admin.close()
        else:
            raise ValueError("Expected kafka, chaski or p2p")

    @cached_property
    def producer(self):
        from kafka import KafkaProducer

        return KafkaProducer(
            bootstrap_servers=self.host,
            acks="all",
            max_block_ms=10000,
            max_request_size=MAX_KIB * 1024 + 4096,
        )

    def send(
        self,
        agent,
        text,
        kind="message",
        thread="general",
        target="all",
        *,
        compact=False,
    ):
        if not isinstance(text, str) or not text.strip():
            raise ValueError("Expected nonempty text")
        event = {
            "id": str(uuid.uuid4()),
            "agent": agent,
            "text": text,
            "kind": kind,
            "thread": thread,
            "target": target,
            "timestamp": time.time(),
        }
        return self._publish(event, compact=compact)

    def _publish(self, event, *, compact):
        wire = encode_event(event, self.backend, compact=compact)
        if self.backend == "p2p":
            return dict(event, cursor=self.peer.publish(wire))
        if self.backend == "chaski":
            result = (
                self.http.post(
                    self.path,
                    content=wire,
                    headers={"Content-Type": "application/json"},
                )
                .raise_for_status()
                .json()
            )
            cursor = result["sequence"]
        else:
            cursor = (
                self.producer.send(self.topic, wire, partition=0).get(timeout=15).offset
                + 1
            )
        return dict(event, cursor=cursor)

    def read(self, after=0):
        if after < 0:
            raise ValueError("Negative cursor")
        if self.backend == "p2p":
            return self.peer.read(after)
        if self.backend == "chaski":
            rows = (
                self.http.get(
                    self.path, params={"from_sequence": after + 1, "limit": 100}
                )
                .raise_for_status()
                .json()["events"]
            )
            return [dict(row["payload"], cursor=row["sequence"]) for row in rows]
        from kafka import KafkaConsumer

        c = KafkaConsumer(
            bootstrap_servers=self.host, enable_auto_commit=False, group_id=None
        )
        try:
            c.assign([self.tp])
            start = max(after, c.beginning_offsets([self.tp])[self.tp])
            if start >= c.end_offsets([self.tp])[self.tp]:
                return []
            c.seek(self.tp, start)
            rows = c.poll(timeout_ms=3000, max_records=100).get(self.tp, [])
            if not rows:
                raise TimeoutError("Kafka read timed out")
            return [dict(json.loads(r.value), cursor=r.offset + 1) for r in rows]
        finally:
            c.close()
