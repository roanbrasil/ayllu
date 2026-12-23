#!/bin/sh
set -eu
case ${1:-both} in kafka|chaski|both) ;; *) exit 2;; esac
if [ "${1:-both}" != kafka ]; then
docker run -d --name ayllu-chaski --network host "${CHASKI_IMAGE:-chaski-check:release-0f1dbbc}" server --data-dir /var/lib/chaski --http-addr 127.0.0.1:18087 --grpc-addr 127.0.0.1:15087
fi
if [ "${1:-both}" != chaski ]; then
docker run -d --name ayllu-kafka -p 127.0.0.1:19092:9092 \
-e KAFKA_NODE_ID=1 -e KAFKA_PROCESS_ROLES=broker,controller \
-e KAFKA_LISTENERS=PLAINTEXT://:9092,CONTROLLER://:9093 \
-e KAFKA_CONTROLLER_LISTENER_NAMES=CONTROLLER \
-e KAFKA_CONTROLLER_QUORUM_VOTERS=1@localhost:9093 \
-e KAFKA_LISTENER_SECURITY_PROTOCOL_MAP=CONTROLLER:PLAINTEXT,PLAINTEXT:PLAINTEXT \
-e KAFKA_OFFSETS_TOPIC_REPLICATION_FACTOR=1 \
-e KAFKA_ADVERTISED_LISTENERS=PLAINTEXT://127.0.0.1:19092 apache/kafka:latest
fi
