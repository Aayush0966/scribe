#!/usr/bin/env bash
# scribe — run the server in the foreground (for debugging).
# Normal use is `scribe live`, which starts the server itself.
set -e
cd "$(dirname "$0")"
exec .venv/bin/python server.py
