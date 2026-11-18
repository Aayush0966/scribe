#!/usr/bin/env bash
# Start the scribe server in the background (no-op if already up).
# Used by `scribe` when it needs the server and it is not running.
set -u
DIR="$(cd "$(dirname "$0")" && pwd)"
PORT="${SCRIBE_PORT:-8899}"
URL="http://127.0.0.1:${PORT}"
curl -s --max-time 2 "$URL/state" >/dev/null 2>&1 && exit 0
cd "$DIR" && nohup .venv/bin/python server.py > server.log 2>&1 &
