#!/bin/bash
# Start a dictation daemon in the background (replaces any running instance).
# Usage: ./start.sh [parakeet|whisper|whistle]   (default: parakeet)
cd "$(dirname "$0")"

case "${1:-parakeet}" in
  parakeet) script="own-dictation.py" ;;
  whisper)  script="whisper-dictation.py" ;;
  whistle)  script="whistle-dictation.py" ;;
  *)
    echo "usage: $0 [parakeet|whisper|whistle]" >&2
    exit 1
    ;;
esac

# All daemons bind port 8737, so stop every variant before starting one.
for s in own-dictation.py whisper-dictation.py whistle-dictation.py; do
  pkill -f "uv run $s" 2>/dev/null
  pkill -f "python.*$s" 2>/dev/null
done
sleep 0.5

nohup uv run "$script" >> daemon.log 2>&1 &
echo "$script starting — model loads in background (first run downloads the model)"
echo "log: $(pwd)/daemon.log"
