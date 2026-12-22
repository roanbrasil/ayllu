#!/bin/bash
set -eu
cd "$(dirname "$0")"
sh cluster-db.sh
py=.venv/bin/python
"$py" fleet.py init
go build -o .state/go-worker examples/worker.go
exec "$py" supervise.py
