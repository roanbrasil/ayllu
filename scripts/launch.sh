#!/bin/bash
set -eu
cd "$(dirname "$0")/.."
sh scripts/cluster-db.sh
py=.venv/bin/python
"$py" -m ayllu_core fleet init
go build -o .state/go-worker examples/worker.go
exec "$py" -m ayllu_core supervise
