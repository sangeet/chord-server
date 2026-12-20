#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

if ! command -v ffmpeg >/dev/null 2>&1; then
  echo "ERROR: ffmpeg is not installed or not on PATH."
  echo "  Linux (Debian/Ubuntu): sudo apt install ffmpeg"
  echo "  Linux (Arch):          sudo pacman -S ffmpeg"
  echo "  macOS (Homebrew):      brew install ffmpeg"
  exit 1
fi

if [ -x ".venv/bin/python" ]; then
  PY=".venv/bin/python"
elif [ -x "venv/bin/python" ]; then
  PY="venv/bin/python"
else
  PY="python3"
fi

echo "Starting Offline Chord Finder using $PY ..."
exec "$PY" server.py
