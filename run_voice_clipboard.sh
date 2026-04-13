#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

if [[ -f .env ]]; then
  set -a
  # shellcheck disable=SC1091
  source .env
  set +a
fi

. .venv/bin/activate

: "${DEEPGRAM_API_KEY:?DEEPGRAM_API_KEY is not set. Put it in .env or export it before running.}"

exec python3 voice_clipboard_daemon.py
