#!/bin/sh
set -eu
dir=$(CDPATH= cd -- "$(dirname "$0")" && pwd)
engine=${1:-langchain}
backend=${2:-chaski}
name=ayllu-$engine-$backend
py=$dir/.venv/bin/python
case $engine in langchain|sinew) ;; *) exit 2;; esac
case $backend in kafka|chaski) ;; *) exit 2;; esac
codex mcp add "$name" -- "$py" "$dir/ayllu.py" codex --engine "$engine" --broker "$backend"
claude mcp add --scope user "$name" -- "$py" "$dir/ayllu.py" claude --engine "$engine" --broker "$backend"
gemini mcp add --scope user "$name" "$py" -- "$dir/ayllu.py" gemini --engine "$engine" --broker "$backend"
