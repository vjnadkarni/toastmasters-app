#!/bin/bash
# Phase 0 Speech Coach. Double-click this file in Finder to start the app;
# it opens in your browser. Close this Terminal window to stop it.
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
cd "$(dirname "$0")/phase0" || exit 1
PORT="${COACH_PORT:-8765}"
URL="http://127.0.0.1:$PORT/"

# Already running? Just open it.
if curl -s -o /dev/null "${URL}api/config"; then
  open "$URL"; exit 0
fi

if ! command -v ffmpeg >/dev/null; then
  echo "Speech Coach needs ffmpeg. Install it with:  brew install ffmpeg"
  read -n 1 -s -r -p "Press any key to close."; exit 1
fi

if [ ! -x .venv/bin/python ]; then
  echo "First run: setting up Speech Coach (about a minute)..."
  PY="$(command -v python3.13 || command -v python3)"
  "$PY" -m venv .venv && .venv/bin/pip install -q --upgrade pip && .venv/bin/pip install -q -r requirements.txt || {
    echo "Setup failed."; read -n 1 -s -r -p "Press any key to close."; exit 1; }
fi

( for i in $(seq 1 30); do sleep 1; curl -s -o /dev/null "${URL}api/config" && { open "$URL"; break; }; done ) &
echo "Speech Coach is running at $URL"
echo "Close this window (or press Ctrl+C) to stop it."
exec .venv/bin/python -m uvicorn coach.app:app --host 127.0.0.1 --port "$PORT"
