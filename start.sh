#!/bin/bash
# Start the dictation daemon in the background (replaces any running instance).
cd "$(dirname "$0")"
pkill -f "uv run own-dictation.py" 2>/dev/null
pkill -f "python.*own-dictation\.py" 2>/dev/null
sleep 0.5
nohup uv run own-dictation.py >> daemon.log 2>&1 &
echo "daemon starting — model loads in background (~5-15s, first run downloads ~1.2 GB)"
echo "log: $(pwd)/daemon.log"
