#!/bin/sh
set -eu
dir=$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)
engine=${1:-langchain}
backend=${2:-chaski}
name=ayllu-$engine-$backend
case $engine in langchain|sinew) ;; *) exit 2;; esac
case $backend in kafka|chaski) ;; *) exit 2;; esac
codex mcp add "$name" -- "$dir/ayllu" mcp codex --engine "$engine" --broker "$backend"
claude mcp add --scope user "$name" -- "$dir/ayllu" mcp claude --engine "$engine" --broker "$backend"
gemini mcp add --scope user "$name" "$dir/ayllu" -- mcp gemini --engine "$engine" --broker "$backend"
